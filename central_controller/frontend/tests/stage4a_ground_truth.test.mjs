import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("Stage 4A: clientPointToRoomCoords maps CSS-scaled clicks accurately with margins and Y-axis orientation", async () => {
  const { clientPointToRoomCoords } = await loadFrontendModule("src/components/processing/HeatmapCanvas.jsx");

  const margin = { top: 26, right: 24, bottom: 38, left: 44 };
  const canvasW = 300;
  const canvasH = 340;
  const plotW = canvasW - margin.left - margin.right; // 232
  const plotH = canvasH - margin.top - margin.bottom; // 276
  const roomLength = 5.0;
  const roomWidth = 8.0;

  // CSS renders canvas at 0.5x scale offset at (100, 50)
  const rect = { left: 100, top: 50, width: canvasW * 0.5, height: canvasH * 0.5 };
  const layout = { canvasW, canvasH, margin, plotW, plotH, roomLength, roomWidth };

  // Center of plot -> (2.50, 4.00)
  const centerClientX = 100 + (margin.left + plotW * 0.5) * 0.5;
  const centerClientY = 50 + (margin.top + plotH * 0.5) * 0.5;
  assert.deepEqual(clientPointToRoomCoords(centerClientX, centerClientY, rect, layout), { x: 2.5, y: 4.0 });

  // Top-left of plot -> (0.00, 8.00) because Y=0 is at bottom!
  const topLeftX = 100 + margin.left * 0.5;
  const topLeftY = 50 + margin.top * 0.5;
  assert.deepEqual(clientPointToRoomCoords(topLeftX, topLeftY, rect, layout), { x: 0.0, y: 8.0 });

  // Bottom-right of plot -> (5.00, 0.00)
  const botRightX = 100 + (margin.left + plotW) * 0.5;
  const botRightY = 50 + (margin.top + plotH) * 0.5;
  assert.deepEqual(clientPointToRoomCoords(botRightX, botRightY, rect, layout), { x: 5.0, y: 0.0 });

  // Far outside plot margin -> null
  assert.equal(clientPointToRoomCoords(102, 52, rect, layout), null);
});

