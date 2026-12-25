import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const key = Object.keys(node).find((k) => k.startsWith("__reactProps$"));
  return key ? node[key] : {};
}

function jsonResponse(payload) {
  return {
    ok: true,
    status: 200,
    headers: { get: () => "application/json" },
    json: async () => payload,
  };
}

test("Stage 2 D2: 4-step wizard navigation, inline scan preserving dirty drafts, and fast direct edit mode", async () => {
  const { SessionsPage } = await loadFrontendModule("src/pages/SessionsPage.jsx");

  let scanPostCalls = 0;
  let createdPayload = null;
  let rx1Networks = [
    { bssid: "aa:11", ssid: "LabTX1", selected: true, transmitter_id: "TX-1" },
    { bssid: "aa:22", ssid: "NeighborWiFi", selected: false, transmitter_id: null },
  ];

  const sessionsList = [
    {
      session_id: "sess-existing",
      name: "جلسة موجودة",
      description: "وصف",
      status: "Draft",
      schema_id: "s1",
      output_formats: ["CSV"],
      selected_receivers: ["rx-1"],
      network_selections: { "rx-1": [{ bssid: "aa:11", ssid: "LabTX1", transmitter_id: "TX-1" }] },
      recording_config: { scan_interval_seconds: 0.5, scan_wait_seconds: 0.5, auto_stop: true, record_missing_networks: true },
      storage_config: { destination_root: "data", directory_template: "template_b" },
      created_at: "2026-01-01T00:00:00Z",
    },
  ];

  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, options = {}) => {
    if (url === "/api/sessions" && (!options.method || options.method === "GET")) {
      return jsonResponse(sessionsList);
    }
    if (url === "/api/sessions" && options.method === "POST") {
      createdPayload = JSON.parse(options.body);
      const saved = { ...createdPayload, session_id: "sess-new", status: "Draft", created_at: "2026-01-02T00:00:00Z" };
      sessionsList.push(saved);
      return jsonResponse(saved);
    }
    if (url === "/api/sessions/sess-existing/recordings") {
      return jsonResponse([]);
    }
    if (url === "/api/devices/rx-1/networks") {
      return jsonResponse(rx1Networks);
    }
    if (url === "/api/devices/rx-1/scan" && options.method === "POST") {
      scanPostCalls += 1;
      return jsonResponse({ command_id: "cmd-scan-1", status: "sent" });
    }
    return jsonResponse([]);
  };

  const devices = [{ device_id: "rx-1", hostname: "pi-1", enabled: true, online: true }];
  const schemas = [{ schema_id: "s1", name: "Dual", version: 1, output_formats: ["CSV", "JSON"] }];
  const storageConfig = {
    default_root: "data",
    allowed_roots: ["data"],
    available_templates: [{ id: "template_b", label: "B" }],
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(SessionsPage, { devices, schemas, storageConfig, onRefreshAll: () => {} }));
    });
    await new Promise((r) => setTimeout(r, 40));

    // Fast direct edit mode keeps single-view form without wizard stepper
    const editBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("تعديل"))[0];
    assert.ok(editBtn);
    await getProps(editBtn).onClick();
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(
      findAllNodes(container, (n) => String(n.className).includes("wizard-stepper")).length,
      0,
      "Edit mode must NOT use multi-step wizard stepper"
    );
    assert.ok(container.textContent.includes("حفظ الجلسة"), "Edit mode must show direct save button");

    const cancelEditBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.trim() === "إلغاء")[0];
    ReactDOM.flushSync(() => getProps(cancelEditBtn).onClick());

    // Open 4-step wizard for new session creation
    const newBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("جلسة جديدة"))[0];
    await getProps(newBtn).onClick();
    await new Promise((r) => setTimeout(r, 30));

    assert.equal(
      findAllNodes(container, (n) => String(n.className).includes("wizard-stepper")).length,
      1,
      "Create mode must render 4-step wizard stepper"
    );
    assert.ok(container.textContent.includes("LabTX1"), "Step 1 must show selected receiver auto-selected networks preview");

    // Step 1 validation rejects blank session name
    const nameInput = findAllNodes(container, (n) => n.tagName === "INPUT" && n.getAttribute("id") === "sess-name")[0];
    assert.ok(nameInput, "Step 1 must render session name input");
    ReactDOM.flushSync(() => getProps(nameInput).onChange({ target: { value: "   " } }));
    const nextBtn1 = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("التالي"))[0];
    ReactDOM.flushSync(() => getProps(nextBtn1).onClick());
    assert.ok(container.textContent.includes("يرجى إدخال اسم الجلسة"), "Empty name must block advancing from Step 1");

    ReactDOM.flushSync(() => getProps(nameInput).onChange({ target: { value: "جلسة اختبار المعالج" } }));
    const nextBtnValid = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("التالي"))[0];
    ReactDOM.flushSync(() => getProps(nextBtnValid).onClick());

    // Step 2: verify inline scan button + dirty checkbox draft preserved when scan_results arrives
    const scanBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.trim() === "مسح الشبكات")[0];
    assert.ok(scanBtn, "Step 2 must expose inline مسح الشبكات button");

    // User toggles NeighborWiFi ON before/during scan
    const netCheckboxes = findAllNodes(
      container,
      (n) =>
        n.tagName === "INPUT" &&
        (n.getAttribute("type") === "checkbox" || getProps(n).type === "checkbox") &&
        n.parentNode?.textContent?.includes("NeighborWiFi")
    );
    assert.equal(netCheckboxes.length, 1);
    ReactDOM.flushSync(() => getProps(netCheckboxes[0]).onChange());

    await getProps(scanBtn).onClick();
    assert.equal(scanPostCalls, 1, "Inline scan must POST /api/devices/rx-1/scan");

    // Incoming WS scan_results brings updated backend networks without selected flags for NeighborWiFi
    rx1Networks = [
      { bssid: "aa:11", ssid: "LabTX1", selected: true, transmitter_id: "TX-1" },
      { bssid: "aa:22", ssid: "NeighborWiFi", selected: false, transmitter_id: null },
      { bssid: "aa:33", ssid: "NewMeshAP", selected: false, transmitter_id: null },
    ];
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(SessionsPage, {
          devices,
          schemas,
          storageConfig,
          onRefreshAll: () => {},
          lastScanEvent: { device_id: "rx-1", networks: rx1Networks, _ts: 10 },
        })
      );
    });
    await new Promise((r) => setTimeout(r, 30));

    assert.ok(container.textContent.includes("NewMeshAP"), "Scan completion must reload newly discovered networks");
    const neighborCbAfterScan = findAllNodes(
      container,
      (n) =>
        n.tagName === "INPUT" &&
        (n.getAttribute("type") === "checkbox" || getProps(n).type === "checkbox") &&
        n.parentNode?.textContent?.includes("NeighborWiFi")
    )[0];
    assert.equal(getProps(neighborCbAfterScan).checked, true, "Dirty draft selection must survive live scan refresh");

    // Advance Step 2 -> Step 3 -> Step 4 and submit
    const nextBtn2 = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("التالي"))[0];
    ReactDOM.flushSync(() => getProps(nextBtn2).onClick());
    assert.ok(container.textContent.includes("توقيت القياس والمسح"), "Step 3 must render timing section");

    const nextBtn3 = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("التالي"))[0];
    ReactDOM.flushSync(() => getProps(nextBtn3).onClick());
    assert.ok(container.textContent.includes("ملخص الإعدادات قبل الإنشاء"), "Step 4 must render review summary");
    assert.ok(container.textContent.includes("جلسة اختبار المعالج"));

    const formEl = findAllNodes(container, (n) => n.tagName === "FORM")[0];
    await getProps(formEl).onSubmit({ preventDefault: () => {} });
    await new Promise((r) => setTimeout(r, 30));

    assert.ok(createdPayload, "Submitting Step 4 must POST /api/sessions");
    assert.equal(createdPayload.name, "جلسة اختبار المعالج");
    assert.deepEqual(
      createdPayload.network_selections["rx-1"].map((n) => n.bssid),
      ["aa:11", "aa:22"]
    );
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 2 D2: out-of-order network response guard and command failure notice", async () => {
  const { SessionsPage } = await loadFrontendModule("src/pages/SessionsPage.jsx");

  let callIndex = 0;
  let resolveFirstFetch;
  const origFetch = globalThis.fetch;
  globalThis.fetch = async (url, options = {}) => {
    if (url === "/api/sessions") return jsonResponse([]);
    if (url === "/api/devices/rx-1/networks") {
      callIndex += 1;
      if (callIndex === 1) {
        return new Promise((resolve) => {
          resolveFirstFetch = () =>
            resolve(jsonResponse([{ bssid: "11:11", ssid: "StaleSlowNet", selected: true, transmitter_id: "TX-0" }]));
        });
      }
      return jsonResponse([{ bssid: "22:22", ssid: "FreshFastNet", selected: true, transmitter_id: "TX-2" }]);
    }
    if (url === "/api/devices/rx-1/scan" && options.method === "POST") {
      return jsonResponse({ command_id: "cmd-fail-1", status: "sent" });
    }
    return jsonResponse([]);
  };

  const devices = [{ device_id: "rx-1", hostname: "pi-1", enabled: true, online: true }];
  const schemas = [{ schema_id: "s1", name: "Default", version: 1, output_formats: ["CSV"] }];
  const storageConfig = { default_root: "data", allowed_roots: ["data"], available_templates: [] };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(SessionsPage, { devices, schemas, storageConfig, onRefreshAll: () => {} }));
    });
    await new Promise((r) => setTimeout(r, 20));

    const newBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("جلسة جديدة"))[0];
    // Fire first open (slow network request), then immediately fire second open (fast newer request)
    const p1 = getProps(newBtn).onClick();
    await new Promise((r) => setTimeout(r, 10));
    const p2 = getProps(newBtn).onClick();
    await p2;

    // Now resolve the stale slow first response out-of-order
    resolveFirstFetch?.();
    await p1;
    await new Promise((r) => setTimeout(r, 20));

    assert.ok(container.textContent.includes("FreshFastNet"), "Newer network response must be shown");
    assert.ok(!container.textContent.includes("StaleSlowNet"), "Out-of-order older response must NOT overwrite fresh networks");

    // Advance to Step 2, launch scan, and deliver command failure event
    const nextBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("التالي"))[0];
    ReactDOM.flushSync(() => getProps(nextBtn).onClick());
    const scanBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.trim() === "مسح الشبكات")[0];
    await getProps(scanBtn).onClick();

    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(SessionsPage, {
          devices,
          schemas,
          storageConfig,
          onRefreshAll: () => {},
          lastCommandEvent: {
            command_id: "cmd-fail-1",
            status: "timed_out",
            error_message: "Device scan timed out",
            _ts: 20,
          },
        })
      );
    });
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(container.textContent.includes("انتهت مهلة") || container.textContent.includes("Device scan timed out"));
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});
