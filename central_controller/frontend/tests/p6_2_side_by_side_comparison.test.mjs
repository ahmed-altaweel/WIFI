import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("P6-2: HeatmapCanvas renders colorbar bound to exact vmin/vmax range", async () => {
  const { HeatmapCanvas } = await loadFrontendModule("src/components/processing/HeatmapCanvas.jsx");

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(HeatmapCanvas, {
          roomLength: 5,
          roomWidth: 8,
          heatmap: [
            [0.25, 0.5],
            [1.0, 2.5],
          ],
          vmin: 0.25,
          vmax: 2.5,
          showColorScale: true,
          colorScaleLabel: "مقياس الدليل",
          title: "خريطة",
        })
      );
    });

    const bars = findAllNodes(container, (n) => String(n.className).split(/\s+/).includes("heatmap-colorbar"));
    assert.equal(bars.length, 1, "HeatmapCanvas should render .heatmap-colorbar when showColorScale=true");
    assert.ok(bars[0].textContent.includes("0.25"), `Expected vmin 0.25 in colorbar, got: ${bars[0].textContent}`);
    assert.ok(bars[0].textContent.includes("2.5"), `Expected vmax 2.5 in colorbar, got: ${bars[0].textContent}`);
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P6-2: Side-by-side Original vs Improved viewer handles scrubbing race, unequal counts, single-side errors, and settled playback", async () => {
  const { PipelineBResults } = await loadFrontendModule("src/components/processing/PipelineBResults.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;

  const origStagePayload = {
    status: "Completed",
    data: {
      method: "Original",
      threshold: 0.4,
      runtime_s: 0.12,
      metrics: { "Number of Sources": 2 },
      room: { length: 5, width: 8, cell_size: 1, devices: { TX1: [0, 4], RX1: [0, 4] } },
      link_names: ["RX1-TX1"],
      counts: {
        columns: ["Start", "Period", "Sources", "Peak"],
        rows: [
          { Start: "2026-12-23 12:45:00", Period: "PERSON", Sources: 1, Peak: 1.2 },
          { Start: "2026-12-23 12:45:05", Period: "PERSON", Sources: 1, Peak: 1.8 },
          { Start: "2026-12-23 12:45:10", Period: "PERSON", Sources: 0, Peak: 0.3 },
        ],
      },
      sources: {
        columns: ["Start", "Rank", "X", "Y", "Score"],
        rows: [
          { Start: "2026-12-23 12:45:00", Rank: 1, X: 2.1, Y: 3.4, Score: 1.2, Links: [0] },
          { Start: "2026-12-23 12:45:05", Rank: 1, X: 2.4, Y: 4.1, Score: 1.8, Links: [0] },
        ],
      },
    },
  };

  // Unequal frame count: Improved only has 2 frames
  const imprStagePayload = {
    status: "Completed",
    data: {
      method: "Improved",
      threshold: 0.5,
      runtime_s: 0.15,
      metrics: { "Number of Sources": 2 },
      room: { length: 5, width: 8, cell_size: 1, devices: { TX1: [0, 4], RX1: [0, 4] } },
      link_names: ["RX1-TX1"],
      counts: {
        columns: ["Start", "Period", "Sources", "Peak"],
        rows: [
          { Start: "2026-12-23 12:45:00", Period: "PERSON", Sources: 1, Peak: 2.0 },
          { Start: "2026-12-23 12:45:05", Period: "PERSON", Sources: 1, Peak: 2.5 },
        ],
      },
      sources: {
        columns: ["Start", "Rank", "X", "Y", "Score"],
        rows: [
          { Start: "2026-12-23 12:45:00", Rank: 1, X: 2.2, Y: 3.5, Score: 2.0, Links: [0] },
          { Start: "2026-12-23 12:45:05", Rank: 1, X: 2.5, Y: 4.2, Score: 2.5, Links: [0] },
        ],
      },
    },
  };

  const heatmapCalls = [];
  let resolveSlowFrame0Orig = null;
  let failImprovedFrame1 = false;

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    if (sUrl.endsWith("/stages/original_localization")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => origStagePayload };
    }
    if (sUrl.endsWith("/stages/improved_localization")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => imprStagePayload };
    }
    if (sUrl.includes("/heatmap?")) {
      heatmapCalls.push({ url: sUrl, signal: opts.signal });
      const u = new URL("http://localhost" + sUrl);
      const method = u.searchParams.get("method");
      const frame = Number(u.searchParams.get("frame_index"));

      if (method === "Original" && frame === 0 && resolveSlowFrame0Orig === null) {
        return new Promise((resolve) => {
          resolveSlowFrame0Orig = () =>
            resolve({
              ok: true,
              status: 200,
              headers: { get: () => "application/json" },
              json: async () => ({ frame_index: 0, method: "Original", values: [[1.2]], max_val: 1.2 }),
            });
        });
      }
      if (method === "Improved" && frame === 1 && failImprovedFrame1) {
        return {
          ok: false,
          status: 404,
          statusText: "Not Found",
          headers: { get: () => "application/json" },
          json: async () => ({ detail: "خريطة Improved غير متوفرة لهذه النافذة" }),
          text: async () => "",
        };
      }
      const val = method === "Original" ? 1.2 + frame * 0.6 : 2.0 + frame * 0.5;
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ frame_index: frame, method, values: [[val]], max_val: val }),
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(PipelineBResults, {
          run: { run_id: "run-cmp", pipeline_id: "pipeline_b_comprehensive" },
          activeStageId: "localization_comparison",
          stageData: {
            status: "Completed",
            data: {
              summary: { original_sources: 2, improved_sources: 2 },
              comparison_table: { columns: ["Metric", "Original", "Improved"], rows: [], total_rows: 0 },
            },
            artifacts: {},
          },
        })
      );
    });
    await new Promise((r) => setTimeout(r, 50));

    // Must render synchronized slider & Play button + both maps
    const slider = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.type === "range")[0];
    assert.ok(slider, "Side-by-side viewer should render a synchronized window range slider");
    assert.equal(Number(getProps(slider).max), 2, "Slider max should follow max frame count across both methods (3 frames -> max=2)");

    // Scrub rapidly to frame 1 while frame 0 Original is still pending -> frame 0 signal must abort and frame 1 value (1.8) must win
    const frame0Signal = heatmapCalls.find((c) => c.url.includes("method=Original") && c.url.includes("frame_index=0"))?.signal;
    failImprovedFrame1 = true;
    ReactDOM.flushSync(() => getProps(slider).onChange({ target: { value: "1" } }));
    await new Promise((r) => setTimeout(r, 30));

    assert.equal(frame0Signal?.aborted, true, "Rapid scrub must abort in-flight frame 0 fetch");
    if (resolveSlowFrame0Orig) resolveSlowFrame0Orig();
    await new Promise((r) => setTimeout(r, 30));

    // Original frame 1 (1.8) must be rendered, and Improved frame 1 failure must show Arabic fallback without crashing Original
    assert.ok(container.textContent.includes("1.8"), `Expected Original frame 1 max_val 1.8, got: ${container.textContent}`);
    assert.ok(container.textContent.includes("غير متوفرة"), "Single-side frame failure should show Arabic fallback");

    // Scrub to frame 2 (out of bounds for Improved which only has 2 frames)
    failImprovedFrame1 = false;
    ReactDOM.flushSync(() => getProps(slider).onChange({ target: { value: "2" } }));
    await new Promise((r) => setTimeout(r, 40));
    const imprFrame2Calls = heatmapCalls.filter((c) => c.url.includes("method=Improved") && c.url.includes("frame_index=2"));
    assert.equal(imprFrame2Calls.length, 0, "Must not fetch out-of-bounds Improved frame 2");
    assert.ok(container.textContent.includes("غير متاحة"), "Out-of-bounds Improved frame 2 should show graceful Arabic notice");
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P6-2: Side-by-side Play mode waits for current pair to settle before advancing and LocalizationViewer supports compare toggle", async () => {
  const { PipelineBResults } = await loadFrontendModule("src/components/processing/PipelineBResults.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  let releaseFrame1 = null;
  let frame1Requested = false;

  const mkStage = (method) => ({
    status: "Completed",
    data: {
      method,
      threshold: 0.4,
      runtime_s: 0.1,
      metrics: {},
      room: { length: 5, width: 8, cell_size: 1, devices: {} },
      link_names: [],
      counts: {
        columns: ["Start", "Period", "Sources"],
        rows: [
          { Start: "2026-12-23 12:45:00", Period: "PERSON", Sources: 1 },
          { Start: "2026-12-23 12:45:05", Period: "PERSON", Sources: 1 },
          { Start: "2026-12-23 12:45:10", Period: "PERSON", Sources: 1 },
        ],
      },
      sources: { columns: ["Start", "Rank", "X", "Y", "Score"], rows: [] },
    },
  });

  const frameCalls = [];
  globalThis.fetch = async (url) => {
    const sUrl = String(url);
    if (sUrl.endsWith("/stages/original_localization")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => mkStage("Original") };
    }
    if (sUrl.endsWith("/stages/improved_localization")) {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => mkStage("Improved") };
    }
    if (sUrl.includes("/heatmap?")) {
      const u = new URL("http://localhost" + sUrl);
      const frame = Number(u.searchParams.get("frame_index"));
      const method = u.searchParams.get("method");
      frameCalls.push({ method, frame });
      if (frame === 1 && method === "Original") {
        frame1Requested = true;
        return new Promise((resolve) => {
          releaseFrame1 = () =>
            resolve({
              ok: true,
              status: 200,
              headers: { get: () => "application/json" },
              json: async () => ({ frame_index: 1, method, values: [[1]], max_val: 1 }),
            });
        });
      }
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ frame_index: frame, method, values: [[1]], max_val: 1 }),
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    // Mount LocalizationViewer on original_localization with both stages completed
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(PipelineBResults, {
          run: {
            run_id: "run-play",
            pipeline_id: "pipeline_b_comprehensive",
            stages: [
              { stage_id: "original_localization", status: "Completed" },
              { stage_id: "improved_localization", status: "Completed" },
            ],
          },
          activeStageId: "original_localization",
          stageData: mkStage("Original"),
        })
      );
    });
    await new Promise((r) => setTimeout(r, 30));

    // Switch to synchronized comparison mode via toggle button
    const cmpBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("مقارنة متزامنة"))[0];
    assert.ok(cmpBtn, "LocalizationViewer should expose side-by-side comparison toggle when both methods completed");
    ReactDOM.flushSync(() => getProps(cmpBtn).onClick());
    await new Promise((r) => setTimeout(r, 40));

    // Select fast playback speed (280ms) and press Play
    const speedSel = findAllNodes(container, (n) => n.tagName === "SELECT" && getProps(n)?.["aria-label"]?.includes("سرعة"))[0];
    assert.ok(speedSel);
    ReactDOM.flushSync(() => getProps(speedSel).onChange({ target: { value: "280" } }));

    const playBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("تشغيل متزامن"))[0];
    assert.ok(playBtn);
    ReactDOM.flushSync(() => getProps(playBtn).onClick());

    // Wait 360ms -> advances from frame 0 to frame 1 (which stays pending!)
    await new Promise((r) => setTimeout(r, 360));
    assert.equal(frame1Requested, true, "Playback should advance to frame 1 once frame 0 settled");

    // Wait another 400ms while frame 1 is STILL pending -> MUST NOT skip ahead to frame 2!
    await new Promise((r) => setTimeout(r, 400));
    const frame2WhilePending = frameCalls.filter((c) => c.frame === 2);
    assert.equal(frame2WhilePending.length, 0, "Play mode must wait for frame 1 pair to settle before advancing to frame 2");

    // Now resolve frame 1 and wait 360ms -> should advance cleanly to frame 2!
    releaseFrame1();
    await new Promise((r) => setTimeout(r, 380));
    const frame2AfterSettle = frameCalls.filter((c) => c.frame === 2);
    assert.ok(frame2AfterSettle.length >= 1, "Play mode should advance to frame 2 after frame 1 settles");
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});
