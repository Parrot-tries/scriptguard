use std::collections::BTreeSet;

use axum::{
    body::Body,
    http::{HeaderMap, Method, Request, StatusCode},
};
use http_body_util::BodyExt;
use serde_json::Value;
use tower::ServiceExt;

async fn request(method: Method, uri: &str) -> (StatusCode, HeaderMap, Vec<u8>) {
    let response = scriptguard_landing::app()
        .oneshot(
            Request::builder()
                .method(method)
                .uri(uri)
                .body(Body::empty())
                .expect("test request builds"),
        )
        .await
        .expect("landing router is infallible");
    let status = response.status();
    let headers = response.headers().clone();
    let body = response
        .into_body()
        .collect()
        .await
        .expect("response body collects")
        .to_bytes()
        .to_vec();
    (status, headers, body)
}

async fn get(uri: &str) -> (StatusCode, HeaderMap, Vec<u8>) {
    request(Method::GET, uri).await
}

fn header_str<'a>(headers: &'a HeaderMap, name: &str) -> &'a str {
    headers
        .get(name)
        .and_then(|value| value.to_str().ok())
        .unwrap_or("")
}

fn assert_security_headers(headers: &HeaderMap, context: &str) {
    assert_eq!(
        header_str(headers, "x-content-type-options"),
        "nosniff",
        "{context}: x-content-type-options"
    );
    assert_eq!(header_str(headers, "x-frame-options"), "DENY", "{context}: x-frame-options");
    assert_eq!(
        header_str(headers, "referrer-policy"),
        "no-referrer",
        "{context}: referrer-policy"
    );
    assert_eq!(
        header_str(headers, "permissions-policy"),
        "camera=(), microphone=(), geolocation=()",
        "{context}: permissions-policy"
    );
    assert_eq!(
        header_str(headers, "cross-origin-opener-policy"),
        "same-origin",
        "{context}: cross-origin-opener-policy"
    );
    assert_eq!(
        header_str(headers, "cross-origin-resource-policy"),
        "same-origin",
        "{context}: cross-origin-resource-policy"
    );
    assert_eq!(
        header_str(headers, "x-permitted-cross-domain-policies"),
        "none",
        "{context}: x-permitted-cross-domain-policies"
    );
    let csp = header_str(headers, "content-security-policy");
    assert!(csp.contains("default-src 'self'"), "{context}: CSP default-src");
    assert!(csp.contains("script-src 'self'"), "{context}: CSP script-src");
    assert!(csp.contains("frame-ancestors 'none'"), "{context}: CSP frame-ancestors");
    assert!(csp.contains("form-action 'none'"), "{context}: CSP form-action");
}

fn extract_embedded_timings(html: &str) -> Value {
    const OPEN: &str = r#"<script id="timings-data" type="application/json">"#;
    let start = html.find(OPEN).expect("embedded timings block present") + OPEN.len();
    let end = html[start..]
        .find("</script>")
        .expect("embedded timings block is closed")
        + start;
    let payload = html[start..end].replace("<\\/", "/");
    serde_json::from_str(&payload).expect("embedded timings JSON parses")
}

#[test]
fn package_metadata_is_wired() {
    assert_eq!(scriptguard_landing::SERVICE_NAME, "scriptguard-landing");
    assert!(!scriptguard_landing::VERSION.is_empty());
    assert_eq!(scriptguard_landing::DEFAULT_ADDR, "127.0.0.1:3300");
}

#[tokio::test]
async fn index_serves_the_full_landing_with_embedded_timings() {
    let (status, headers, body) = get("/").await;
    assert_eq!(status, StatusCode::OK);
    assert!(header_str(&headers, "content-type").starts_with("text/html"));
    assert_eq!(header_str(&headers, "cache-control"), "no-cache");
    assert_security_headers(&headers, "GET /");

    let html = String::from_utf8(body).expect("index is UTF-8");
    assert!(!html.contains(scriptguard_landing::TIMINGS_MARKER), "placeholder must be replaced");
    assert!(html.contains("Every character matters."));
    assert!(html.contains("Measured, not marketed."));
    assert!(html.contains("id=\"timings-data\""));
    assert!(html.contains("/styles.css"));
    assert!(html.contains("/app.js"));

    let embedded = extract_embedded_timings(&html);
    assert_eq!(embedded["schema"], "scriptguard.timings.v1");
    assert!(embedded["scenarios"].as_array().map(Vec::len).unwrap_or(0) >= 8);
}

