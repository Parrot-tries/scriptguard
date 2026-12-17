//! SCRIPTGUARD landing page server: Rust + Axum.
//!
//! Every asset is embedded into the binary at compile time: the landing HTML,
//! CSS, JavaScript, report screenshots, and the measured timings dataset
//! produced by `scripts/measure_timings.py`. No filesystem reads happen per
//! request and no external network resources are referenced by the page.

use std::sync::{Arc, LazyLock};

use axum::{
    body::Body,
    extract::{Request, State},
    http::{header, HeaderName, HeaderValue, StatusCode},
    middleware::{self, Next},
    response::{IntoResponse, Response},
    routing::get,
    Json, Router,
};
use serde_json::{json, Value};

pub const SERVICE_NAME: &str = "scriptguard-landing";
pub const VERSION: &str = env!("CARGO_PKG_VERSION");
pub const DEFAULT_ADDR: &str = "127.0.0.1:3300";
pub const TIMINGS_SCHEMA: &str = "scriptguard.timings.v1";
/// Placeholder in `web/index.html` that is replaced with the embedded dataset.
pub const TIMINGS_MARKER: &str = "<!--TIMINGS_DATA-->";

const INDEX_TEMPLATE: &str = include_str!("../web/index.html");
const STYLES_CSS: &str = include_str!("../web/styles.css");
const APP_JS: &str = include_str!("../web/app.js");
const TIMINGS_JSON: &str = include_str!("../web/timings.json");
const FAVICON_SVG: &str = include_str!("../web/favicon.svg");
const REPORT_CLEAN_PNG: &[u8] = include_bytes!("../web/screenshots/report-clean.png");
const REPORT_ALTERED_PNG: &[u8] = include_bytes!("../web/screenshots/report-altered.png");

const CONTENT_SECURITY_POLICY: &str = "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";
const PERMISSIONS_POLICY: &str = "camera=(), microphone=(), geolocation=()";

/// Parsed once; a corrupt or stale dataset fails loudly at startup rather than
/// serving a broken timings section.
static PARSED_TIMINGS: LazyLock<Value> = LazyLock::new(|| {
    let value: Value = serde_json::from_str(TIMINGS_JSON)
        .expect("web/timings.json must be valid JSON; regenerate it with scripts/measure_timings.py");
    let schema = value.get("schema").and_then(Value::as_str).unwrap_or_default();
    assert_eq!(
        schema, TIMINGS_SCHEMA,
        "web/timings.json has an unexpected schema; expected {TIMINGS_SCHEMA}"
    );
    let scenario_count = value
        .get("scenarios")
        .and_then(Value::as_array)
        .map(Vec::len)
        .unwrap_or(0);
    assert!(scenario_count > 0, "web/timings.json contains no scenarios");
    value
});

struct LandingState {
    index_html: String,
    timings_schema: String,
    timings_generated_at: Option<String>,
}

