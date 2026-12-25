import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("Stage 4B: runComparisonUtils computes config diffs, Arabic labels, and metric deltas accurately", async () => {
  const { computeConfigDiffRows, buildMetricsComparisonRows } = await loadFrontendModule(
    "src/components/processing/runComparisonUtils.js"
  );

  const pipelines = [
    {
      pipeline_id: "pipeline_b_comprehensive",
      schema: [
        { key: "pixel", label: "دقة البكسل (PIXEL)", unit: "m" },
        { key: "min_valid_links", label: "أقل روابط صالحة (MIN_VALID_LINKS)", unit: "" },
        { key: "improved.strategy", label: "استراتيجية الاستخراج (strategy)", unit: "" },
      ],
      defaults: { pixel: 0.05, min_valid_links: 18, improved: { strategy: "soft" } },
    },
  ];

  const cfgA = {
    pixel: 0.05,
    min_valid_links: 18,
    improved: { strategy: "soft" },
    devices: { TX1: [0, 4], RX1: [5, 4] },
    run_config: { offline_tracking: false },
  };
  const cfgB = {
    pixel: 0.1,
    min_valid_links: 14,
    improved: { strategy: "soft" },
    devices: { TX1: [0, 4], RX1: [5, 4] },
    run_config: { offline_tracking: true },
  };

  const diffOnly = computeConfigDiffRows(cfgA, cfgB, {
    pipelineAId: "pipeline_b_comprehensive",
    pipelineBId: "pipeline_b_comprehensive",
    pipelines,
    onlyDiffs: true,
  });
  assert.equal(diffOnly.length, 3);
  assert.ok(diffOnly.some((r) => r.key === "pixel" && r.label.includes("البكسل")));
  assert.ok(diffOnly.some((r) => r.key === "min_valid_links" && r.formattedB === "14"));
  assert.ok(diffOnly.some((r) => r.key === "run_config.offline_tracking" && r.label.includes("التتبع غير المتصل")));

  const allRows = computeConfigDiffRows(cfgA, cfgB, {
    pipelineAId: "pipeline_b_comprehensive",
    pipelineBId: "pipeline_b_comprehensive",
    pipelines,
    onlyDiffs: false,
  });
  assert.ok(allRows.length > diffOnly.length);

  const metricsCmp = buildMetricsComparisonRows(
    {
      run_id: "r1",
      pipeline_id: "pipeline_b_comprehensive",
      duration_seconds: 4.5,
      input_files: [{ filename: "a.csv", row_count: 100 }],
      summary: {
        summary: { "الصفوف الخام": 100, "روابط بمرجع وضوضاء صالحين": 20 },
        assessment: {
          Original: { "Number of Sources": 5, "Mean Peak Score": 1.2 },
          Improved: { "Number of Sources": 7, "Mean Peak Score": 1.5, "Person Detection Rate": 0.8 },
        },
      },
    },
    {
      run_id: "r2",
      pipeline_id: "pipeline_b_comprehensive",
      duration_seconds: 6.0,
      input_files: [{ filename: "a.csv", row_count: 100 }],
      summary: {
        summary: { "الصفوف الخام": 100, "روابط بمرجع وضوضاء صالحين": 22 },
        assessment: {
          Original: { "Number of Sources": 6, "Mean Peak Score": 1.2 },
          Improved: { "Number of Sources": 9, "Mean Peak Score": 1.8, "Person Detection Rate": 0.9 },
        },
      },
    }
  );
  assert.equal(metricsCmp.crossPipeline, false);
  const imprSrcRow = metricsCmp.rows.find((r) => r.id === "impr_sources");
  assert.equal(imprSrcRow.deltaText, "+2");
  const pdrRow = metricsCmp.rows.find((r) => r.id === "impr_pdr");
  assert.equal(pdrRow.deltaText, "+10%");
});