#[tokio::test]
async fn every_local_asset_referenced_by_the_page_is_served() {
    let (status, _, body) = get("/").await;
    assert_eq!(status, StatusCode::OK);
    let html = String::from_utf8(body).expect("index is UTF-8");

    let mut assets: Vec<String> = Vec::new();
    for marker in ["src=\"/", "href=\"/"] {
        let mut rest = html.as_str();
        while let Some(index) = rest.find(marker) {
            let value_start = index + marker.len() - 1;
            let after = &rest[value_start..];
            let end = after.find('"').expect("attribute closes");
            let value = &after[..end];
            if !value.starts_with("//") && !assets.iter().any(|existing| existing == value) {
                assets.push(value.to_string());
            }
            rest = &after[end..];
        }
    }

    for expected in [
        "/styles.css",
        "/app.js",
        "/favicon.svg",
        "/timings.json",
        "/api/timings",
        "/screenshots/report-clean.png",
        "/screenshots/report-altered.png",
    ] {
        assert!(
            assets.iter().any(|asset| asset == expected),
            "index.html should reference {expected}; found {assets:?}"
        );
    }

    for asset in assets {
        let (status, headers, body) = get(&asset).await;
        assert_eq!(status, StatusCode::OK, "asset {asset} should be served");
        assert!(!body.is_empty(), "asset {asset} should not be empty");
        assert!(!header_str(&headers, "content-type").is_empty(), "asset {asset} needs a content type");
        assert_security_headers(&headers, &format!("GET {asset}"));
    }
}

#[tokio::test]
async fn static_assets_declare_exact_content_types() {
    for (uri, expected) in [
        ("/styles.css", "text/css; charset=utf-8"),
        ("/app.js", "text/javascript; charset=utf-8"),
        ("/favicon.svg", "image/svg+xml"),
        ("/screenshots/report-clean.png", "image/png"),
        ("/screenshots/report-altered.png", "image/png"),
    ] {
        let (status, headers, body) = get(uri).await;
        assert_eq!(status, StatusCode::OK, "{uri}");
        assert_eq!(header_str(&headers, "content-type"), expected, "{uri}");
        assert_eq!(header_str(&headers, "cache-control"), "no-cache", "{uri}");
        assert!(!body.is_empty(), "{uri}");
    }

    let (_, _, css) = get("/styles.css").await;
    assert!(String::from_utf8(css).unwrap().contains("--ink-900"));
    let (_, _, js) = get("/app.js").await;
    let js = String::from_utf8(js).unwrap();
    assert!(js.contains("timings-data"));
    assert!(js.contains("/api/timings") || js.contains("timings-data"));
}

#[tokio::test]
async fn screenshots_are_real_png_files() {
    const PNG_MAGIC: &[u8] = b"\x89PNG\r\n\x1a\n";
    for uri in ["/screenshots/report-clean.png", "/screenshots/report-altered.png"] {
        let (status, _, body) = get(uri).await;
        assert_eq!(status, StatusCode::OK, "{uri}");
        assert!(body.starts_with(PNG_MAGIC), "{uri} must be a PNG");
        assert!(body.len() > 20_000, "{uri} should be the full report capture");
    }
}

