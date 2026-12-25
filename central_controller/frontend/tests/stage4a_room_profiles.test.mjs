import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("Stage 4A: Room Profiles load, save, duplicate, and delete inside Processing Config & Room Geometry Editor", async () => {
  const { ProcessingPage } = await loadFrontendModule("src/pages/ProcessingPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  const calls = [];
  const profileOne = {
    profile_id: "room-aaa111",
    name: "مختبر 6×10",
    description: "غرفة تجريبية",
    room_length: 6.0,
    room_width: 10.0,
    cell_size: 0.5,
    devices: { TX1: [0, 5], RX1: [6, 5] },
    presets: { pixel: 0.08, spatial_sigma: 0.4, min_valid_links: 18 },
  };
  let profiles = [profileOne];

  const mockExp = {
    experiment_id: "exp-room-1",
    name: "Room Exp",
    source_type: "session",
    file_count: 1,
    non_empty_file_count: 1,
    total_rows: 20,
    duration_seconds: 30,
    canonical_receivers: ["RX1"],
    transmitters: ["TX1"],
    status_counts: { OK: 20 },
    recommended_status_ok: "OK",
    bssid_tx_map: {},
    warnings: [],
    files: [
      {
        file_path: "/data/rx1.csv",
        filename: "rx1.csv",
        row_count: 20,
        file_size_bytes: 512,
        schema_type: "receiver_agent",
        columns: ["Timestamp", "Receiver_ID", "Transmitter_ID", "RSSI_dBm", "Status"],
        canonical_receivers: ["RX1"],
        canonical_transmitters: ["TX1"],
        status_counts: { OK: 20 },
      },
    ],
  };

  const mockPipelineB = {
    pipeline_id: "pipeline_b_comprehensive",
    name: "Pipeline B",
    notebook_source: "nb2.ipynb",
    description: "desc",
    stages: [{ stage_id: "load_data", stage_order: 1, stage_name: "Load" }],
    defaults: {
      status_ok: "detected",
      room_length: 5.0,
      room_width: 8.0,
      cell_size: 1.0,
      pixel: 0.05,
      spatial_sigma: 0.35,
      devices: { TX1: [0, 4], RX1: [0, 4] },
      improved: { frequency_ghz: null },
    },
    schema: [
      { key: "status_ok", label: "Status", section: "experiment", type: "string", default: "detected", description: "" },
      { key: "room_length", label: "الطول", section: "geometry", type: "float", default: 5.0, description: "" },
      { key: "room_width", label: "العرض", section: "geometry", type: "float", default: 8.0, description: "" },
      { key: "devices", label: "الأجهزة", section: "geometry", type: "devices", default: {}, description: "" },
    ],
  };

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    const method = opts.method || "GET";
    calls.push({ url: sUrl, method, body: opts.body ? JSON.parse(opts.body) : null });
    if (sUrl === "/api/processing/experiments") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [mockExp] };
    if (sUrl === "/api/processing/pipelines") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [mockPipelineB] };
    if (sUrl === "/api/processing/configs") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (sUrl === "/api/processing/runs") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (sUrl === "/api/room-profiles" && method === "GET") {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => profiles };
    }
    if (sUrl === "/api/room-profiles" && method === "POST") {
      const body = JSON.parse(opts.body);
      const created = { profile_id: "room-new222", ...body };
      profiles = [created, ...profiles];
      return { ok: true, status: 201, headers: { get: () => "application/json" }, json: async () => created };
    }
    if (sUrl === "/api/room-profiles/room-aaa111/duplicate" && method === "POST") {
      const dup = { ...profileOne, profile_id: "room-dup333", name: "مختبر 6×10 (نسخة)" };
      profiles = [dup, ...profiles];
      return { ok: true, status: 201, headers: { get: () => "application/json" }, json: async () => dup };
    }
    if (sUrl === "/api/room-profiles/room-dup333" && method === "DELETE") {
      profiles = profiles.filter((p) => p.profile_id !== "room-dup333");
      return { ok: true, status: 204, headers: { get: () => "" }, text: async () => "" };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => root.render(React.createElement(ProcessingPage, {})));
    await new Promise((r) => setTimeout(r, 60));

    // Switch to Pipeline B so our defaults match mockPipelineB
    const pipeCard = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("nb2.ipynb"))[0];
    assert.ok(pipeCard);
    ReactDOM.flushSync(() => getProps(pipeCard).onClick());

    // Select & load Room Profile in Processing Config header
    const roomSelect = findAllNodes(
      container,
      (n) => n.tagName === "SELECT" && getProps(n)?.["aria-label"] === "اختيار ملف تعريف غرفة"
    )[0];
    assert.ok(roomSelect, "Room profile selector should be rendered in Processing Config");
    ReactDOM.flushSync(() => getProps(roomSelect).onChange({ target: { value: "room-aaa111" } }));

    // Open Geometry section ("هندسة الغرفة ومواقع الأجهزة") and verify loaded room dimensions appear
    const geomTab = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("هندسة الغرفة"))[0];
    assert.ok(geomTab);
    ReactDOM.flushSync(() => getProps(geomTab).onClick());
    assert.ok(container.textContent.includes("6×10"), "Loaded room profile dimensions should display in Room Geometry Editor");

    // Duplicate room profile
    const dupBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("نسخ الغرفة"))[0];
    assert.ok(dupBtn);
    await getProps(dupBtn).onClick();
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(calls.some((c) => c.url === "/api/room-profiles/room-aaa111/duplicate" && c.method === "POST"));

    // Save new room profile via modal
    const saveNewBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("حفظ كملف جديد"))[0];
    assert.ok(saveNewBtn);
    ReactDOM.flushSync(() => getProps(saveNewBtn).onClick());
    const nameInput = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.id === "room-profile-name-input")[0];
    assert.ok(nameInput);
    ReactDOM.flushSync(() => getProps(nameInput).onChange({ target: { value: "غرفة جديدة" } }));
    const confirmSaveBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("حفظ ملف الغرفة"))[0];
    await getProps(confirmSaveBtn).onClick();
    await new Promise((r) => setTimeout(r, 20));
    const postCall = calls.find((c) => c.url === "/api/room-profiles" && c.method === "POST");
    assert.ok(postCall);
    assert.equal(postCall.body.name, "غرفة جديدة");
    assert.equal(postCall.body.room_length, 6);

    // Select duplicated profile and delete via ConfirmModal
    const roomSelectAfter = findAllNodes(
      container,
      (n) => n.tagName === "SELECT" && getProps(n)?.["aria-label"] === "اختيار ملف تعريف غرفة"
    )[0];
    ReactDOM.flushSync(() => getProps(roomSelectAfter).onChange({ target: { value: "room-dup333" } }));
    const delBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && getProps(n)?.["aria-label"] === "حذف ملف الغرفة المحدد")[0];
    assert.ok(delBtn);
    ReactDOM.flushSync(() => getProps(delBtn).onClick());
    const confirmDel = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("حذف نهائياً"))[0];
    assert.ok(confirmDel);
    await getProps(confirmDel).onClick();
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(calls.some((c) => c.url === "/api/room-profiles/room-dup333" && c.method === "DELETE"));
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 4A + Stage 2: RoomGeometryEditor toolbar supports duplicate/delete and syncs GuidedJourneyBar workflow", async () => {
  const { ProcessingPage } = await loadFrontendModule("src/pages/ProcessingPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  let profiles = [
    {
      profile_id: "room-geom-1",
      name: "غرفة ١",
      description: "",
      room_length: 5.0,
      room_width: 8.0,
      cell_size: 1.0,
      devices: { TX1: [0, 4], RX1: [5, 4] },
      presets: {},
    },
  ];
  const workflowSnapshots = [];

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    const method = opts.method || "GET";
    if (sUrl === "/api/processing/experiments") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (sUrl === "/api/processing/pipelines") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          {
            pipeline_id: "pipeline_a_v5",
            name: "Pipeline A",
            notebook_source: "v5.ipynb",
            description: "desc",
            stages: [{ stage_id: "s1", stage_order: 1, stage_name: "S1" }],
            defaults: { room_length: 5, room_width: 8, cell_size: 1, devices: { TX1: [0, 4], RX1: [5, 4] } },
            schema: [
              { key: "room_length", label: "الطول", section: "geometry", type: "float", default: 5, description: "" },
              { key: "room_width", label: "العرض", section: "geometry", type: "float", default: 8, description: "" },
              { key: "devices", label: "الأجهزة", section: "geometry", type: "devices", default: {}, description: "" },
            ],
          },
        ],
      };
    }
    if (sUrl === "/api/processing/configs" || sUrl === "/api/processing/runs") {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    }
    if (sUrl === "/api/room-profiles" && method === "GET") {
      return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => profiles };
    }
    if (sUrl === "/api/room-profiles/room-geom-1/duplicate" && method === "POST") {
      const dup = { ...profiles[0], profile_id: "room-geom-dup", name: "غرفة ١ (نسخة)" };
      profiles = [dup, ...profiles];
      return { ok: true, status: 201, headers: { get: () => "application/json" }, json: async () => dup };
    }
    if (sUrl === "/api/room-profiles/room-geom-dup" && method === "DELETE") {
      profiles = profiles.filter((p) => p.profile_id !== "room-geom-dup");
      return { ok: true, status: 204, headers: { get: () => "" }, text: async () => "" };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(ProcessingPage, {
          navigationIntent: { subTab: "setup", section: "geometry", ts: 500 },
          onWorkflowDataChanged: (snap) => {
            if (snap?.roomProfiles) workflowSnapshots.push(snap.roomProfiles);
          },
        })
      );
    });
    await new Promise((r) => setTimeout(r, 60));

    // Select profile directly inside the Geometry Editor toolbar
    const geomSelect = findAllNodes(
      container,
      (n) => n.tagName === "SELECT" && getProps(n)?.["aria-label"] === "ملف الغرفة في محرر الهندسة"
    )[0];
    assert.ok(geomSelect);
    ReactDOM.flushSync(() => getProps(geomSelect).onChange({ target: { value: "room-geom-1" } }));

    // Duplicate directly from Geometry Editor toolbar
    const geomDupBtn = findAllNodes(
      container,
      (n) => n.tagName === "BUTTON" && getProps(n)?.["aria-label"] === "نسخ ملف الغرفة في محرر الهندسة"
    )[0];
    assert.ok(geomDupBtn, "Geometry Editor toolbar should include duplicate button");
    await getProps(geomDupBtn).onClick();
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(workflowSnapshots[workflowSnapshots.length - 1]?.length, 2, "Duplicate should update GuidedJourneyBar roomProfiles");

    // Delete duplicated profile directly from Geometry Editor toolbar
    const geomDelBtn = findAllNodes(
      container,
      (n) => n.tagName === "BUTTON" && getProps(n)?.["aria-label"] === "حذف ملف الغرفة في محرر الهندسة"
    )[0];
    assert.ok(geomDelBtn, "Geometry Editor toolbar should include delete button");
    ReactDOM.flushSync(() => getProps(geomDelBtn).onClick());
    const confirmDel = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("حذف نهائياً"))[0];
    await getProps(confirmDel).onClick();
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(workflowSnapshots[workflowSnapshots.length - 1]?.length, 1, "Delete should update GuidedJourneyBar roomProfiles");
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});
