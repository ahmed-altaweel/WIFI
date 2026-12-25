import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, doc, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("Stage 4B: drawHeatmapScene renders 2x DPI print snapshots with light schematic vs dark Inferno backdrop", async () => {
  const { drawHeatmapScene, renderHeatmapSnapshot } = await loadFrontendModule(
    "src/components/processing/HeatmapCanvas.jsx"
  );

  doc.documentElement.setAttribute("data-theme", "dark");
  const origCreateElement = doc.createElement;
  const recordedDraws = [];

  doc.createElement = (tag) => {
    const node = origCreateElement(tag);
    if (String(tag).toUpperCase() === "CANVAS") {
      const fills = [];
      const transforms = [];
      node.getContext = () => ({
        setTransform(...args) {
          transforms.push(args);
        },
        clearRect() {},
        fillRect(x, y, w, h) {
          fills.push({ style: this.fillStyle, x, y, w, h });
        },
        strokeRect() {},
        beginPath() {},
        closePath() {},
        moveTo() {},
        lineTo() {},
        arc() {},
        fill() {},
        stroke() {},
        fillText() {},
        save() {},
        restore() {},
        setLineDash() {},
      });
      node.toDataURL = (mime) => {
        recordedDraws.push({ width: node.width, height: node.height, fills, transforms, mime });
        return "data:image/png;base64,MOCK2X";
      };
    }
    return node;
  };

  try {
    // 1. Schematic (no heatmap) in printMode should use crisp light-paper #f8fafc even when UI is dark
    const schematic = renderHeatmapSnapshot({
      roomLength: 5,
      roomWidth: 8,
      devices: { TX1: [0, 4], RX1: [5, 4] },
      dpr: 2,
      themeOverride: "light",
      height: 300,
    });
    assert.equal(schematic.dataUrl, "data:image/png;base64,MOCK2X");
    assert.equal(schematic.hasHeatmap, false);
    const draw1 = recordedDraws[0];
    assert.deepEqual(draw1.transforms[0], [2, 0, 0, 2, 0, 0]);
    assert.equal(draw1.height, 600);
    assert.equal(draw1.fills[0].style, "#f8fafc", "Schematic print snapshot must use light-paper background");

    // 2. Heatmap snapshot in printMode must preserve dark backdrop for Inferno perceptual accuracy
    const hmSnap = renderHeatmapSnapshot({
      roomLength: 5,
      roomWidth: 8,
      devices: { TX1: [0, 4], RX1: [5, 4] },
      heatmap: [
        [0.1, 0.8],
        [0.4, 2.0],
      ],
      vmax: 2.0,
      dpr: 2,
      themeOverride: "light",
      height: 300,
    });
    assert.equal(hmSnap.hasHeatmap, true);
    assert.equal(hmSnap.scaleBounds.displayHi, 2.0);
    const draw2 = recordedDraws[1];
    assert.equal(draw2.fills[0].style, "#090d16", "Inferno heatmap print snapshot must preserve dark scientific backdrop");
  } finally {
    doc.createElement = origCreateElement;
    doc.documentElement.setAttribute("data-theme", "dark");
  }
});