test("Stage 4A: LiveGroundTruthLogger syncs UTC clock, logs clicks on map, supports undo/delete, and saves GT CSV", async () => {
  const { SessionsPage } = await loadFrontendModule("src/pages/SessionsPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");
  globalThis.localStorage.clear();

  const origFetch = globalThis.fetch;
  let savedGtPayload = null;
  // Server UTC epoch: 2026-12-25T15:00:30.000Z (safely mid-minute so sub-second jitter stays 15:00:)
  const serverEpochSeconds = Date.parse("2026-12-25T15:00:30.000Z") / 1000;

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    if (sUrl === "/api/time") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          utc_iso: "2026-12-25T15:00:30+00:00",
          epoch_seconds: serverEpochSeconds,
          utc_offset_seconds: 10800,
        }),
      };
    }
    if (sUrl === "/api/room-profiles") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          { profile_id: "room-gt1", name: "غرفة القياس", room_length: 5.0, room_width: 8.0, cell_size: 1.0, devices: { TX1: [0, 4], RX1: [5, 4] } },
        ],
      };
    }
    if (sUrl === "/api/sessions") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          {
            session_id: "sess-live-1",
            name: "Active Session",
            status: "Recording",
            selected_receivers: ["rx-1"],
            network_selections: {},
            schema_id: "vtw-default-rssi-v1",
            schema_version: 1,
            output_formats: ["CSV"],
            recording_config: {},
            storage_config: {},
            created_at: "2026-12-25T14:55:00Z",
          },
        ],
      };
    }
    if (sUrl === "/api/sessions/sess-live-1/recordings") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [{ recording_id: "rec-1", device_id: "rx-1", status: "Recording", measurement_count: 15 }],
      };
    }
    if (sUrl === "/api/sessions/sess-live-1/ground-truth" && opts.method === "POST") {
      savedGtPayload = JSON.parse(opts.body);
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          filename: "gt_sess-live-1.csv",
          rows: savedGtPayload.markers.length,
          columns: ["time", "person", "x", "y", "Start", "ID", "X", "Y"],
          compatible_pipelines: ["pipeline_a_v5", "pipeline_b_comprehensive"],
          ground_truth_path: "/data/ground_truth/sess-live-1/abc_gt_sess-live-1.csv",
          csv_content: "time,person,x,y,Start,ID,X,Y\n",
        }),
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(SessionsPage, {
          devices: [{ device_id: "rx-1", enabled: true, online: true }],
          schemas: [],
          storageConfig: { default_root: "data", allowed_roots: ["data"], available_templates: [] },
          onRefreshAll: () => {},
        })
      );
    });
    await new Promise((r) => setTimeout(r, 120));
    assert.ok(container.textContent.includes("2026-12-25 15:00:"), `Expected synced server UTC clock in: ${container.textContent}`);

    // Canvas is rendered with height=340 -> margin(26,24,38,44) -> plotH=276, aspect=5/8 -> plotW=220 (min clamped 220), canvasW=288
    const canvas = findAllNodes(container, (n) => n.tagName === "CANVAS")[0];
    assert.ok(canvas, "Room map canvas should render in LiveGroundTruthLogger");

    // Click center of canvas (react_dom_harness getBoundingClientRect returns width=640, height=360)
    // With canvasW=288, canvasH=340, margin.left=44, plotW=220, center px = 44 + 110 = 154 -> clientX = 154 * (640/288) = 342.22
    // center py = 26 + 138 = 164 -> clientY = 164 * (360/340) = 173.65
    ReactDOM.flushSync(() => {
      getProps(canvas).onClick({ clientX: 342.22, clientY: 173.65 });
    });
    assert.ok(container.textContent.includes("العلامات المسجلة (1)"));

    // Switch person to P2 and click again
    const p2Btn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.trim() === "P2")[0];
    assert.ok(p2Btn);
    ReactDOM.flushSync(() => getProps(p2Btn).onClick());
    ReactDOM.flushSync(() => {
      getProps(canvas).onClick({ clientX: 342.22, clientY: 173.65 });
    });
    assert.ok(container.textContent.includes("العلامات المسجلة (2)"));

    // Undo last marker -> back to 1 marker
    const undoBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("تراجع عن آخر علامة"))[0];
    assert.ok(undoBtn);
    ReactDOM.flushSync(() => getProps(undoBtn).onClick());
    assert.ok(container.textContent.includes("العلامات المسجلة (1)"));

    // Save GT to server
    const saveBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("حفظ ملف المرجع للجلسة"))[0];
    assert.ok(saveBtn);
    await getProps(saveBtn).onClick();
    await new Promise((r) => setTimeout(r, 80));

    assert.ok(savedGtPayload, "POST /ground-truth should have fired");
    assert.equal(savedGtPayload.format, "both");
    assert.equal(savedGtPayload.save_to_server, true);
    assert.equal(savedGtPayload.markers.length, 1);
    assert.equal(savedGtPayload.markers[0].person, "1");
    assert.ok(savedGtPayload.markers[0].timestamp_utc.startsWith("2026-12-25T15:00:"));
    assert.ok(Math.abs(savedGtPayload.markers[0].x - 2.5) <= 0.05);
    assert.ok(Math.abs(savedGtPayload.markers[0].y - 4.0) <= 0.05);
    assert.ok(container.textContent.includes("pipeline_a_v5"));
    assert.ok(container.textContent.includes("pipeline_b_comprehensive"));
  } finally {
    globalThis.fetch = origFetch;
    globalThis.localStorage.clear();
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 4A: LiveGroundTruthLogger disables clicking when Scheduled, supports align_offset_seconds, and warns on out-of-bounds", async () => {
  const { SessionsPage } = await loadFrontendModule("src/pages/SessionsPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");
  globalThis.localStorage.clear();

  const origFetch = globalThis.fetch;
  let roomFetchCount = 0;
  let recStatus = "Scheduled";
  let sessStatus = "Scheduled";
  let capturedPayload = null;

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    if (sUrl === "/api/time") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ utc_iso: "2026-12-25T15:00:02+00:00", epoch_seconds: Date.parse("2026-12-25T15:00:02Z") / 1000 }),
      };
    }
    if (sUrl === "/api/room-profiles") {
      roomFetchCount += 1;
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    }
    if (sUrl === "/api/sessions") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          {
            session_id: "sess-sched-1",
            name: "Scheduled Session",
            status: sessStatus,
            selected_receivers: ["rx-1"],
            network_selections: {},
            schema_id: "vtw-default-rssi-v1",
            schema_version: 1,
            output_formats: ["CSV"],
            recording_config: {},
            storage_config: {},
            created_at: "2026-12-25T14:55:00Z",
          },
        ],
      };
    }
    if (sUrl === "/api/sessions/sess-sched-1/recordings") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [{ recording_id: "rec-1", device_id: "rx-1", status: recStatus, measurement_count: 0 }],
      };
    }
    if (sUrl === "/api/sessions/sess-sched-1/ground-truth" && opts.method === "POST") {
      capturedPayload = JSON.parse(opts.body);
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ filename: "gt.csv", rows: 1, columns: ["time", "person", "x", "y", "Start", "ID", "X", "Y"], compatible_pipelines: ["pipeline_a_v5", "pipeline_b_comprehensive"], ground_truth_path: "/tmp/gt.csv" }),
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(SessionsPage, {
          devices: [{ device_id: "rx-1", enabled: true, online: true }],
          schemas: [],
          storageConfig: { default_root: "data", allowed_roots: ["data"], available_templates: [] },
          onRefreshAll: () => {},
          reconnectCount: 0,
        })
      );
    });
    await new Promise((r) => setTimeout(r, 100));

    // Scheduled state must NOT allow map clicking
    const canvasSched = findAllNodes(container, (n) => n.tagName === "CANVAS")[0];
    assert.ok(canvasSched);
    ReactDOM.flushSync(() => {
      getProps(canvasSched).onClick({ clientX: 342.22, clientY: 173.65 });
    });
    assert.ok(container.textContent.includes("العلامات المسجلة (0)"), "Scheduled session must ignore map clicks");

    // Reconnect with live Recording state -> refreshes room profiles and enables clicking
    recStatus = "Recording";
    sessStatus = "Recording";
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(SessionsPage, {
          devices: [{ device_id: "rx-1", enabled: true, online: true }],
          schemas: [],
          storageConfig: { default_root: "data", allowed_roots: ["data"], available_templates: [] },
          onRefreshAll: () => {},
          reconnectCount: 1,
        })
      );
    });
    await new Promise((r) => setTimeout(r, 100));
    assert.ok(roomFetchCount >= 2, "Room profiles should refresh on reconnect");

    const canvasLive = findAllNodes(container, (n) => n.tagName === "CANVAS")[0];
    ReactDOM.flushSync(() => {
      getProps(canvasLive).onClick({ clientX: 342.22, clientY: 173.65 });
    });
    assert.ok(container.textContent.includes("العلامات المسجلة (1)"));

    // Shrinking room length below marker x (~2.5) shows out-of-bounds warning
    const lenInput = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.id === "gt-room-length")[0];
    ReactDOM.flushSync(() => getProps(lenInput).onChange({ target: { value: "2" } }));
    assert.ok(container.textContent.includes("خارج أبعاد الغرفة الحالية"));

    // Restore length to 5, set align_offset_seconds=2, and save
    ReactDOM.flushSync(() => getProps(lenInput).onChange({ target: { value: "5" } }));
    const offsetInput = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.id === "gt-align-offset")[0];
    assert.ok(offsetInput);
    ReactDOM.flushSync(() => getProps(offsetInput).onChange({ target: { value: "2" } }));

    const saveBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("حفظ ملف المرجع للجلسة"))[0];
    await getProps(saveBtn).onClick();
    await new Promise((r) => setTimeout(r, 60));
    assert.equal(capturedPayload.align_offset_seconds, 2);
  } finally {
    globalThis.fetch = origFetch;
    globalThis.localStorage.clear();
    ReactDOM.flushSync(() => root.unmount());
  }
});
