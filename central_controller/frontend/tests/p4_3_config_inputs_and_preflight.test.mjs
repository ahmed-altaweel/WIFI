import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("P4-3: ConfigConfigurator keeps numeric and float_list text drafts without forcing 0 or stripping separators", async () => {
  const { ConfigConfigurator } = await loadFrontendModule("src/components/processing/ConfigConfigurator.jsx");

  const pipeline = {
    pipeline_id: "pipeline_b_comprehensive",
    name: "Pipeline B",
    notebook_source: "nb.ipynb",
    stages: [],
    defaults: {
      rssi_min: -100,
      scales: [0.5, 1.0],
      devices: { TX1: [0, 4], RX1: [0, 4] },
    },
    schema: [
      { key: "rssi_min", label: "الحد الأدنى لـ RSSI", section: "signal", type: "float", default: -100, min: -130, max: -10, step: 1, unit: "dBm", required: true, description: "min" },
      { key: "scales", label: "المقاييس", section: "signal", type: "float_list", default: [0.5, 1.0], required: false, description: "list" },
    ],
  };

  let latestConfig = structuredClone(pipeline.defaults);
  const container = makeNode("DIV");
  const root = createRoot(container);

  function Wrapper() {
    const [cfg, setCfg] = React.useState(latestConfig);
    return React.createElement(ConfigConfigurator, {
      pipeline,
      config: cfg,
      onChange: (next) => {
        latestConfig = next;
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

    const inputs = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.type !== "file");
    assert.equal(inputs.length, 2);
    const numInput = inputs[0];
    const listInput = inputs[1];

    // Clear numeric input -> must NOT commit 0!
    ReactDOM.flushSync(() => getProps(numInput).onChange({ target: { value: "" } }));
    assert.notEqual(latestConfig.rssi_min, 0, "Clearing numeric input must not force 0");

    // Type "-" -> must stay "-" in input and not become 0
    ReactDOM.flushSync(() => getProps(numInput).onChange({ target: { value: "-" } }));
    const numAfterDash = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.type !== "file")[0];
    assert.equal(getProps(numAfterDash).value, "-", "Partial '-' sign must remain visible while typing");
    assert.notEqual(latestConfig.rssi_min, 0);

    // Finish typing "-105" -> commits -105
    ReactDOM.flushSync(() => getProps(numAfterDash).onChange({ target: { value: "-105" } }));
    assert.equal(latestConfig.rssi_min, -105, "Complete valid number -105 should commit cleanly");

    // Type trailing comma in float_list -> comma must NOT disappear!
    ReactDOM.flushSync(() => getProps(listInput).onChange({ target: { value: "0.5, 1," } }));
    const listAfterComma = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.type !== "file")[1];
    assert.equal(getProps(listAfterComma).value, "0.5, 1,", "Comma separator must not be stripped while typing");

    // Finish typing "0.5, 1, 2.5" -> commits [0.5, 1, 2.5]
    ReactDOM.flushSync(() => getProps(listAfterComma).onChange({ target: { value: "0.5, 1, 2.5" } }));
    assert.deepEqual(latestConfig.scales, [0.5, 1, 2.5]);
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P4-3: ProcessingPage preflight warns on unpositioned devices, status mismatch, missing CSV/columns without mutating config", async () => {
  const { ProcessingPage } = await loadFrontendModule("src/pages/ProcessingPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  let postedRunBody = null;

  const mockExp = {
    experiment_id: "exp-agent-1",
    name: "Agent Run",
    source_type: "session",
    file_count: 1,
    non_empty_file_count: 1,
    total_rows: 100,
    duration_seconds: 60,
    canonical_receivers: ["RX99"],
    transmitters: ["TX1"],
    status_counts: { OK: 100 },
    recommended_status_ok: "OK",
    bssid_tx_map: {},
    warnings: [],
    files: [
      {
        file_path: "/data/rx99.csv",
        filename: "rx99.csv",
        row_count: 100,
        file_size_bytes: 2048,
        schema_type: "receiver_agent",
        columns: ["Timestamp", "Receiver_ID", "BSSID", "RSSI_dBm", "Status"],
        canonical_receivers: ["RX99"],
        canonical_transmitters: ["TX1"],
        status_counts: { OK: 100 },
      },
    ],
  };

  const mockPipeline = {
    pipeline_id: "pipeline_a_v5",
    name: "Pipeline A",
    notebook_source: "v5.ipynb",
    description: "desc",
    stages: [{ stage_id: "v5_load_prepare", stage_order: 1, stage_name: "Load" }],
    defaults: {
      status_ok: "detected",
      auto_adapt_receiver_schema: true,
      devices: { TX1: [0, 4], RX1: [0, 4] },
      room_length: 5,
      room_width: 8,
    },
    schema: [
      { key: "status_ok", label: "Status OK", section: "experiment", type: "string", default: "detected", description: "s" },
      { key: "devices", label: "Devices", section: "geometry", type: "devices", default: { TX1: [0, 4], RX1: [0, 4] }, description: "d" },
    ],
  };

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    if (sUrl === "/api/processing/experiments") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [mockExp] };
    if (sUrl === "/api/processing/pipelines") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [mockPipeline] };
    if (sUrl === "/api/processing/configs") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (sUrl === "/api/processing/runs" && opts.method === "POST") {
      postedRunBody = JSON.parse(opts.body);
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ run_id: "run-new", pipeline_id: "pipeline_b_comprehensive", status: "Running", stages: [{ stage_id: "load_data" }] }),
      };
    }
    if (sUrl === "/api/processing/runs") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => root.render(React.createElement(ProcessingPage, {})));
    await new Promise((r) => setTimeout(r, 60));

    // Preflight checklist should show warnings for unpositioned RX99=[0,0] AND status_ok mismatch (detected vs OK)
    assert.ok(
      container.textContent.includes("RX99") && container.textContent.includes("OK"),
      `Expected preflight checklist mentioning unpositioned RX99 and OK status mismatch, got: ${container.textContent}`
    );

    // Click launch button -> should open confirmation warning instead of immediately firing POST /runs
    const launchBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("تشغيل المعالجة"))[0];
    assert.ok(launchBtn);
    ReactDOM.flushSync(() => getProps(launchBtn).onClick());
    await new Promise((r) => setTimeout(r, 20));
    assert.equal(postedRunBody, null, "Preflight warnings should ask confirmation before starting run");

    // Confirm proceed -> sends untouched config (status_ok still "detected", RX99 still [0, 0])
    const proceedBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("المتابعة"))[0];
    assert.ok(proceedBtn, "Confirmation modal should offer proceed button");
    await getProps(proceedBtn).onClick();
    await new Promise((r) => setTimeout(r, 20));

    assert.ok(postedRunBody, "Run should launch after confirming preflight warnings");
    assert.equal(postedRunBody.config.status_ok, "detected", "Config status_ok must NOT be auto-mutated");
    assert.deepEqual(postedRunBody.config.devices.RX99, [0, 0], "Config devices must NOT be auto-mutated");
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P4-3: evaluateRunPreflight catches missing CSV, missing columns, status mismatch, and unpositioned devices", async () => {
  const { evaluateRunPreflight } = await loadFrontendModule("src/components/processing/preflight.js");

  // Missing CSV case
  const noCsv = evaluateRunPreflight({
    experiment: { experiment_id: "e1", files: [], status_counts: {} },
    selectedFiles: [],
    config: { status_ok: "detected", devices: {} },
    pipeline: { defaults: { devices: {} } },
    detectedDeviceInfo: { all: [], receivers: [], transmitters: [] },
  });
  assert.equal(noCsv.hasErrors, true);
  assert.equal(noCsv.items.find((i) => i.id === "csv_files")?.status, "error");

  // Missing columns case
  const badCols = evaluateRunPreflight({
    experiment: {
      experiment_id: "e2",
      files: [
        {
          file_path: "/d/legacy.csv",
          filename: "legacy.csv",
          row_count: 50,
          schema_type: "unknown",
          columns: ["Timestamp", "Receiver_ID"],
          status_counts: { OK: 50 },
        },
      ],
      status_counts: { OK: 50 },
      recommended_status_ok: "OK",
    },
    selectedFiles: ["/d/legacy.csv"],
    config: { status_ok: "detected", devices: { RX1: [0, 0] } },
    pipeline: { defaults: { devices: { RX1: [0, 4] } } },
    detectedDeviceInfo: { all: ["RX1"], receivers: ["RX1"], transmitters: [] },
  });
  assert.equal(badCols.hasErrors, true);
  assert.equal(badCols.hasWarnings, true);
  assert.equal(badCols.items.find((i) => i.id === "columns")?.status, "error");
  assert.ok(badCols.items.find((i) => i.id === "columns")?.detail.includes("RSSI_dBm"));
  assert.equal(badCols.items.find((i) => i.id === "status_ok")?.status, "warning");
  assert.equal(badCols.items.find((i) => i.id === "devices_positions")?.status, "warning");
});