test("Stage 4B: ReportPrintView uses P1-10 header-only auth, highlights overrides, survives 404 quality/media via Promise.allSettled, and renders limitations", async () => {
  const { ReportPrintView } = await loadFrontendModule("src/components/processing/ReportPrintView.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-pdf-secret", "admin");

  const origFetch = globalThis.fetch;
  const origPrint = globalThis.window.print;
  const origCreateElement = doc.createElement;
  const origCreateObjectURL = globalThis.URL.createObjectURL;
  const origRevokeObjectURL = globalThis.URL.revokeObjectURL;

  const fetchRecords = [];
  const revokedUrls = [];
  let printedCount = 0;

  globalThis.window.print = () => {
    printedCount += 1;
  };
  globalThis.URL.createObjectURL = () => "blob:mock-png-1";
  globalThis.URL.revokeObjectURL = (u) => {
    revokedUrls.push(u);
  };

  doc.createElement = (tag) => {
    const node = origCreateElement(tag);
    if (String(tag).toUpperCase() === "CANVAS") {
      node.getContext = () => ({
        setTransform() {},
        clearRect() {},
        fillRect() {},
        strokeRect() {},
        beginPath() {},
        closePath() {},
        moveTo() {},
        lineTo() {},
        arc() {},
        fill() {},
        stroke() {},
        fillText() {},
        save() {},
        restore() {},
        setLineDash() {},
      });
      node.toDataURL = () => "data:image/png;base64,SNAPSHOT";
    }
    return node;
  };

  const pipelines = [
    {
      pipeline_id: "pipeline_b_comprehensive",
      schema: [
        { key: "pixel", label: "دقة البكسل (PIXEL)", unit: "m" },
        { key: "min_valid_links", label: "أقل روابط صالحة (MIN_VALID_LINKS)", unit: "" },
      ],
      defaults: {
        tz: "Etc/GMT-3",
        day: "2026-12-23",
        pixel: 0.05,
        min_valid_links: 18,
        room_length: 5.0,
        room_width: 8.0,
        cell_size: 1.0,
        status_ok: "detected",
        improved: { model: "excess", strategy: "soft" },
      },
    },
  ];

  const runObj = {
    run_id: "run-pdf-1",
    experiment_id: "exp-moved",
    experiment_label: "تجربة تقرير PDF",
    pipeline_id: "pipeline_b_comprehensive",
    pipeline_version: "1.0",
    status: "Completed",
    started_by: "admin",
    created_at: "2026-12-25T12:00:00Z",
    started_at: "2026-12-25T12:00:01Z",
    duration_seconds: 5.5,
    input_files: [{ filename: "rx1.csv", row_count: 180, uploading_device: "RX1", sha256: "abcdef1234567890abcd" }],
    config_snapshot: {
      tz: "Etc/GMT-3",
      day: "2026-12-23",
      ref_start: "12:00:00",
      ref_end: "12:03:00",
      empty_start: "12:03:00",
      empty_end: "12:04:00",
      person_start: "12:04:00",
      person_end: "12:08:00",
      pixel: 0.1, // overridden!
      min_valid_links: 18,
      room_length: 5.0,
      room_width: 8.0,
      cell_size: 1.0,
      status_ok: "OK", // overridden!
      devices: { TX1: [0, 4], RX1: [5, 4] },
      improved: { model: "excess", strategy: "soft" },
    },
    stages: [
      { stage_order: 12, stage_id: "original_localization", stage_name: "Original", status: "Completed", duration_seconds: 0.5 },
      { stage_order: 14, stage_id: "localization_comparison", stage_name: "Compare", status: "Completed", duration_seconds: 0.2 },
      { stage_order: 21, stage_id: "final_report", stage_name: "Final Report", status: "Completed", duration_seconds: 0.1 },
    ],
    summary: {
      summary: { "الصفوف الخام": 180 },
      assessment: { Original: { "Number of Sources": 3, "Mean Peak Score": 1.6 } },
    },
  };

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    fetchRecords.push({ url: sUrl, auth: opts?.headers?.Authorization || "" });
    assert.ok(!sUrl.includes("token="), `P1-10 violation: query token in ${sUrl}`);
    assert.equal(opts?.headers?.Authorization, "Bearer tok-pdf-secret", `Missing Bearer header for ${sUrl}`);

    if (sUrl.includes("/quality-check")) {
      // Simulate moved/missing CSV files returning 404
      return {
        ok: false,
        status: 404,
        statusText: "Not Found",
        headers: { get: () => "application/json" },
        json: async () => ({ detail: "Experiment 'exp-moved' not found" }),
        text: async () => "",
      };
    }
    if (sUrl.endsWith("/runs/run-pdf-1")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => runObj };
    }
    if (sUrl.endsWith("/stages/original_localization")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          status: "Completed",
          data: {
            method: "Original",
            room: { length: 5, width: 8, cell_size: 1, devices: { TX1: [0, 4], RX1: [5, 4] } },
            link_names: ["RX1-TX1"],
            counts: { rows: [{ Start: "2026-12-25 12:05:00", Period: "PERSON", Sources: 1, Peak: 1.9 }] },
            sources: { rows: [{ Start: "2026-12-25 12:05:00", Rank: 1, X: 2.5, Y: 4.0, Score: 1.9, Links: [0] }] },
          },
        }),
      };
    }
    if (sUrl.endsWith("/stages/localization_comparison")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          status: "Completed",
          artifacts: { comparison_png: "localization_comparison.png" },
          data: {},
        }),
      };
    }
    if (sUrl.endsWith("/stages/final_report")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          status: "Completed",
          data: {
            facts: { "الصفوف الخام": 180, "بعد التنظيف": 175 },
            limitations: ["لا تتوفر مواقع مرجعية مطابقة (Ground Truth)."],
            warnings: [],
          },
        }),
      };
    }
    if (sUrl.includes("/heatmap?")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ frame_index: 0, values: [[0.5, 1.9]], max_val: 1.9 }),
      };
    }
    if (sUrl.endsWith("/media/localization_comparison.png")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "image/png" },
        blob: async () => new Blob(["png"], { type: "image/png" }),
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(ReportPrintView, {
          run: runObj,
          pipelines,
          inline: true,
          onClose: () => {},
        })
      );
    });
    await new Promise((r) => setTimeout(r, 80));

    // Quality check 404 degraded gracefully without blocking print readiness
    assert.ok(
      container.textContent.includes("ملخص فحص الجودة بعد التسجيل غير متاح"),
      "Unavailable quality-check should show graceful Arabic notice"
    );
    assert.ok(container.textContent.includes("معدّل عن الافتراضي"), "Non-default overrides must be highlighted");
    assert.ok(container.textContent.includes("0.1"), "Overridden pixel value must appear");
    assert.ok(
      container.textContent.includes("حدود الاستنتاج والقيود المنهجية"),
      "Prominent inference limitations heading must be rendered"
    );
    assert.ok(container.textContent.includes("min_valid_links"), "Limitations must reference min_valid_links");

    // Verify all images use snapshot data: URLs or authorized blob URLs
    const imgs = findAllNodes(container, (n) => n.tagName === "IMG");
    assert.ok(imgs.length >= 3, `Expected room + heatmap + artifact images, got ${imgs.length}`);
    assert.ok(imgs.some((im) => getProps(im)?.src === "data:image/png;base64,SNAPSHOT"));
    assert.ok(imgs.some((im) => getProps(im)?.src === "blob:mock-png-1"));

    // Print button must be enabled and trigger window.print()
    const printBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("طباعة / حفظ كـ PDF"))[0];
    assert.ok(printBtn, "Print button should exist");
    assert.equal(getProps(printBtn).disabled, false, "Print button must be enabled once Promise.allSettled completes");
    ReactDOM.flushSync(() => getProps(printBtn).onClick());
    assert.equal(printedCount, 1);
  } finally {
    ReactDOM.flushSync(() => root.unmount());
    assert.ok(revokedUrls.includes("blob:mock-png-1"), "Must revoke temporary blob URLs on unmount");
    globalThis.fetch = origFetch;
    globalThis.window.print = origPrint;
    doc.createElement = origCreateElement;
    globalThis.URL.createObjectURL = origCreateObjectURL;
    globalThis.URL.revokeObjectURL = origRevokeObjectURL;
  }
});