test("Stage 4B: RunComparisonViewer handles cross-pipeline runs, per-run geometry, mismatched frame counts, AbortController, and run list reconciliation", async () => {
  const { RunComparisonViewer } = await loadFrontendModule("src/components/processing/RunComparisonViewer.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-stage4b", "admin");

  const origFetch = globalThis.fetch;
  const authHeadersSeen = [];
  const heatmapCalls = [];
  let resolveSlowRunAFrame0 = null;

  const runA = {
    run_id: "run-v5-a",
    experiment_id: "exp-1",
    experiment_label: "تجربة V5",
    pipeline_id: "pipeline_a_v5",
    status: "Completed",
    duration_seconds: 3.2,
    created_at: "2026-12-25T10:00:00Z",
    input_files: [{ filename: "rx1.csv", row_count: 200, sha256: "aaaa" }],
    config_snapshot: {
      room_length: 5.0,
      room_width: 8.0,
      cell_size: 1.0,
      step: 1.0,
      sensitivity: 1.2,
      devices: { TX1: [0, 4], RX1: [5, 4] },
    },
    summary: {
      load: { raw_rows: 200, prepared_rows: 190 },
      calibration: { auto_parameters: { link_count: 12, blind_area_fraction: 0.05 } },
      z_scoring: { max_z: 4.5, mean_total_evidence: 1.1 },
      tracking: { total_frames: 3, unique_persons: 1, median_people: 1, max_people: 1 },
    },
    stages: [{ stage_id: "v5_joint_tracking", status: "Completed" }],
  };

  const runB = {
    run_id: "run-pb-b",
    experiment_id: "exp-2",
    experiment_label: "تجربة المسار ب",
    pipeline_id: "pipeline_b_comprehensive",
    status: "Completed",
    duration_seconds: 8.4,
    created_at: "2026-12-25T11:00:00Z",
    input_files: [{ filename: "rx1.csv", row_count: 250, sha256: "bbbb" }],
    config_snapshot: {
      room_length: 7.5,
      room_width: 10.0,
      cell_size: 0.5,
      min_valid_links: 18,
      improved: { model: "excess", strategy: "soft" },
      devices: { TX1: [0, 5], RX1: [7.5, 5] },
    },
    summary: {
      summary: { "الصفوف الخام": 250, "بعد التنظيف": 240, "روابط بمرجع وضوضاء صالحين": 20 },
      assessment: {
        Original: { "Number of Sources": 2, "Mean Peak Score": 1.1 },
        Improved: { "Number of Sources": 3, "Mean Peak Score": 1.7, "Person Detection Rate": 0.85 },
      },
    },
    stages: [
      { stage_id: "original_localization", status: "Completed" },
      { stage_id: "improved_localization", status: "Completed" },
    ],
  };

  const runC = {
    ...runB,
    run_id: "run-pb-c",
    experiment_label: "تجربة ثالثة",
  };

  const v5Stage = {
    status: "Completed",
    data: {
      room: { length: 5.0, width: 8.0 },
      devices: { TX1: [0, 4], RX1: [5, 4] },
      frames: [
        { time_label: "12:00:00", people: [{ person: 1, x: 2.0, y: 4.0, held: false }], raw_candidates: [] },
        { time_label: "12:00:01", people: [{ person: 1, x: 2.5, y: 4.2, held: false }], raw_candidates: [] },
        { time_label: "12:00:02", people: [{ person: 1, x: 3.0, y: 4.5, held: false }], raw_candidates: [] },
      ],
    },
  };

  const pbStage = {
    status: "Completed",
    data: {
      method: "Improved",
      threshold: 0.45,
      room: { length: 7.5, width: 10.0, cell_size: 0.5, devices: { TX1: [0, 5], RX1: [7.5, 5] } },
      link_names: ["RX1-TX1"],
      counts: {
        columns: ["Start", "Period", "Sources", "Peak"],
        rows: [
          { Start: "2026-12-25 12:00:00", Period: "PERSON", Sources: 1, Peak: 2.1 },
          { Start: "2026-12-25 12:00:05", Period: "PERSON", Sources: 1, Peak: 2.4 },
        ],
      },
      sources: {
        columns: ["Start", "Rank", "X", "Y", "Score"],
        rows: [
          { Start: "2026-12-25 12:00:00", Rank: 1, X: 3.1, Y: 5.0, Score: 2.1, Links: [0] },
          { Start: "2026-12-25 12:00:05", Rank: 1, X: 3.5, Y: 5.4, Score: 2.4, Links: [0] },
        ],
      },
    },
  };

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    authHeadersSeen.push(opts?.headers?.Authorization || "");
    assert.ok(!sUrl.includes("token="), "P1-10: must never pass token in URL query");

    if (sUrl.endsWith("/runs/run-v5-a")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => runA };
    }
    if (sUrl.endsWith("/runs/run-pb-b")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => runB };
    }
    if (sUrl.endsWith("/runs/run-pb-c")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => runC };
    }
    if (sUrl.endsWith("/stages/v5_joint_tracking")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => v5Stage };
    }
    if (sUrl.endsWith("/stages/improved_localization") || sUrl.endsWith("/stages/original_localization")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => pbStage };
    }
    if (sUrl.includes("/heatmap?")) {
      const u = new URL("http://localhost" + sUrl);
      const frame = Number(u.searchParams.get("frame_index"));
      const method = u.searchParams.get("method");
      heatmapCalls.push({ url: sUrl, frame, method, signal: opts.signal });
      if (sUrl.includes("run-v5-a") && frame === 0 && resolveSlowRunAFrame0 === null) {
        return new Promise((resolve) => {
          resolveSlowRunAFrame0 = () =>
            resolve({
              ok: true,
              status: 200,
              headers: { get: () => "application/json" },
              json: async () => ({ frame_index: 0, values: [[0.9]], vmax: 1.0, max_val: 0.9 }),
            });
        });
      }
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ frame_index: frame, values: [[1.4 + frame * 0.3]], vmax: 2.0, max_val: 1.4 + frame * 0.3 }),
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(RunComparisonViewer, {
          runs: [runA, runB],
          pipelines: [],
          initialRunAId: "run-v5-a",
        })
      );
    });
    await new Promise((r) => setTimeout(r, 60));

    // Must verify cross-pipeline, room-dimension mismatch, and mismatched frame-count notices
    assert.ok(container.textContent.includes("مقارنة عبر مسارين مختلفين"), "Should display cross-pipeline Arabic notice");
    assert.ok(container.textContent.includes("تختلف أبعاد الغرفة"), "Should display room dimension mismatch notice");
    assert.ok(container.textContent.includes("عدد الإطارات غير متطابق"), "Should display frame count mismatch notice");
    assert.ok(authHeadersSeen.every((h) => h === "Bearer tok-stage4b"), "All requests must use Bearer header");

    // Verify independent canvases were sized for different aspect ratios (5x8 vs 7.5x10)
    const canvases = findAllNodes(container, (n) => n.tagName === "CANVAS");
    assert.equal(canvases.length, 2);
    assert.notEqual(canvases[0].width, canvases[1].width, "Independent per-run room geometry must size canvases independently");

    // Rapidly scrub to frame 2 (out of bounds for runB which has 2 frames) while runA frame 0 is pending
    const frame0Sig = heatmapCalls.find((c) => c.url.includes("run-v5-a") && c.frame === 0)?.signal;
    const slider = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.type === "range")[0];
    assert.ok(slider);
    assert.equal(Number(getProps(slider).max), 2);

    ReactDOM.flushSync(() => getProps(slider).onChange({ target: { value: "2" } }));
    await new Promise((r) => setTimeout(r, 40));

    assert.equal(frame0Sig?.aborted, true, "Rapid scrub must abort stale in-flight heatmap request");
    if (resolveSlowRunAFrame0) resolveSlowRunAFrame0();
    await new Promise((r) => setTimeout(r, 30));

    const outOfBoundsCallsForB = heatmapCalls.filter((c) => c.url.includes("run-pb-b") && c.frame === 2);
    assert.equal(outOfBoundsCallsForB.length, 0, "Must skip out-of-bounds heatmap requests for shorter run");
    assert.ok(container.textContent.includes("انتهت إطارات التشغيل ب"), "Shorter run should display graceful Arabic end-of-frames notice");

    // Reconcile runAId/runBId safely when runs list drops run-v5-a and adds run-pb-c
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(RunComparisonViewer, {
          runs: [runB, runC],
          pipelines: [],
          initialRunAId: "run-v5-a",
        })
      );
    });
    await new Promise((r) => setTimeout(r, 50));
    assert.ok(container.textContent.includes("run-pb-b"));
    assert.ok(container.textContent.includes("run-pb-c"));

    // Fewer than 2 completed runs renders Arabic EmptyState
    ReactDOM.flushSync(() => {
      root.render(React.createElement(RunComparisonViewer, { runs: [runB], pipelines: [] }));
    });
    assert.ok(container.textContent.includes("يلزم وجود عمليتي معالجة مكتملتين على الأقل"));
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 4B: ProcessingPage wires Compare tab (3) and Arabic PDF Report trigger", async () => {
  const { ProcessingPage } = await loadFrontendModule("src/pages/ProcessingPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-proc-4b", "admin");

  const origFetch = globalThis.fetch;
  const run1 = {
    run_id: "run-101",
    experiment_id: "exp-1",
    experiment_label: "التجربة الأولى",
    pipeline_id: "pipeline_a_v5",
    status: "Completed",
    total_stages: 5,
    completed_stages: 5,
    input_files: [],
    config_snapshot: { room_length: 5, room_width: 8, cell_size: 1, devices: { TX1: [0, 4], RX1: [5, 4] } },
    stages: [],
    summary: {},
  };
  const run2 = {
    ...run1,
    run_id: "run-102",
    experiment_label: "التجربة الثانية",
  };

  globalThis.fetch = async (url) => {
    const sUrl = String(url);
    if (sUrl.endsWith("/api/processing/experiments")) return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (sUrl.endsWith("/api/processing/pipelines")) return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (sUrl.endsWith("/api/processing/configs")) return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (sUrl.endsWith("/api/room-profiles")) return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (sUrl.endsWith("/api/processing/runs")) return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [run1, run2] };
    if (sUrl.endsWith("/runs/run-101")) return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => run1 };
    if (sUrl.endsWith("/runs/run-102")) return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => run2 };
    if (sUrl.includes("/quality-check")) return { ok: false, status: 404, statusText: "Not Found", headers: { get: () => "application/json" }, json: async () => ({ detail: "Not found" }), text: async () => "" };
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(ProcessingPage, {}));
    });
    await new Promise((r) => setTimeout(r, 40));

    // Switch to Results subTab -> Arabic PDF Report button exists
    const resultsBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("التنفيذ واستكشاف النتائج"))[0];
    assert.ok(resultsBtn);
    ReactDOM.flushSync(() => getProps(resultsBtn).onClick());
    await new Promise((r) => setTimeout(r, 40));

    const pdfBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("تقرير PDF عربي"))[0];
    const cmpQuickBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("مقارنة مع تشغيل آخر"))[0];
    assert.ok(pdfBtn, "Run Dashboard must expose Arabic PDF Report button");
    assert.ok(cmpQuickBtn, "Run Dashboard must expose quick Compare button when >= 2 completed runs exist");

    // Click top tab 3. مقارنة تشغيلين
    const compareTabBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("مقارنة تشغيلين"))[0];
    assert.ok(compareTabBtn);
    ReactDOM.flushSync(() => getProps(compareTabBtn).onClick());
    await new Promise((r) => setTimeout(r, 40));
    assert.ok(container.textContent.includes("مقارنة تشغيلين جنباً إلى جنب"), "Tab 3 must mount RunComparisonViewer");
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});
