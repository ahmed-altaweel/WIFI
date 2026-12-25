import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("Stage 2 (D4): SignalTimelineSelector renders RSSI preview and commits exact Pipeline B & Pipeline A interval formats", async () => {
  const {
    SignalTimelineSelector,
    buildIntervalConfigPatch,
    clampBandDrag,
    parsePeriodTimestampMs,
  } = await loadFrontendModule("src/components/processing/SignalTimelineSelector.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  // 1. Pure interval clamping & serialization check (Pipeline B)
  const t0 = parsePeriodTimestampMs("12:34:00", "2026-12-23");
  const t1 = parsePeriodTimestampMs("12:40:00", "2026-12-23");
  const t2 = parsePeriodTimestampMs("12:42:00", "2026-12-23");
  const t3 = parsePeriodTimestampMs("12:50:00", "2026-12-23");
  assert.ok(t0 && t1 && t2 && t3);

  const initBandsB = { ref: [t0, t1], empty: [t1, t2], person: [t2, t3] };
  const draggedB = clampBandDrag({
    pipelineId: "pipeline_b_comprehensive",
    bands: initBandsB,
    bandKey: "ref",
    handle: "end",
    targetMs: parsePeriodTimestampMs("12:39:00", "2026-12-23"),
    minMs: t0,
    maxMs: t3,
    linkAdjacent: true,
  });
  const patchB = buildIntervalConfigPatch("pipeline_b_comprehensive", draggedB);
  assert.deepEqual(patchB, {
    day: "2026-12-23",
    ref_start: "12:34:00",
    ref_end: "12:39:00",
    empty_start: "12:39:00",
    empty_end: "12:42:00",
    person_start: "12:42:00",
    person_end: "12:50:00",
  });

  // 2. Pure serialization check (Pipeline A)
  const draggedA = clampBandDrag({
    pipelineId: "pipeline_a_v5",
    bands: { ref: [t0, t1], analyze: [t1, t3] },
    bandKey: "analyze",
    handle: "start",
    targetMs: parsePeriodTimestampMs("12:41:00", "2026-12-23"),
    minMs: t0,
    maxMs: t3,
    linkAdjacent: true,
  });
  const patchA = buildIntervalConfigPatch("pipeline_a_v5", draggedA);
  assert.deepEqual(patchA, {
    reference_start: "2026-12-23 12:34:00",
    reference_end: "2026-12-23 12:41:00",
    analyze_start: "2026-12-23 12:41:00",
    analyze_end: "2026-12-23 12:50:00",
  });

  // 3. Component fetch + SVG pointer drag commit check
  const origFetch = globalThis.fetch;
  const requestedUrls = [];
  globalThis.fetch = async (url) => {
    requestedUrls.push(String(url));
    return {
      ok: true,
      status: 200,
      headers: { get: () => "application/json" },
      json: async () => ({
        experiment_id: "exp-sig-1",
        tz: "Etc/GMT-3",
        total_rows: 100,
        valid_rssi_rows: 100,
        bucket_seconds: 10,
        time_min_local: "2026-12-23 12:34:00",
        time_max_local: "2026-12-23 12:50:00",
        points: [
          { t: "2026-12-23 12:34:00", hms: "12:34:00", epoch_ms: t0, mean_rssi: -50, min_rssi: -52, max_rssi: -48, count: 25 },
          { t: "2026-12-23 12:42:00", hms: "12:42:00", epoch_ms: t2, mean_rssi: -51, min_rssi: -53, max_rssi: -49, count: 25 },
          { t: "2026-12-23 12:50:00", hms: "12:50:00", epoch_ms: t3, mean_rssi: -62, min_rssi: -66, max_rssi: -58, count: 50 },
        ],
      }),
    };
  };

  const commits = [];
  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(SignalTimelineSelector, {
          experiment: {
            experiment_id: "exp-sig-1",
            time_min_local: "2026-12-23 12:34:00",
            time_max_local: "2026-12-23 12:50:00",
            files: [{ file_path: "/d/rx1.csv", row_count: 100 }],
          },
          selectedFiles: ["/d/rx1.csv"],
          pipelineId: "pipeline_b_comprehensive",
          config: {
            tz: "Etc/GMT-3",
            day: "2026-12-23",
            ref_start: "12:34:00",
            ref_end: "12:40:00",
            empty_start: "12:40:00",
            empty_end: "12:42:00",
            person_start: "12:42:00",
            person_end: "12:50:00",
            window_seconds: 20,
          },
          onCommitIntervals: (patch) => commits.push(patch),
        })
      );
    });
    await new Promise((r) => setTimeout(r, 40));

    assert.ok(requestedUrls.some((u) => u.includes("/api/processing/experiments/exp-sig-1/signal-preview")));
    const svg = findAllNodes(container, (n) => n.tagName === "SVG" && getProps(n)?.viewBox === "0 0 760 225")[0];
    assert.ok(svg, "SignalTimelineSelector should render interactive SVG");
    svg.getBoundingClientRect = () => ({ left: 0, top: 0, width: 760, height: 225 });

    // Locate PERSON start handle and drag it horizontally
    const personStartHandle = findAllNodes(
      svg,
      (n) => n.tagName === "RECT" && getProps(n)?.["data-handle"] === "person-start"
    )[0];
    assert.ok(personStartHandle, "PERSON start resize handle should render on SVG");

    ReactDOM.flushSync(() => {
      getProps(personStartHandle).onPointerDown({
        clientX: 400,
        preventDefault() {},
        stopPropagation() {},
      });
    });
    ReactDOM.flushSync(() => {
      globalThis.dispatchEvent({ type: "pointermove", clientX: 450 });
    });
    ReactDOM.flushSync(() => {
      globalThis.dispatchEvent({ type: "pointerup", clientX: 450 });
    });

    assert.equal(commits.length, 1, "Releasing handle should commit updated intervals");
    assert.equal(commits[0].day, "2026-12-23");
    assert.match(commits[0].person_start, /^\d{2}:\d{2}:\d{2}$/);
    assert.equal(commits[0].empty_end, commits[0].person_start, "Linked boundary should keep EMPTY_END == PERSON_START");
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 2 (D5): ConfigConfigurator hides advanced params by default, highlights modified values, and supports per-field reset", async () => {
  const { ConfigConfigurator } = await loadFrontendModule("src/components/processing/ConfigConfigurator.jsx");

  const pipeline = {
    pipeline_id: "pipeline_b_comprehensive",
    name: "Pipeline B",
    notebook_source: "nb2.ipynb",
    stages: [],
    defaults: {
      window_seconds: 20,
      step_seconds: 5,
      alpha: 0.6,
      sigma_floor: 1.0,
      z_threshold: 3.0,
      z_floor: 2.0,
      devices: { TX1: [0, 4], RX1: [5, 4] },
    },
    schema: [
      { key: "window_seconds", label: "طول النافذة", section: "signal", type: "integer", default: 20, min: 1, max: 300, step: 1, unit: "s", required: true, description: "w" },
      { key: "step_seconds", label: "خطوة النافذة", section: "signal", type: "integer", default: 5, min: 1, max: 120, step: 1, unit: "s", required: true, description: "s" },
      { key: "alpha", label: "معامل EMA", section: "signal", type: "float", default: 0.6, min: 0.05, max: 1.0, step: 0.05, required: true, description: "a" },
      { key: "sigma_floor", label: "أرضية الضوضاء", section: "signal", type: "float", default: 1.0, min: 0.1, max: 10.0, step: 0.1, unit: "dB", required: true, description: "sf" },
      { key: "z_threshold", label: "عتبة الكشف", section: "detection", type: "float", default: 3.0, min: 0.5, max: 10.0, step: 0.1, required: true, description: "zt" },
      { key: "z_floor", label: "أرضية الدليل", section: "detection", type: "float", default: 2.0, min: 0.0, max: 10.0, step: 0.1, required: true, description: "zf" },
    ],
  };

  let latestCfg = structuredClone(pipeline.defaults);
  const container = makeNode("DIV");
  const root = createRoot(container);

  function Wrapper() {
    const [cfg, setCfg] = React.useState(latestCfg);
    return React.createElement(ConfigConfigurator, {
      pipeline,
      config: cfg,
      onChange: (next) => {
        latestCfg = next;
        setCfg(next);
      },
      savedConfigs: [],
      selectedConfigId: "",
      onSelectConfig: () => {},
      onSaveConfig: () => {},
      onRestoreDefaults: () => {},
      onValidate: () => {},
    });
  }

  try {
    ReactDOM.flushSync(() => root.render(React.createElement(Wrapper)));

    // Essential fields (window_seconds, step_seconds) visible; advanced (alpha, sigma_floor) hidden
    assert.ok(container.textContent.includes("طول النافذة"));
    assert.ok(!container.textContent.includes("معامل EMA"), "Advanced param alpha must be collapsed initially");
    assert.ok(container.textContent.includes("القيم الافتراضية"), "Header should show default state initially");

    // Edit essential field window_seconds from 20 -> 30
    const inputs = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.type !== "file");
    assert.equal(inputs.length, 2);
    ReactDOM.flushSync(() => getProps(inputs[0]).onChange({ target: { value: "30" } }));
    assert.equal(latestCfg.window_seconds, 30);

    // Highlight, modified count badge, and per-field reset button must appear
    const modFields = findAllNodes(container, (n) => String(n.className).includes("field-modified"));
    assert.equal(modFields.length, 1, "Modified field should carry .field-modified class");
    assert.ok(container.textContent.includes("1 معامل معدّل"), "Header badge should count 1 modified parameter");

    // Reveal advanced parameters on demand
    const advBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("إعدادات متقدمة"))[0];
    assert.ok(advBtn);
    assert.equal(getProps(advBtn)["aria-expanded"], false);
    ReactDOM.flushSync(() => getProps(advBtn).onClick());
    assert.ok(container.textContent.includes("معامل EMA"), "Clicking advanced toggle should reveal alpha");
    assert.ok(container.textContent.includes("أرضية الضوضاء"), "Clicking advanced toggle should reveal sigma_floor");

    // Quick reset window_seconds back to default (20)
    const resetFieldBtn = findAllNodes(
      container,
      (n) => n.tagName === "BUTTON" && getProps(n)?.["aria-label"]?.includes("طول النافذة")
    )[0];
    assert.ok(resetFieldBtn, "Modified field should offer quick per-field reset button");
    ReactDOM.flushSync(() => getProps(resetFieldBtn).onClick());
    assert.equal(latestCfg.window_seconds, 20, "Per-field reset must restore window_seconds to default 20");
    assert.ok(container.textContent.includes("القيم الافتراضية"));
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});