test("Stage 4B: ReportPrintView prefers static PNG heatmap snapshots over tracking_gif for Pipeline A", async () => {
  const { ReportPrintView } = await loadFrontendModule("src/components/processing/ReportPrintView.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-v5", "admin");

  const origFetch = globalThis.fetch;
  const origCreateElement = doc.createElement;
  const fetchedUrls = [];

  doc.createElement = (tag) => {
    const node = origCreateElement(tag);
    if (String(tag).toUpperCase() === "CANVAS") {
      node.getContext = () => ({
        setTransform() {}, clearRect() {}, fillRect() {}, strokeRect() {}, beginPath() {}, closePath() {},
        moveTo() {}, lineTo() {}, arc() {}, fill() {}, stroke() {}, fillText() {}, save() {}, restore() {}, setLineDash() {},
      });
      node.toDataURL = () => "data:image/png;base64,V5SNAP";
    }
    return node;
  };

  const runV5 = {
    run_id: "run-v5-pdf",
    experiment_id: "exp-1",
    experiment_label: "تجربة V5",
    pipeline_id: "pipeline_a_v5",
    pipeline_version: "1.0",
    status: "Completed",
    input_files: [{ filename: "a.csv", row_count: 100 }],
    config_snapshot: { room_length: 5, room_width: 8, cell_size: 1, devices: { TX1: [0, 4], RX1: [5, 4] } },
    stages: [
      { stage_id: "v5_detector_calibration", status: "Completed" },
      { stage_id: "v5_joint_tracking", status: "Completed" },
      { stage_id: "v5_results_export", status: "Completed" },
    ],
    summary: { load: { raw_rows: 100, prepared_rows: 95 }, calibration: { auto_parameters: { link_count: 6 } }, tracking: { unique_persons: 1, max_people: 1, median_people: 1 } },
  };

  globalThis.fetch = async (url) => {
    const sUrl = String(url);
    fetchedUrls.push(sUrl);
    if (sUrl.endsWith("/runs/run-v5-pdf")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => runV5 };
    }
    if (sUrl.includes("/quality-check")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({ badge_variant: "success", recommendation_label: "صالح للمعالجة", summary_ar: "الجودة ممتازة", metrics: { missing_rate_pct: 0, repeat_ratio_pct: 0, stuck_links_count: 0, weak_or_unstable_count: 0, valid_links_count: 20, min_valid_links_threshold: 18 }, causes: [] }) };
    }
    if (sUrl.endsWith("/stages/v5_detector_calibration")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({ status: "Completed", data: { auto_parameters: { link_count: 6 }, room: { length: 5, width: 8 }, devices: { TX1: [0, 4], RX1: [5, 4] }, grid: { coverage: [[2, 2]] } } }) };
    }
    if (sUrl.endsWith("/stages/v5_joint_tracking")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({ status: "Completed", data: { room: { length: 5, width: 8 }, devices: { TX1: [0, 4], RX1: [5, 4] }, frames: [{ time_label: "12:00:00", people: [{ person: 1, x: 2, y: 4, held: false }], raw_candidates: [] }] } }) };
    }
    if (sUrl.endsWith("/stages/v5_results_export")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({ status: "Completed", data: { artifacts: { tracking_gif: "tracking_v5.gif" }, limitations: [] } }) };
    }
    if (sUrl.includes("/heatmap?")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({ frame_index: 0, values: [[0.8]], vmax: 1.0, max_val: 0.8 }) };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(ReportPrintView, { run: runV5, pipelines: [], inline: true, onClose: () => {} }));
    });
    await new Promise((r) => setTimeout(r, 80));

    assert.equal(fetchedUrls.some((u) => u.includes("tracking_v5.gif")), false, "Must NOT fetch heavy tracking_gif for PDF print");
    assert.ok(container.textContent.includes("tracking_v5.gif"), "Should show Arabic note explaining static PNG snapshot preference");
    assert.ok(container.textContent.includes("صالح للمعالجة"), "Should render Quality Check summary when available");
  } finally {
    ReactDOM.flushSync(() => root.unmount());
    globalThis.fetch = origFetch;
    doc.createElement = origCreateElement;
  }
});