#[tokio::test]
async fn timings_endpoints_share_one_consistent_dataset() {
    let (status, headers, api_body) = get("/api/timings").await;
    assert_eq!(status, StatusCode::OK);
    assert!(header_str(&headers, "content-type").starts_with("application/json"));
    assert_eq!(header_str(&headers, "cache-control"), "no-cache");
    assert_security_headers(&headers, "GET /api/timings");

    let (status, _, file_body) = get("/timings.json").await;
    assert_eq!(status, StatusCode::OK);
    assert_eq!(api_body, file_body, "/timings.json and /api/timings must match");

    let data: Value = serde_json::from_slice(&api_body).expect("timings JSON parses");
    assert_eq!(data["schema"], "scriptguard.timings.v1");

    let measured_runs = data["protocol"]["measured_runs"].as_u64().expect("measured_runs");
    assert!(measured_runs >= 3, "dataset needs repeated runs");

    let environment = &data["environment"];
    assert!(environment["cpu"].as_str().map(str::len).unwrap_or(0) > 3, "cpu recorded");
    assert!(environment["os"].as_str().map(str::len).unwrap_or(0) > 3, "os recorded");
    assert!(environment["python"].as_str().is_some(), "python version recorded");
    assert!(environment["logical_cpus"].as_u64().unwrap_or(0) >= 1);
    assert!(data["generated_at"].as_str().map(str::len).unwrap_or(0) >= 20);

    let scenarios = data["scenarios"].as_array().expect("scenarios array");
    assert!(scenarios.len() >= 8, "expected at least eight measured scenarios");
    let mut seen_ids: BTreeSet<String> = BTreeSet::new();

    for scenario in scenarios {
        let id = scenario["id"].as_str().expect("scenario id");
        assert!(seen_ids.insert(id.to_string()), "duplicate scenario id {id}");

        for kind in ["cli", "pipeline"] {
            let stats = &scenario[kind];
            let runs = stats["runs_ms"].as_array().unwrap_or_else(|| panic!("{id}: {kind} runs"));
            assert_eq!(runs.len() as u64, measured_runs, "{id}: {kind} run count");
            assert!(runs.iter().all(|value| value.as_f64().unwrap_or(0.0) > 0.0), "{id}: {kind} positive runs");
            let min = stats["min_ms"].as_f64().unwrap();
            let median = stats["median_ms"].as_f64().unwrap();
            let mean = stats["mean_ms"].as_f64().unwrap();
            let p95 = stats["p95_ms"].as_f64().unwrap();
            let max = stats["max_ms"].as_f64().unwrap();
            assert!(min > 0.0 && min <= median && median <= max, "{id}: {kind} median ordering");
            assert!(mean >= min && mean <= max, "{id}: {kind} mean bounds");
            assert!(p95 >= median - 0.01 && p95 <= max + 0.01, "{id}: {kind} p95 ordering");
            assert!(stats["stdev_ms"].as_f64().unwrap_or(-1.0) >= 0.0, "{id}: {kind} stdev");
        }

        let status = scenario["status"].as_str().expect("status");
        let expected_exit = match status {
            "PASS" => 0,
            "FAIL" => 1,
            "WARNING" => 2,
            "NOT_TESTED" => 3,
            other => panic!("{id}: unexpected status {other}"),
        };
        assert_eq!(scenario["exit_code"].as_i64(), Some(expected_exit), "{id}: exit code follows status");

        let checks = scenario["checks"].as_object().expect("checks map");
        assert_eq!(checks.len(), 9, "{id}: all nine checks recorded");
        assert!(checks.values().all(|value| matches!(
            value.as_str(),
            Some("PASS" | "FAIL" | "WARNING" | "NOT_TESTED")
        )));

        let stages = scenario["stages_ms"].as_object().expect("stage breakdown");
        assert!(!stages.is_empty(), "{id}: stages present");
        let stage_total: f64 = stages.values().map(|value| value.as_f64().unwrap()).sum();
        let pipeline_median = scenario["pipeline"]["median_ms"].as_f64().unwrap();
        let ratio = stage_total / pipeline_median;
        assert!(stage_total > 0.0, "{id}: stage total positive");
        assert!(
            (0.6..=1.5).contains(&ratio),
            "{id}: stage sum {stage_total:.1} should track pipeline median {pipeline_median:.1}"
        );

        let overhead = scenario["startup_overhead_median_ms"].as_f64().expect("startup overhead");
        let cli_median = scenario["cli"]["median_ms"].as_f64().unwrap();
        assert!((cli_median - pipeline_median - overhead).abs() < 0.05, "{id}: overhead = cli - pipeline");
        assert!(overhead > 0.0, "{id}: CLI includes start-up overhead");

        let inputs = scenario["inputs"].as_array().expect("inputs");
        assert!(!inputs.is_empty(), "{id}: inputs listed");
        assert!(inputs.iter().all(|input| input["bytes"].as_u64().unwrap_or(0) > 0), "{id}: input sizes");
        assert!(inputs.iter().all(|input| input["path"].as_str().unwrap_or("").starts_with("fixtures/")));
    }

    let totals = &data["totals"];
    assert_eq!(totals["scenarios"].as_u64(), Some(scenarios.len() as u64));
    assert!(
        totals["fastest_cli_median_ms"].as_f64().unwrap() <= totals["slowest_cli_median_ms"].as_f64().unwrap(),
        "median range ordered"
    );
    assert!(totals["median_pipeline_ms"].as_f64().unwrap() > 0.0);
}

#[tokio::test]
async fn healthz_reports_service_and_dataset_metadata() {
    let (status, headers, body) = get("/healthz").await;
    assert_eq!(status, StatusCode::OK);
    assert!(header_str(&headers, "content-type").starts_with("application/json"));
    assert_security_headers(&headers, "GET /healthz");
    let json: Value = serde_json::from_slice(&body).unwrap();
    assert_eq!(json["status"], "ok");
    assert_eq!(json["service"], "scriptguard-landing");
    assert_eq!(json["timings_schema"], "scriptguard.timings.v1");
    assert!(json["timings_generated_at"].as_str().is_some());
}

#[tokio::test]
async fn unknown_routes_return_json_404_with_security_headers() {
    for uri in ["/nope", "/api/unknown", "/screenshots/missing.png"] {
        let (status, headers, body) = get(uri).await;
        assert_eq!(status, StatusCode::NOT_FOUND, "{uri}");
        assert!(header_str(&headers, "content-type").starts_with("application/json"));
        assert_security_headers(&headers, uri);
        let json: Value = serde_json::from_slice(&body).unwrap();
        assert_eq!(json["error"]["code"], "not_found");
    }
}

#[tokio::test]
async fn non_get_methods_are_rejected_with_security_headers() {
    let (status, headers, _) = request(Method::POST, "/").await;
    assert_eq!(status, StatusCode::METHOD_NOT_ALLOWED);
    assert_security_headers(&headers, "POST /");
}

#[tokio::test]
async fn css_and_js_never_reference_remote_origins() {
    let (_, _, css) = get("/styles.css").await;
    let (_, _, js) = get("/app.js").await;
    for (name, body) in [("styles.css", css), ("app.js", js)] {
        let text = String::from_utf8(body).unwrap();
        assert!(!text.contains("http://"), "{name} must not load over http");
        assert!(!text.contains("https://"), "{name} must not load remote resources");
        assert!(!text.contains("@import"), "{name} must not import remote styles");
    }
}
