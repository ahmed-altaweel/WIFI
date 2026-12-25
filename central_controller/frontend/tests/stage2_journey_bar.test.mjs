import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : {};
}

function jsonResponse(payload) {
  return {
    ok: true,
    status: 200,
    headers: { get: () => "application/json" },
    json: async () => payload,
  };
}

test("Stage 2 (D1): evaluateJourneyStages tracks all 6 stages accurately from empty to completed", async () => {
  const { evaluateJourneyStages } = await loadFrontendModule("src/components/journeyState.js");

  // Step 0: empty system -> nextStage = devices
  const s0 = evaluateJourneyStages({});
  assert.deepEqual(
    s0.stages.map((s) => s.label),
    ["الأجهزة", "الشبكات", "هندسة الغرفة", "التسجيل", "المعالجة", "النتائج"]
  );
  assert.equal(s0.completeCount, 0);
  assert.equal(s0.nextStage.id, "devices");

  // Devices registered offline -> partial, still next = devices
  const sOffline = evaluateJourneyStages({
    devices: [{ device_id: "rx-1", online: false }],
  });
  assert.equal(sOffline.stages[0].status, "partial");
  assert.equal(sOffline.nextStage.id, "devices");

  // Step 1 complete (online device) -> nextStage = networks
  const s1 = evaluateJourneyStages({
    devices: [{ device_id: "rx-1", online: true }],
    summary: { total_devices: 1, online_devices: 1, total_discovered_networks: 0 },
  });
  assert.equal(s1.stages[0].status, "complete");
  assert.equal(s1.nextStage.id, "networks");

  // Step 2 complete -> nextStage = geometry
  const s2 = evaluateJourneyStages({
    devices: [{ device_id: "rx-1", online: true }],
    summary: { total_devices: 1, online_devices: 1, total_discovered_networks: 4 },
  });
  assert.equal(s2.stages[1].status, "complete");
  assert.equal(s2.nextStage.id, "geometry");

  // Step 3 complete via room profile -> nextStage = sessions
  const s3 = evaluateJourneyStages({
    devices: [{ device_id: "rx-1", online: true }],
    summary: { total_devices: 1, online_devices: 1, total_discovered_networks: 4 },
    roomProfiles: [{ name: "مختبر ١", room_length: 5, room_width: 4, devices: { TX1: [0, 2], RX1: [5, 2] } }],
  });
  assert.equal(s3.stages[2].status, "complete");
  assert.equal(s3.nextStage.id, "sessions");

  // Step 4 complete via recorded experiment -> nextStage = processing
  const s4 = evaluateJourneyStages({
    devices: [{ device_id: "rx-1", online: true }],
    summary: { total_devices: 1, online_devices: 1, total_discovered_networks: 4 },
    roomProfiles: [{ name: "مختبر ١", room_length: 5, room_width: 4, devices: { TX1: [0, 2], RX1: [5, 2] } }],
    experiments: [{ experiment_id: "exp-1", total_rows: 120 }],
  });
  assert.equal(s4.stages[3].status, "complete");
  assert.equal(s4.nextStage.id, "processing");

  // Step 5 & 6 complete -> allComplete + results
  const s5 = evaluateJourneyStages({
    devices: [{ device_id: "rx-1", online: true }],
    summary: { total_devices: 1, online_devices: 1, total_discovered_networks: 4 },
    roomProfiles: [{ name: "مختبر ١", room_length: 5, room_width: 4, devices: { TX1: [0, 2], RX1: [5, 2] } }],
    experiments: [{ experiment_id: "exp-1", total_rows: 120 }],
    runs: [{ run_id: "run-1", status: "Completed" }],
  });
  assert.equal(s5.allComplete, true);
  assert.equal(s5.completeCount, 6);
  assert.equal(s5.nextStage.id, "results");

  // Uploaded CSV workflow with 0 hardware devices skips directly to geometry/processing
  const sUploaded = evaluateJourneyStages({
    devices: [],
    experiments: [{ experiment_id: "up-1", total_rows: 200, source_type: "uploaded" }],
  });
  assert.equal(sUploaded.stages[3].status, "complete");
  assert.equal(sUploaded.nextStage.id, "geometry");
});

