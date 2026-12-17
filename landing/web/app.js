/* SCRIPTGUARD landing page: binds the embedded measurements into the page.
   Reads the JSON block injected by the Rust server at the `timings-data` id.
   Everything is built with DOM APIs; no inline handlers, no remote requests. */
(function () {
  "use strict";

  var STATUS_CLASS = { PASS: "pass", FAIL: "fail", WARNING: "warn", NOT_TESTED: "nt" };
  var STATUS_LABEL = { PASS: "PASS", FAIL: "FAIL", WARNING: "WARNING", NOT_TESTED: "NOT TESTED" };
  var ROLE_LABEL = {
    primary: "primary",
    rendered_pdf: "rendered PDF",
    reference_document: "reference source",
    reference_image: "reference image"
  };
  var CHECK_ORDER = [
    "extraction", "unicode", "shaping", "pdf_structure", "pdf_fonts",
    "pdf_text", "comparison", "rendering", "visual_regression"
  ];
  var MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
  var numberFmt = new Intl.NumberFormat("en-US", { maximumFractionDigits: 2 });
  var intFmt = new Intl.NumberFormat("en-US");

  function statusClass(status) {
    return STATUS_CLASS[status] || "nt";
  }

  function statusLabel(status) {
    return STATUS_LABEL[status] || String(status || "—");
  }

  function el(tag, className, text) {
    var node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) node.textContent = String(text);
    return node;
  }

  function fmtMs(value) {
    if (typeof value !== "number" || !isFinite(value)) return "—";
    if (value >= 1000) return (value / 1000).toFixed(2) + " s";
    if (value >= 100) return Math.round(value) + " ms";
    if (value >= 10) return value.toFixed(1) + " ms";
    return value.toFixed(2) + " ms";
  }

  function fmtMsExact(value) {
    if (typeof value !== "number" || !isFinite(value)) return "—";
    return numberFmt.format(value) + " ms";
  }

  function fmtBytes(bytes) {
    if (typeof bytes !== "number" || !isFinite(bytes)) return "—";
    if (bytes < 1024) return intFmt.format(bytes) + " B";
    if (bytes < 1024 * 1024) return (bytes / 1024).toFixed(1) + " KB";
    return (bytes / (1024 * 1024)).toFixed(2) + " MB";
  }

  function fmtDate(iso, withTime) {
    if (!iso) return "—";
    var date = new Date(iso);
    if (isNaN(date.getTime())) return String(iso);
    var text = date.getUTCDate() + " " + MONTHS[date.getUTCMonth()] + " " + date.getUTCFullYear();
    if (!withTime) return text;
    var hours = String(date.getUTCHours()).padStart(2, "0");
    var minutes = String(date.getUTCMinutes()).padStart(2, "0");
    return text + ", " + hours + ":" + minutes + " UTC";
  }

  function readTimings() {
    var node = document.getElementById("timings-data");
    if (!node) return null;
    try {
      return JSON.parse(node.textContent);
    } catch (error) {
      console.error("Could not parse embedded timings dataset:", error);
      return null;
    }
  }

  /* ---------- Bound text values ---------- */
  function applyBindings(data) {
    var totals = data.totals || {};
    var env = data.environment || {};
    var settings = data.settings || {};
    var protocol = data.protocol || {};
    var scenarios = Array.isArray(data.scenarios) ? data.scenarios : [];
    var runs = protocol.measured_runs;
    var warmups = protocol.warmups_discarded;

    var fastest = null;
    var slowest = null;
    scenarios.forEach(function (scenario) {
      if (!fastest || scenario.cli.median_ms < fastest.cli.median_ms) fastest = scenario;
      if (!slowest || scenario.cli.median_ms > slowest.cli.median_ms) slowest = scenario;
    });

    var settingsText = [
      settings.render_dpi != null ? settings.render_dpi + " DPI" : null,
      settings.max_preview_pages != null ? settings.max_preview_pages + " preview pages" : null,
      settings.timeout_seconds != null ? settings.timeout_seconds + " s timeout" : null,
      settings.max_upload_mb != null ? settings.max_upload_mb + " MB upload" : null,
      settings.reference_diff_threshold != null ? settings.reference_diff_threshold + " diff threshold" : null,
      settings.output_format ? settings.output_format + " output" : null
    ].filter(Boolean).join(" · ");

    var ratio = totals.median_cli_ms > 0 && typeof totals.median_pipeline_ms === "number"
      ? ((totals.median_pipeline_ms / totals.median_cli_ms) * 100).toFixed(1) + "%"
      : "—";

    var map = {
      "hero-cli": fmtMs(totals.median_cli_ms),
      "hero-pipeline": fmtMs(totals.median_pipeline_ms),
      "hero-scenarios": totals.scenarios != null ? totals.scenarios : scenarios.length,
      "hero-generated": fmtDate(data.generated_at, false),
      "runs": runs != null ? runs : "",
      "warmups": warmups != null ? warmups : "",
      "stat-scenarios": totals.scenarios != null ? totals.scenarios : scenarios.length,
      "stat-cli-median": fmtMs(totals.median_cli_ms),
      "stat-pipeline-median": fmtMs(totals.median_pipeline_ms),
      "stat-ratio": ratio,
      "stat-fastest": fmtMs(totals.fastest_cli_median_ms),
      "stat-slowest": fmtMs(totals.slowest_cli_median_ms),
      "stat-fastest-title": fastest ? fastest.title : "—",
      "stat-slowest-title": slowest ? slowest.title : "—",
      "stat-runs": runs != null ? runs : "",
      "env-os": [env.os, env.os_build ? "build " + env.os_build : null, env.architecture].filter(Boolean).join(" · "),
      "env-cpu": [
        env.cpu,
        env.logical_cpus ? env.logical_cpus + " logical CPUs" : null,
        env.memory_gb ? env.memory_gb + " GB RAM" : null
      ].filter(Boolean).join(" · "),
      "env-python": [
        env.python_implementation,
        env.python,
        env.scriptguard ? "scriptguard " + env.scriptguard : null
      ].filter(Boolean).join(" · "),
      "env-settings": settingsText,
      "env-generated": fmtDate(data.generated_at, true),
      "dataset-schema": data.schema || "scriptguard.timings.v1",
      "protocol-cli": protocol.cli || "",
      "protocol-pipeline": protocol.pipeline || "",
      "protocol-warmups": protocol.warmups || "",
      "protocol-statistics": protocol.statistics || ""
    };

    var nodes = document.querySelectorAll("[data-bind]");
    Array.prototype.forEach.call(nodes, function (node) {
      var key = node.getAttribute("data-bind");
      if (key && Object.prototype.hasOwnProperty.call(map, key)) {
        var value = map[key];
        if (value !== null && value !== undefined && value !== "") {
          node.textContent = String(value);
        }
      }
    });
  }

  /* ---------- Bar charts ---------- */
  function buildChart(listId, kind, scenarios) {
    var list = document.getElementById(listId);
    if (!list) return;
    list.textContent = "";

    var statsKey = kind === "pipeline" ? "pipeline" : "cli";
    var max = 0;
    scenarios.forEach(function (scenario) {
      var stats = scenario[statsKey];
      if (stats && typeof stats.median_ms === "number" && stats.median_ms > max) max = stats.median_ms;
    });

    scenarios.forEach(function (scenario) {
      var stats = scenario[statsKey];
      if (!stats) return;
      var li = document.createElement("li");
      var row = document.createElement("button");
      row.type = "button";
      row.className = "bar-row";
      row.setAttribute("data-scenario", scenario.id);
      row.setAttribute("aria-pressed", "false");
      row.setAttribute(
        "aria-label",
        scenario.title + " — " + (statsKey === "cli" ? "CLI wall clock" : "in-process pipeline") +
          " median " + fmtMsExact(stats.median_ms) + ", p95 " + fmtMsExact(stats.p95_ms) +
          ". Inspect this scenario."
      );

      var name = el("span", "bar-name");
      var dot = el("span", "bar-dot " + statusClass(scenario.status));
      dot.setAttribute("aria-hidden", "true");
      name.appendChild(dot);
      name.appendChild(document.createTextNode(scenario.title));

      var track = el("span", "bar-track");
      track.setAttribute("aria-hidden", "true");
      var fill = el("span", "bar-fill" + (statsKey === "pipeline" ? " pipe" : ""));
      var widthPct = max > 0 ? (stats.median_ms / max) * 100 : 0;
      fill.style.width = widthPct.toFixed(2) + "%";
      track.appendChild(fill);

      var p95 = el("span", "bar-p95");
      var p95Pct = max > 0 ? Math.min(100, (stats.p95_ms / max) * 100) : 0;
      p95.style.left = p95Pct.toFixed(2) + "%";
      p95.title = "p95 " + fmtMsExact(stats.p95_ms);
      track.appendChild(p95);

      var value = el("span", "bar-value", fmtMs(stats.median_ms));

      row.appendChild(name);
      row.appendChild(track);
      row.appendChild(value);
      li.appendChild(row);
      list.appendChild(li);
    });
  }

  /* ---------- Scenario explorer ---------- */
  function initExplorer(data) {
    var scenarios = Array.isArray(data.scenarios) ? data.scenarios : [];
    var stageLabels = data.stage_labels || {};
    var warmups = (data.protocol && data.protocol.warmups_discarded) || 0;

    var tabsEl = document.getElementById("scenario-tabs");
    var panel = document.getElementById("scenario-panel");
    if (!tabsEl || !panel || !scenarios.length) return;

    var titleEl = document.getElementById("sc-title");
    var blurbEl = document.getElementById("sc-blurb");
    var pillEl = document.getElementById("sc-pill");
    var exitEl = document.getElementById("sc-exit");
    var factsEl = document.getElementById("sc-facts");
    var inputsEl = document.getElementById("sc-inputs");
    var checksEl = document.getElementById("sc-checks");
    var statsEl = document.getElementById("sc-stats");
    var stagesEl = document.getElementById("sc-stages");
    var rawEl = document.getElementById("sc-raw");

    var tabButtons = [];
    var byId = {};
    scenarios.forEach(function (scenario) { byId[scenario.id] = scenario; });

    function addFact(label, value) {
      var wrap = document.createElement("div");
      wrap.appendChild(el("dt", null, label));
      wrap.appendChild(el("dd", null, value));
      factsEl.appendChild(wrap);
    }

    function buildStatsTable(scenario) {
      statsEl.textContent = "";
      var thead = document.createElement("thead");
      var headRow = document.createElement("tr");
      ["Measure", "CLI wall clock", "Pipeline"].forEach(function (label) {
        var th = el("th", null, label);
        th.scope = "col";
        headRow.appendChild(th);
      });
      thead.appendChild(headRow);
      statsEl.appendChild(thead);

      var tbody = document.createElement("tbody");
      var rows = [
        ["Min", "min_ms", false],
        ["Median", "median_ms", true],
        ["Mean", "mean_ms", false],
        ["p95", "p95_ms", false],
        ["Max", "max_ms", false],
        ["Std dev", "stdev_ms", false]
      ];
      rows.forEach(function (spec) {
        var tr = document.createElement("tr");
        if (spec[2]) tr.className = "median";
        tr.appendChild(el("td", null, spec[0]));
        tr.appendChild(el("td", null, fmtMsExact(scenario.cli[spec[1]])));
        tr.appendChild(el("td", null, fmtMsExact(scenario.pipeline[spec[1]])));
        tbody.appendChild(tr);
      });

      var derived = [
        ["Startup overhead", fmtMsExact(scenario.startup_overhead_median_ms) + " · median CLI − median pipeline"],
        ["Pipeline share of CLI", (scenario.pipeline_share_of_cli_pct != null ? scenario.pipeline_share_of_cli_pct : "—") + "% of median wall clock"],
        ["Measured runs", scenario.cli.runs_ms.length + " CLI + " + scenario.pipeline.runs_ms.length + " pipeline · " + warmups + " warm-ups discarded"]
      ];
      derived.forEach(function (pair) {
        var tr = el("tr", "derived");
        tr.appendChild(el("td", null, pair[0]));
        var td = el("td", null, pair[1]);
        td.colSpan = 2;
        tr.appendChild(td);
        tbody.appendChild(tr);
      });
      statsEl.appendChild(tbody);
    }

    function buildRawRuns(scenario) {
      rawEl.textContent = "";
      var groups = [
        { title: "CLI wall clock · individual runs (ms)", runs: scenario.cli.runs_ms },
        { title: "In-process pipeline · individual runs (ms)", runs: scenario.pipeline.runs_ms }
      ];
      groups.forEach(function (group) {
        var wrap = el("div", "raw-group");
        wrap.appendChild(el("h5", null, group.title));
        var max = Math.max.apply(null, group.runs);
        var chips = el("div", "run-chips");
        group.runs.forEach(function (value, index) {
          var chip = el("span", "run-chip" + (value === max ? " is-max" : ""), numberFmt.format(value));
          chip.title = "Run " + (index + 1) + ": " + fmtMsExact(value);
          chips.appendChild(chip);
        });
        wrap.appendChild(chips);
        rawEl.appendChild(wrap);
      });
      rawEl.appendChild(el("p", "raw-note", "Runs are listed in execution order. The slowest run in each series is outlined. The script discards " + warmups + " warm-up cycles per scenario and verifies every exit code and status before accepting a run."));
    }

    function buildStages(scenario) {
      stagesEl.textContent = "";
      var order = Array.isArray(scenario.stage_order) ? scenario.stage_order : Object.keys(scenario.stages_ms || {});
      var total = 0;
      var max = 0;
      order.forEach(function (stage) {
        var value = scenario.stages_ms[stage];
        if (typeof value === "number") {
          total += value;
          if (value > max) max = value;
        }
      });
      order.forEach(function (stage) {
        var value = scenario.stages_ms[stage];
        if (typeof value !== "number") return;
        var li = document.createElement("li");
        li.appendChild(el("span", "stage-name", stageLabels[stage] || stage));
        var track = el("span", "stage-track");
        var fill = el("span", "stage-fill");
        fill.style.width = (max > 0 ? (value / max) * 100 : 0).toFixed(2) + "%";
        track.appendChild(fill);
        li.appendChild(track);
        var share = total > 0 ? ((value / total) * 100).toFixed(1) : "0.0";
        li.appendChild(el("span", "stage-val", fmtMsExact(value) + " · " + share + "%"));
        stagesEl.appendChild(li);
      });
    }

    function renderPanel(scenario) {
      titleEl.textContent = scenario.title;
      blurbEl.textContent = scenario.blurb || "";
      pillEl.textContent = statusLabel(scenario.status);
      pillEl.className = "pill " + statusClass(scenario.status);
      exitEl.textContent = "exit " + scenario.exit_code;

      factsEl.textContent = "";
      addFact("Findings", String(scenario.findings_count));
      addFact("Extracted", intFmt.format(scenario.extracted_chars) + " chars");
      addFact("Primary script", scenario.primary_script || "—");
      addFact("Complete", scenario.complete ? "yes" : "no");
      addFact("Pipeline share", scenario.pipeline_share_of_cli_pct != null ? scenario.pipeline_share_of_cli_pct + "%" : "—");

      inputsEl.textContent = "";
      (scenario.inputs || []).forEach(function (input) {
        var li = document.createElement("li");
        li.appendChild(el("span", "role-tag", ROLE_LABEL[input.role] || input.role));
        li.appendChild(el("code", "input-path", input.path));
        var bytes = el("span", "input-bytes", fmtBytes(input.bytes));
        bytes.title = intFmt.format(input.bytes) + " bytes";
        li.appendChild(bytes);
        inputsEl.appendChild(li);
      });

      checksEl.textContent = "";
      var checks = scenario.checks || {};
      var seen = {};
      var ordered = CHECK_ORDER.filter(function (id) { return Object.prototype.hasOwnProperty.call(checks, id); });
      Object.keys(checks).forEach(function (id) {
        if (ordered.indexOf(id) === -1) ordered.push(id);
      });
      ordered.forEach(function (id) {
        if (seen[id]) return;
        seen[id] = true;
        var li = document.createElement("li");
        li.appendChild(el("code", null, id));
        li.appendChild(el("span", "pill " + statusClass(checks[id]), statusLabel(checks[id])));
        checksEl.appendChild(li);
      });

      buildStatsTable(scenario);
      buildStages(scenario);
      buildRawRuns(scenario);
    }

    function selectScenario(id, focusTab) {
      var scenario = byId[id];
      if (!scenario) return;
      tabButtons.forEach(function (button) {
        var active = button.getAttribute("data-id") === id;
        button.setAttribute("aria-selected", active ? "true" : "false");
        button.setAttribute("tabindex", active ? "0" : "-1");
        if (active) {
          panel.setAttribute("aria-labelledby", button.id);
          if (focusTab) button.focus();
        }
      });
      var rows = document.querySelectorAll(".bar-row[data-scenario]");
      Array.prototype.forEach.call(rows, function (row) {
        var active = row.getAttribute("data-scenario") === id;
        row.classList.toggle("is-active", active);
        row.setAttribute("aria-pressed", active ? "true" : "false");
      });
      renderPanel(scenario);
    }

    scenarios.forEach(function (scenario) {
      var button = document.createElement("button");
      button.type = "button";
      button.className = "tab-btn";
      button.id = "tab-" + scenario.id;
      button.setAttribute("role", "tab");
      button.setAttribute("aria-selected", "false");
      button.setAttribute("aria-controls", "scenario-panel");
      button.setAttribute("tabindex", "-1");
      button.setAttribute("data-id", scenario.id);
      var dot = el("span", "tab-dot " + statusClass(scenario.status));
      dot.setAttribute("aria-hidden", "true");
      button.appendChild(dot);
      button.appendChild(document.createTextNode(scenario.title));
      button.addEventListener("click", function () { selectScenario(scenario.id, false); });
      tabsEl.appendChild(button);
      tabButtons.push(button);
    });

    tabsEl.addEventListener("keydown", function (event) {
      var currentIndex = tabButtons.indexOf(document.activeElement);
      if (currentIndex === -1) return;
      var nextIndex = null;
      if (event.key === "ArrowRight" || event.key === "ArrowDown") nextIndex = (currentIndex + 1) % tabButtons.length;
      else if (event.key === "ArrowLeft" || event.key === "ArrowUp") nextIndex = (currentIndex - 1 + tabButtons.length) % tabButtons.length;
      else if (event.key === "Home") nextIndex = 0;
      else if (event.key === "End") nextIndex = tabButtons.length - 1;
      if (nextIndex === null) return;
      event.preventDefault();
      selectScenario(tabButtons[nextIndex].getAttribute("data-id"), true);
    });

    document.addEventListener("click", function (event) {
      var target = event.target;
      var row = target && target.closest ? target.closest(".bar-row[data-scenario]") : null;
      if (row) selectScenario(row.getAttribute("data-scenario"), false);
    });

    var initial = byId["altered_extraction"] ? "altered_extraction" : scenarios[0].id;
    selectScenario(initial, false);
  }

  /* ---------- Copy buttons ---------- */
  function legacyCopy(text) {
    var area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    area.style.opacity = "0";
    document.body.appendChild(area);
    area.select();
    var ok = false;
    try {
      ok = document.execCommand("copy");
    } catch (error) {
      ok = false;
    }
    document.body.removeChild(area);
    return ok;
  }

  function copyText(text) {
    if (navigator.clipboard && typeof navigator.clipboard.writeText === "function") {
      return navigator.clipboard.writeText(text).then(
        function () { return true; },
        function () { return legacyCopy(text); }
      );
    }
    return Promise.resolve(legacyCopy(text));
  }

  function initCopyButtons() {
    var buttons = document.querySelectorAll(".copy-btn[data-copy]");
    Array.prototype.forEach.call(buttons, function (button) {
      var timer = null;
      var original = button.textContent;
      button.addEventListener("click", function () {
        var target = document.getElementById(button.getAttribute("data-copy"));
        if (!target) return;
        var text = (target.innerText || target.textContent || "").replace(/\r\n/g, "\n");
        copyText(text).then(function (ok) {
          button.textContent = ok ? "Copied" : "Press Ctrl+C";
          button.classList.toggle("copied", !!ok);
          if (!ok && window.getSelection && document.createRange) {
            var range = document.createRange();
            range.selectNodeContents(target);
            var selection = window.getSelection();
            selection.removeAllRanges();
            selection.addRange(range);
          }
          if (timer) window.clearTimeout(timer);
          timer = window.setTimeout(function () {
            button.textContent = original;
            button.classList.remove("copied");
          }, 1800);
        });
      });
    });
  }

  /* ---------- Reveal on scroll (progressive enhancement) ---------- */
  function initReveal() {
    if (!("IntersectionObserver" in window)) return;
    if (window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var nodes = document.querySelectorAll(
      ".why-card, .check-card, .steps > li, .panel-card, .stat-card, .protocol-card, .charts-card, .explorer, .shot, .anatomy, .limit-card, .unsupported, .cta-panel"
    );
    if (!nodes.length) return;
    var observer = new IntersectionObserver(function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var node = entry.target;
        node.classList.add("is-visible");
        observer.unobserve(node);
        var delay = Number(node.getAttribute("data-reveal-delay") || 0);
        window.setTimeout(function () {
          node.classList.remove("reveal", "is-visible");
          node.style.transitionDelay = "";
        }, 650 + delay);
      });
    }, { rootMargin: "0px 0px -6% 0px", threshold: 0.06 });

    Array.prototype.forEach.call(nodes, function (node, index) {
      var delay = (index % 4) * 45;
      node.setAttribute("data-reveal-delay", String(delay));
      node.style.transitionDelay = delay + "ms";
      node.classList.add("reveal");
      observer.observe(node);
    });
  }

  /* Keep anchor targets flush under the sticky header at every width. */
  function initHeaderOffset() {
    var header = document.querySelector(".site-header");
    if (!header) return;
    var root = document.documentElement;
    function sync() {
      root.style.setProperty("--header-offset", header.offsetHeight + "px");
    }
    sync();
    window.addEventListener("resize", sync);
    if ("ResizeObserver" in window) new ResizeObserver(sync).observe(header);
  }

  function init() {
    initHeaderOffset();
    var data = readTimings();
    if (!data) return;
    applyBindings(data);
    var scenarios = Array.isArray(data.scenarios) ? data.scenarios : [];
    var chartScenarios = scenarios.slice().sort(function (a, b) {
      return a.cli.median_ms - b.cli.median_ms;
    });
    buildChart("cli-chart", "cli", chartScenarios);
    buildChart("pipeline-chart", "pipeline", chartScenarios);
    initExplorer(data);
    initCopyButtons();
    initReveal();
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