impl LandingState {
    fn embedded() -> Self {
        let timings = &*PARSED_TIMINGS;
        let timings_schema = timings["schema"]
            .as_str()
            .unwrap_or(TIMINGS_SCHEMA)
            .to_owned();
        let timings_generated_at = timings["generated_at"].as_str().map(str::to_owned);

        assert!(
            INDEX_TEMPLATE.contains(TIMINGS_MARKER),
            "web/index.html is missing the {TIMINGS_MARKER} placeholder"
        );
        // `</` is escaped so the JSON payload can never close the script element early.
        let payload = TIMINGS_JSON.replace("</", "<\\/");
        let data_block =
            format!(r#"<script id="timings-data" type="application/json">{payload}</script>"#);
        let index_html = INDEX_TEMPLATE.replacen(TIMINGS_MARKER, &data_block, 1);

        Self {
            index_html,
            timings_schema,
            timings_generated_at,
        }
    }
}

fn body_response(content_type: &'static str, body: Body) -> Response {
    let mut response = Response::new(body);
    let headers = response.headers_mut();
    headers.insert(header::CONTENT_TYPE, HeaderValue::from_static(content_type));
    headers.insert(header::CACHE_CONTROL, HeaderValue::from_static("no-cache"));
    response
}

async fn index(State(state): State<Arc<LandingState>>) -> Response {
    body_response("text/html; charset=utf-8", Body::from(state.index_html.clone()))
}

async fn styles() -> Response {
    body_response("text/css; charset=utf-8", Body::from(STYLES_CSS))
}

async fn app_js() -> Response {
    body_response("text/javascript; charset=utf-8", Body::from(APP_JS))
}

async fn timings() -> Response {
    body_response("application/json; charset=utf-8", Body::from(TIMINGS_JSON))
}

async fn favicon() -> Response {
    body_response("image/svg+xml", Body::from(FAVICON_SVG))
}

async fn report_clean() -> Response {
    body_response("image/png", Body::from(REPORT_CLEAN_PNG))
}

async fn report_altered() -> Response {
    body_response("image/png", Body::from(REPORT_ALTERED_PNG))
}

async fn healthz(State(state): State<Arc<LandingState>>) -> Json<Value> {
    Json(json!({
        "status": "ok",
        "service": SERVICE_NAME,
        "version": VERSION,
        "timings_schema": state.timings_schema,
        "timings_generated_at": state.timings_generated_at,
    }))
}

async fn not_found() -> Response {
    let mut response = Json(json!({
        "error": {
            "code": "not_found",
            "message": "No such route on the SCRIPTGUARD landing server."
        }
    }))
    .into_response();
    *response.status_mut() = StatusCode::NOT_FOUND;
    response
}

/// Applied to every response, including errors and 405s.
async fn security_headers(request: Request, next: Next) -> Response {
    let mut response = next.run(request).await;
    let headers = response.headers_mut();
    headers.insert(
        header::X_CONTENT_TYPE_OPTIONS,
        HeaderValue::from_static("nosniff"),
    );
    headers.insert(header::X_FRAME_OPTIONS, HeaderValue::from_static("DENY"));
    headers.insert(
        header::REFERRER_POLICY,
        HeaderValue::from_static("no-referrer"),
    );
    headers.insert(
        HeaderName::from_static("permissions-policy"),
        HeaderValue::from_static(PERMISSIONS_POLICY),
    );
    headers.insert(
        HeaderName::from_static("cross-origin-opener-policy"),
        HeaderValue::from_static("same-origin"),
    );
    headers.insert(
        HeaderName::from_static("cross-origin-resource-policy"),
        HeaderValue::from_static("same-origin"),
    );
    headers.insert(
        HeaderName::from_static("x-permitted-cross-domain-policies"),
        HeaderValue::from_static("none"),
    );
    headers.insert(
        header::CONTENT_SECURITY_POLICY,
        HeaderValue::from_static(CONTENT_SECURITY_POLICY),
    );
    response
}

/// Listen address resolution: explicit `SCRIPTGUARD_LANDING_ADDR` wins, then a
/// PaaS-style `PORT` (bound on all interfaces), then the local default.
pub fn resolve_addr(landing_addr: Option<&str>, port: Option<&str>) -> String {
    if let Some(addr) = landing_addr.map(str::trim).filter(|value| !value.is_empty()) {
        return addr.to_string();
    }
    if let Some(port) = port
        .map(str::trim)
        .filter(|value| !value.is_empty() && value.chars().all(|c| c.is_ascii_digit()))
    {
        return format!("0.0.0.0:{port}");
    }
    DEFAULT_ADDR.to_string()
}

pub fn listen_addr() -> String {
    let landing = std::env::var("SCRIPTGUARD_LANDING_ADDR").ok();
    let port = std::env::var("PORT").ok();
    resolve_addr(landing.as_deref(), port.as_deref())
}

/// Build the complete landing router with embedded state.
pub fn app() -> Router {
    let state = Arc::new(LandingState::embedded());
    Router::new()
        .route("/", get(index))
        .route("/styles.css", get(styles))
        .route("/app.js", get(app_js))
        .route("/favicon.svg", get(favicon))
        .route("/timings.json", get(timings))
        .route("/api/timings", get(timings))
        .route("/healthz", get(healthz))
        .route("/screenshots/report-clean.png", get(report_clean))
        .route("/screenshots/report-altered.png", get(report_altered))
        .fallback(not_found)
        .layer(middleware::from_fn(security_headers))
        .with_state(state)
}

#[cfg(test)]
mod tests {
    use super::resolve_addr;

    #[test]
    fn explicit_address_wins_over_port_and_default() {
        assert_eq!(
            resolve_addr(Some("0.0.0.0:8080"), Some("9000")),
            "0.0.0.0:8080"
        );
        assert_eq!(resolve_addr(Some(" 127.0.0.1:3301 "), None), "127.0.0.1:3301");
    }

    #[test]
    fn platform_port_binds_all_interfaces() {
        assert_eq!(resolve_addr(None, Some("8080")), "0.0.0.0:8080");
        assert_eq!(resolve_addr(Some("  "), Some(" 5000 ")), "0.0.0.0:5000");
    }

    #[test]
    fn invalid_or_missing_values_fall_back_to_local_default() {
        assert_eq!(resolve_addr(None, None), "127.0.0.1:3300");
        assert_eq!(resolve_addr(Some(""), Some("not-a-port")), "127.0.0.1:3300");
    }
}
