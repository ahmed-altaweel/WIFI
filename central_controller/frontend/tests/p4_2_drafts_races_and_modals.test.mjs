import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("P4-2: NetworksPage preserves dirty drafts on scan refresh, ignores stale device responses, and reports scan timeout", async () => {
  const { NetworksPage } = await loadFrontendModule("src/pages/NetworksPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  const origSetTimeout = globalThis.setTimeout;
  const origClearTimeout = globalThis.clearTimeout;

  let scanTimeoutFn = null;
  let rx1Calls = 0;
  let resolveSlowRx1 = null;

  globalThis.setTimeout = (fn, ms) => {
    if (ms === 15000) {
      scanTimeoutFn = fn;
      return 99915;
    }
    return origSetTimeout(fn, ms);
  };
  globalThis.clearTimeout = (id) => {
    if (id === 99915) {
      scanTimeoutFn = null;
      return;
    }
    return origClearTimeout(id);
  };

  globalThis.fetch = async (url, opts = {}) => {
    const sUrl = String(url);
    if (sUrl === "/api/devices/rx-1/scan" && opts.method === "POST") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ command_id: "cmd-scan-1" }),
      };
    }
    if (sUrl === "/api/devices/rx-1/networks") {
      rx1Calls += 1;
      if (rx1Calls === 1) {
        return {
          ok: true,
          status: 200,
          headers: { get: () => "application/json" },
          json: async () => [
            { bssid: "aa:bb:cc:dd:ee:01", ssid: "LabWiFi", rssi_dbm: -50, selected: false, transmitter_id: "" },
          ],
        };
      }
      if (rx1Calls === 2) {
        // Refresh triggered by scan_results event
        return {
          ok: true,
          status: 200,
          headers: { get: () => "application/json" },
          json: async () => [
            { bssid: "aa:bb:cc:dd:ee:01", ssid: "LabWiFi", rssi_dbm: -48, selected: false, transmitter_id: "" },
            { bssid: "aa:bb:cc:dd:ee:02", ssid: "GuestWiFi", rssi_dbm: -70, selected: false, transmitter_id: "" },
          ],
        };
      }
      // Slow out-of-order rx-1 response for rapid switch test
      return new Promise((resolve) => {
        resolveSlowRx1 = () =>
          resolve({
            ok: true,
            status: 200,
            headers: { get: () => "application/json" },
            json: async () => [
              { bssid: "stale:01", ssid: "STALE_RX1_NET", rssi_dbm: -60, selected: false, transmitter_id: "" },
            ],
          });
      });
    }
    if (sUrl === "/api/devices/rx-2/networks") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          { bssid: "22:22:22:22:22:02", ssid: "FRESH_RX2_NET", rssi_dbm: -45, selected: true, transmitter_id: "TX2" },
        ],
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
  };

  const devices = [
    { device_id: "rx-1", online: true, status: "Connected" },
    { device_id: "rx-2", online: true, status: "Connected" },
  ];

  const container = makeNode("DIV");
  const root = createRoot(container);

  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(NetworksPage, { devices, initialDeviceId: "rx-1" }));
    });
    await new Promise((r) => origSetTimeout(r, 40));

    // Edit transmitter_id input for rx-1
    const txInputs = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.placeholder === "TX1");
    assert.equal(txInputs.length, 1);
    ReactDOM.flushSync(() => {
      getProps(txInputs[0]).onChange({ target: { value: "TX_DIRTY" } });
    });

    // Arrive scan_results event -> triggers loadNetworks(rx-1)
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(NetworksPage, {
          devices,
          initialDeviceId: "rx-1",
          lastScanEvent: { device_id: "rx-1", networks: [{ bssid: "aa:bb:cc:dd:ee:01" }, { bssid: "aa:bb:cc:dd:ee:02" }], _ts: 1 },
        })
      );
    });
    await new Promise((r) => origSetTimeout(r, 50));

    const txInputsAfter = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.placeholder === "TX1");
    assert.equal(txInputsAfter.length, 2);
    assert.equal(getProps(txInputsAfter[0]).value, "TX_DIRTY", "Scan refresh must preserve dirty transmitter_id draft");

    // Trigger scan and verify timeout reports an error instead of failing silently
    const scanBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("تحديث المسح"))[0];
    await getProps(scanBtn).onClick();
    await new Promise((r) => origSetTimeout(r, 20));
    assert.ok(typeof scanTimeoutFn === "function", "15s scan timer should be scheduled");
    ReactDOM.flushSync(() => scanTimeoutFn());
    const alerts = findAllNodes(container, (n) => getProps(n)?.role === "alert");
    assert.ok(
      alerts.some((a) => a.textContent.includes("مهلة") || a.textContent.includes("timeout")),
      `Expected scan timeout alert, got: ${container.textContent}`
    );

    // Rapid device switch: rx-1 (slow) -> rx-2 (fast) -> rx-1 resolves later
    ReactDOM.flushSync(() => {
      root.render(React.createElement(NetworksPage, { devices, initialDeviceId: "rx-2" }));
    });
    // Wait until rx-2 loads
    await new Promise((r) => origSetTimeout(r, 40));
    assert.ok(container.textContent.includes("FRESH_RX2_NET"));

    // Simulate slow response from rx-1 if initiated earlier: switch rx-1 then immediately rx-2
    const pillRx1 = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("rx-1"))[0];
    const pillRx2 = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("rx-2"))[0];
    // Clear dirty state first or confirm: actually test clean switch rx-1 (slow) -> rx-2 (fast)
    // Re-render fresh clean page for rapid switch check
    ReactDOM.flushSync(() => {
      root.render(React.createElement(NetworksPage, { key: "fresh", devices, initialDeviceId: "rx-2" }));
    });
    await new Promise((r) => origSetTimeout(r, 30));
    const rx1Btn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("rx-1"))[0];
    const rx2Btn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("rx-2"))[0];
    ReactDOM.flushSync(() => getProps(rx1Btn).onClick());
    ReactDOM.flushSync(() => getProps(rx2Btn).onClick());
    await new Promise((r) => origSetTimeout(r, 30));
    if (resolveSlowRx1) resolveSlowRx1();
    await new Promise((r) => origSetTimeout(r, 30));

    assert.ok(container.textContent.includes("FRESH_RX2_NET"), "Rapid switch should display rx-2 networks");
    assert.ok(!container.textContent.includes("STALE_RX1_NET"), "Stale rx-1 response must not overwrite rx-2");
  } finally {
    globalThis.fetch = origFetch;
    globalThis.setTimeout = origSetTimeout;
    globalThis.clearTimeout = origClearTimeout;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P4-2: SchemaDesignerPage preserves dirty edits when parent refreshes schemas", async () => {
  const { SchemaDesignerPage } = await loadFrontendModule("src/pages/SchemaDesignerPage.jsx");

  const makeSchema = (version = 1) => [
    {
      schema_id: "s1",
      name: "Default Schema",
      description: "desc",
      version,
      output_formats: ["CSV"],
      is_system_default: true,
      fields: [
        { name: "Timestamp", label: "Time", data_type: "DateTime", required: true, source_type: "system", source_key: "timestamp", is_mandatory: true },
      ],
    },
  ];

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(SchemaDesignerPage, { schemas: makeSchema(1), onRefresh: () => {} }));
    });
    await new Promise((r) => setTimeout(r, 20));

    const nameInput = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.id === "schema-name")[0];
    assert.ok(nameInput);
    ReactDOM.flushSync(() => {
      getProps(nameInput).onChange({ target: { value: "My Edited Schema Name" } });
    });

    // Parent passes a refreshed schemas array (new object ref)
    ReactDOM.flushSync(() => {
      root.render(React.createElement(SchemaDesignerPage, { schemas: makeSchema(1), onRefresh: () => {} }));
    });
    await new Promise((r) => setTimeout(r, 20));

    const nameInputAfter = findAllNodes(container, (n) => n.tagName === "INPUT" && getProps(n)?.id === "schema-name")[0];
    assert.equal(getProps(nameInputAfter).value, "My Edited Schema Name", "Parent refresh must not discard unsaved schema edits");
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P4-2: SessionsPage protects terminal status from late progress and refreshes device networks cache", async () => {
  const { SessionsPage } = await loadFrontendModule("src/pages/SessionsPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  let networkFetchCount = 0;

  globalThis.fetch = async (url) => {
    const sUrl = String(url);
    if (sUrl === "/api/sessions") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          {
            session_id: "sess-1",
            name: "Session 1",
            status: "Stopped",
            selected_receivers: ["rx-1"],
            network_selections: {},
            schema_id: "s1",
            schema_version: 1,
            output_formats: ["CSV"],
            recording_config: {},
            storage_config: {},
            created_at: "2026-01-01T00:00:00Z",
          },
        ],
      };
    }
    if (sUrl === "/api/sessions/sess-1/recordings") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          { recording_id: "rec-1", device_id: "rx-1", status: "Stopped", measurement_count: 10 },
        ],
      };
    }
    if (sUrl === "/api/devices/rx-1/networks") {
      networkFetchCount += 1;
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () =>
          networkFetchCount === 1
            ? [{ bssid: "11:11", ssid: "OldNet", selected: true, transmitter_id: "TX1" }]
            : [{ bssid: "22:22", ssid: "FreshNet", selected: true, transmitter_id: "TX2" }],
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
  };

  const devices = [{ device_id: "rx-1", enabled: true, online: true }];
  const schemas = [{ schema_id: "s1", name: "Default", version: 1, output_formats: ["CSV"] }];
  const storageConfig = { default_root: "data", allowed_roots: ["data"], available_templates: [] };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(SessionsPage, { devices, schemas, storageConfig, onRefreshAll: () => {} }));
    });
    await new Promise((r) => setTimeout(r, 40));

    // Late recording_progress event arrives for already-Stopped recording
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(SessionsPage, {
          devices,
          schemas,
          storageConfig,
          onRefreshAll: () => {},
          liveProgress: { _event: "recording_progress", session_id: "sess-1", recording_id: "rec-1", measurement_count: 11, _ts: 1 },
        })
      );
    });
    await new Promise((r) => setTimeout(r, 20));

    // Verify status did NOT revert to "Recording" / "جاري التسجيل"
    assert.ok(!container.textContent.includes("جاري التسجيل"), "Late progress must not overwrite terminal Stopped status");

    // Open create modal twice; second open must fetch fresh networks
    const newBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("جلسة جديدة"))[0];
    await getProps(newBtn).onClick();
    await new Promise((r) => setTimeout(r, 30));
    assert.ok(container.textContent.includes("OldNet"));

    const cancelBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.trim() === "إلغاء")[0];
    ReactDOM.flushSync(() => getProps(cancelBtn).onClick());

    await getProps(newBtn).onClick();
    await new Promise((r) => setTimeout(r, 30));
    assert.equal(networkFetchCount, 2, "Opening session modal again must refetch device networks instead of using stale cache");
    assert.ok(container.textContent.includes("FreshNet"));
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P4-2: Modal prevents accidental backdrop close when disabled and confirms discard when dirty", async () => {
  const { Modal } = await loadFrontendModule("src/components/Modal.jsx");

  let closedCount = 0;
  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(
          Modal,
          {
            title: "نموذج",
            closeOnBackdrop: false,
            dirty: true,
            onClose: () => { closedCount += 1; },
          },
          React.createElement("div", null, "محتوى")
        )
      );
    });

    const backdrop = findAllNodes(container, (n) => String(n.className).includes("modal-backdrop"))[0];
    assert.ok(backdrop);
    ReactDOM.flushSync(() => {
      getProps(backdrop).onMouseDown?.({ target: backdrop, currentTarget: backdrop });
      getProps(backdrop).onClick?.({ target: backdrop, currentTarget: backdrop });
    });
    assert.equal(closedCount, 0, "closeOnBackdrop=false must not close on backdrop click");

    // Clicking X while dirty=true must ask confirmation instead of closing immediately
    const closeBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && getProps(n)?.["aria-label"] === "إغلاق")[0];
    ReactDOM.flushSync(() => getProps(closeBtn).onClick());
    assert.equal(closedCount, 0, "dirty=true must confirm before closing");

    const discardBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("تجاهل"))[0];
    assert.ok(discardBtn, "Discard confirmation button should appear when dirty=true");
    ReactDOM.flushSync(() => getProps(discardBtn).onClick());
    assert.equal(closedCount, 1, "Confirming discard should invoke onClose");
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});