test("Stage 2 (D1): GuidedJourneyBar renders Arabic stepper, shows missing hints, and triggers target jump", async () => {
  const { GuidedJourneyBar } = await loadFrontendModule("src/components/GuidedJourneyBar.jsx");

  let jumpedTarget = null;
  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(GuidedJourneyBar, {
          currentPage: "dashboard",
          devices: [{ device_id: "rx-1", online: true }],
          summary: { total_devices: 1, online_devices: 1, total_discovered_networks: 3 },
          onNavigateTarget: (target) => {
            jumpedTarget = target;
          },
        })
      );
    });

    assert.ok(container.textContent.includes("2/6 مكتمل"));
    assert.ok(container.textContent.includes("الأجهزة"));
    assert.ok(container.textContent.includes("الشبكات"));
    assert.ok(container.textContent.includes("هندسة الغرفة"));
    assert.ok(container.textContent.includes("التسجيل"));
    assert.ok(container.textContent.includes("المعالجة"));
    assert.ok(container.textContent.includes("النتائج"));

    const nextCta = findAllNodes(
      container,
      (n) => n.tagName === "BUTTON" && n.textContent.includes("الخطوة التالية: هندسة الغرفة")
    )[0];
    assert.ok(nextCta, "Journey bar must render direct button to next missing step");
    ReactDOM.flushSync(() => getProps(nextCta).onClick());
    assert.deepEqual(jumpedTarget, { page: "processing", subTab: "setup", section: "geometry" });
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 2 (D1): ProcessingPage honors navigationIntent jumping directly to room geometry and results", async () => {
  const { ProcessingPage } = await loadFrontendModule("src/pages/ProcessingPage.jsx");

  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url) => {
    if (url === "/api/processing/experiments") {
      return jsonResponse([
        {
          experiment_id: "exp-1",
          name: "Lab-1",
          source_type: "session",
          total_rows: 100,
          files: [
            {
              file_path: "a.csv",
              filename: "a.csv",
              row_count: 100,
              receivers: ["RX1"],
              transmitters: ["TX1"],
              columns: ["Timestamp", "Receiver", "Transmitter", "RSSI_dBm", "Status"],
            },
          ],
          devices: ["TX1", "RX1"],
          transmitters: ["TX1"],
          receivers: ["RX1"],
          canonical_receivers: ["RX1"],
          status_counts: { OK: 100 },
        },
      ]);
    }
    if (url === "/api/processing/pipelines") {
      return jsonResponse([
        {
          pipeline_id: "pipeline_a_v5",
          name: "Pipeline A",
          notebook_source: "nb_a.ipynb",
          description: "Quick RTI",
          stages: [{ stage_id: "s1", name: "Stage 1" }],
          schema: [
            { key: "room_length", label: "طول الغرفة", type: "float", section: "geometry", default: 5 },
            { key: "room_width", label: "عرض الغرفة", type: "float", section: "geometry", default: 4 },
            { key: "cell_size", label: "حجم الخلية", type: "float", section: "geometry", default: 0.25 },
            { key: "devices", label: "الأجهزة", type: "devices", section: "geometry", default: { TX1: [0, 2], RX1: [5, 2] } },
          ],
          defaults: { room_length: 5, room_width: 4, cell_size: 0.25, devices: { TX1: [0, 2], RX1: [5, 2] } },
        },
        {
          pipeline_id: "pipeline_b_comprehensive",
          name: "Pipeline B",
          notebook_source: "nb.ipynb",
          description: "Comprehensive",
          stages: [{ stage_id: "s1", name: "Stage 1" }],
          schema: [
            { key: "room_length", label: "طول الغرفة", type: "float", section: "geometry", default: 5 },
            { key: "room_width", label: "عرض الغرفة", type: "float", section: "geometry", default: 4 },
            { key: "cell_size", label: "حجم الخلية", type: "float", section: "geometry", default: 0.25 },
            { key: "devices", label: "الأجهزة", type: "devices", section: "geometry", default: { TX1: [0, 2], RX1: [5, 2] } },
          ],
          defaults: { room_length: 5, room_width: 4, cell_size: 0.25, devices: { TX1: [0, 2], RX1: [5, 2] } },
        },
      ]);
    }
    if (url === "/api/processing/configs" || url === "/api/room-profiles") return jsonResponse([]);
    if (url === "/api/processing/runs") {
      return jsonResponse([
        { run_id: "run-1", pipeline_id: "pipeline_b_comprehensive", status: "Completed", stages: [{ stage_id: "s1", status: "Completed" }] },
      ]);
    }
    if (url === "/api/processing/runs/run-1") {
      return jsonResponse({
        run_id: "run-1",
        pipeline_id: "pipeline_b_comprehensive",
        status: "Completed",
        stages: [{ stage_id: "s1", name: "Stage 1", status: "Completed" }],
      });
    }
    return jsonResponse([]);
  };

  let latestSnapshot = null;
  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(ProcessingPage, {
          navigationIntent: { subTab: "setup", section: "geometry", ts: 100 },
          onProcessingSnapshotChange: (snap) => {
            latestSnapshot = snap;
          },
        })
      );
    });
    await new Promise((r) => setTimeout(r, 60));

    // Must switch to setup + geometry section directly (displaying RoomGeometryEditor canvas)
    const canvases = findAllNodes(container, (n) => n.tagName === "CANVAS");
    assert.ok(canvases.length >= 1, "Navigating with section='geometry' must open RoomGeometryEditor");
    assert.ok(latestSnapshot && latestSnapshot.subTab === "setup");

    // New navigationIntent to results must switch subTab to results
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(ProcessingPage, {
          navigationIntent: { subTab: "results", section: null, ts: 200 },
          onProcessingSnapshotChange: (snap) => {
            latestSnapshot = snap;
          },
        })
      );
    });
    await new Promise((r) => setTimeout(r, 40));
    assert.equal(latestSnapshot?.subTab, "results");
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});
