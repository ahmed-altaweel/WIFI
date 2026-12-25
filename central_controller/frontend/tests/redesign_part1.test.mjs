import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, doc, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("Redesign-P1: formatters produce deterministic LTR timestamps, isolated relative times, and clean GB disk sizes", async () => {
  const { formatDateTime, formatTime, formatRelativeTime, formatDiskMb } = await loadFrontendModule(
    "src/utils/formatters.js"
  );
  const { extractDeviceHealth } = await loadFrontendModule("src/utils/deviceHealth.js");

  const sampleIso = "2026-12-25T19:06:04Z";
  const dt = formatDateTime(sampleIso);
  const tm = formatTime(sampleIso);
  assert.match(dt, /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/, `Expected pure ASCII YYYY-MM-DD HH:MM:SS, got: ${dt}`);
  assert.match(tm, /^\d{2}:\d{2}:\d{2}$/, `Expected pure ASCII HH:MM:SS, got: ${tm}`);
  assert.ok(!/[،مص\u200F]/.test(dt), `formatDateTime must not contain RTL/Arabic punctuation: ${dt}`);

  const rel = formatRelativeTime(new Date(Date.now() - 125_000).toISOString());
  assert.ok(rel.includes("منذ") && rel.includes("\u20662\u2069"), `Expected isolated relative time, got: ${rel}`);

  assert.equal(formatDiskMb(71868.6), "70.2 GB");
  assert.equal(formatDiskMb(2048.5), "2.0 GB");
  assert.equal(formatDiskMb(512), "512 MB");
  assert.equal(formatDiskMb(null), "—");

  const health = extractDeviceHealth({
    device_id: "rx-01",
    metrics: {
      disk_free_mb: 71868.6,
      upload_queue: { total: 3, pending: 1, retry_wait: 0, failed: 1, completed: 1, active: false },
    },
  });
  assert.equal(health.diskLabel, "70.2 GB");
  assert.ok(!health.queueLabel.includes("•"), `queueLabel must avoid trailing/stray bullets: ${health.queueLabel}`);
});

test("Redesign-P1: InfoTooltip portals into document.body on hover/focus and closes on Escape", async () => {
  const { InfoTooltip } = await loadFrontendModule("src/components/InfoTooltip.jsx");

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(InfoTooltip, { text: "وصف توضيحي للاختبار", label: "تفاصيل الاختبار" }));
    });

    const btn = findAllNodes(container, (n) => n.tagName === "BUTTON")[0];
    assert.ok(btn, "Trigger button should render");
    assert.equal(findAllNodes(doc.body, (n) => getProps(n)?.role === "tooltip").length, 0);

    // Hover opens, click pins open, second click closes
    ReactDOM.flushSync(() => getProps(btn).onMouseEnter());
    assert.equal(findAllNodes(doc.body, (n) => getProps(n)?.role === "tooltip").length, 1);
    ReactDOM.flushSync(() => getProps(btn).onClick({ stopPropagation() {} }));
    assert.equal(findAllNodes(doc.body, (n) => getProps(n)?.role === "tooltip").length, 1, "Clicking hovered tooltip must pin it open rather than collapsing immediately");
    ReactDOM.flushSync(() => getProps(btn).onClick({ stopPropagation() {} }));
    assert.equal(findAllNodes(doc.body, (n) => getProps(n)?.role === "tooltip").length, 0, "Second click on pinned tooltip must close it");

    // Open via keyboard focus
    ReactDOM.flushSync(() => getProps(btn).onFocus());
    const tooltips = findAllNodes(doc.body, (n) => getProps(n)?.role === "tooltip");
    assert.equal(tooltips.length, 1, "Open tooltip must portal into document.body");
    assert.ok(tooltips[0].textContent.includes("وصف توضيحي للاختبار"));
    assert.ok(Number.isFinite(getProps(tooltips[0]).style?.top), "Portal tooltip must compute numeric fixed top");
    assert.ok(Number.isFinite(getProps(tooltips[0]).style?.left), "Portal tooltip must compute numeric fixed left");

    // Close via Escape
    ReactDOM.flushSync(() => {
      globalThis.dispatchEvent({ type: "keydown", key: "Escape" });
    });
    assert.equal(findAllNodes(doc.body, (n) => getProps(n)?.role === "tooltip").length, 0);

    // Empty text renders nothing
    ReactDOM.flushSync(() => {
      root.render(React.createElement(InfoTooltip, { text: "" }));
    });
    assert.equal(findAllNodes(container, (n) => n.tagName === "BUTTON").length, 0);
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Redesign-P1: DashboardPage renders 6-cell KPI strip, English headers, and Connected status even when d.status is Upload Complete", async () => {
  const { DashboardPage } = await loadFrontendModule("src/pages/DashboardPage.jsx");

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(DashboardPage, {
          summary: {
            online_devices: 1,
            total_devices: 2,
            offline_devices: 1,
            recording_devices: 0,
            active_sessions: 1,
            total_discovered_networks: 6,
            completed_uploads: 4,
            pending_uploads: 0,
            failed_operations: 0,
            mqtt_connected: true,
          },
          devices: [
            {
              device_id: "rx-01",
              hostname: "lab-rx1",
              ip_address: "192.168.1.20",
              enabled: true,
              online: true,
              status: "Upload Complete",
              recording_status: "Idle",
              last_heartbeat: "2026-12-25T19:00:00Z",
              metrics: { measurement_count: 150, last_rssi_dbm: -52 },
            },
            {
              device_id: "rx-02",
              enabled: true,
              online: false,
              status: "Disconnected",
              recording_status: "Idle",
            },
          ],
          activityLog: [
            {
              id: "evt-1",
              event_type: "file_uploaded",
              device_id: "rx-01",
              timestamp: "2026-12-25T19:05:00Z",
              message: "Uploaded 'RSSI.csv' from 'rx-01' (120 bytes, SHA-256 verified).",
            },
          ],
          loading: false,
          onNavigate: () => {},
          onOpenNetworks: () => {},
        })
      );
    });

    const kpiCells = findAllNodes(container, (n) => String(getProps(n)?.className || "").includes("kpi-cell") && !String(getProps(n)?.className || "").includes("kpi-cell-"));
    assert.equal(kpiCells.length, 6, "Dashboard must render all 6 KPIs in unified strip");

    const ths = findAllNodes(container, (n) => n.tagName === "TH");
    assert.deepEqual(
      ths.map((t) => t.textContent),
      ["Device", "Connection", "Recording", "Samples", "RSSI", "Last Seen"]
    );

    const rows = findAllNodes(container, (n) => n.tagName === "TR");
    // Row 1 is rx-01 (online=true, status="Upload Complete") -> Connection cell must say متصل, NOT اكتمل الرفع
    const rx1Cells = findAllNodes(rows[1], (n) => n.tagName === "TD");
    assert.equal(rx1Cells[1].textContent.trim(), "متصل");
    assert.ok(!rx1Cells[1].textContent.includes("اكتمل الرفع"), "Connection column must never show Upload Complete");

    // Row 2 is rx-02 (online=false) -> Connection cell must say غير متصل
    const rx2Cells = findAllNodes(rows[2], (n) => n.tagName === "TD");
    assert.equal(rx2Cells[1].textContent.trim(), "غير متصل");
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Redesign-P1: DevicesPage uses English headers, fixes Connection & GB disk formatting, drops duplicate refresh, and portals contextual menu on 1-row table", async () => {
  const { DevicesPage } = await loadFrontendModule("src/pages/DevicesPage.jsx");

  const container = makeNode("DIV");
  const root = createRoot(container);
  let openedNetworksFor = "";
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(DevicesPage, {
          devices: [
            {
              device_id: "rx-single",
              hostname: "win-node-01",
              ip_address: "192.168.1.44",
              os_info: "Windows 11",
              adapter_info: "Intel Wi-Fi 6E AX211",
              mac_address: "AA:BB:CC:DD:EE:FF",
              agent_version: "1.0.0",
              enabled: true,
              online: true,
              status: "Upload Complete",
              recording_status: "Idle",
              last_heartbeat: "2026-12-25T19:00:00Z",
              last_scan_at: "2026-12-25T18:55:00Z",
              metrics: {
                disk_free_mb: 71868.6,
                clock_source: "controller_http",
                upload_queue: { total: 2, pending: 0, retry_wait: 0, failed: 0, completed: 2, active: false },
              },
            },
          ],
          onRefresh: () => {},
          onOpenNetworks: (id) => {
            openedNetworksFor = id;
          },
        })
      );
    });

    // No duplicate standalone تحديث button in DevicesPage header
    const refreshHeaderBtns = findAllNodes(
      container,
      (n) => n.tagName === "BUTTON" && n.textContent.trim() === "تحديث"
    );
    assert.equal(refreshHeaderBtns.length, 0, "DevicesPage header must not duplicate the topbar تحديث button");

    const ths = findAllNodes(container, (n) => n.tagName === "TH");
    assert.deepEqual(
      ths.map((t) => t.textContent),
      ["Device", "Host / IP", "OS & Adapter", "Version", "Connection", "Recording", "Health & Upload", "Last Seen", "Last Scan", "Actions"]
    );

    const rows = findAllNodes(container, (n) => n.tagName === "TR");
    const cells = findAllNodes(rows[1], (n) => n.tagName === "TD");
    assert.equal(cells[4].textContent.trim(), "متصل", "Connection column must show متصل when online=true even if status='Upload Complete'");
    assert.ok(cells[6].textContent.includes("70.2 GB"), `Expected 70.2 GB disk format, got: ${cells[6].textContent}`);
    assert.ok(!cells[6].textContent.includes("•"), "Health & Upload cell must not contain stray bullets");

    // 1-row table contextual action menu must portal into document.body (never clipped by .table-wrap)
    const menuTrigger = findAllNodes(
      container,
      (n) => n.tagName === "BUTTON" && getProps(n)?.["aria-haspopup"] === "menu"
    )[0];
    assert.ok(menuTrigger, "Contextual action menu trigger should exist");
    ReactDOM.flushSync(() => getProps(menuTrigger).onClick({ stopPropagation() {}, currentTarget: menuTrigger }));

    const menus = findAllNodes(doc.body, (n) => getProps(n)?.role === "menu");
    assert.equal(menus.length, 1, "Contextual action menu must portal into document.body");
    const menuItems = findAllNodes(menus[0], (n) => getProps(n)?.role === "menuitem");
    assert.equal(menuItems.length, 5, "Menu should expose all 5 secondary device actions");

    // Clicking "عرض الشبكات المرئية" navigates & closes menu
    const networksItem = menuItems.find((b) => b.textContent.includes("عرض الشبكات المرئية"));
    assert.ok(networksItem);
    ReactDOM.flushSync(() => getProps(networksItem).onClick());
    assert.equal(openedNetworksFor, "rx-single");
    assert.equal(findAllNodes(doc.body, (n) => getProps(n)?.role === "menu").length, 0);
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Redesign-P1: theme.css defines slim theme-aware scrollbars, high-contrast sidebar tokens, no glassmorphism, and preserves @media print", () => {
  const cssPath = path.resolve(process.cwd(), "central_controller/frontend/src/styles/theme.css");
  const css = fs.readFileSync(cssPath, "utf8");

  assert.ok(css.includes("scrollbar-width: thin"), "theme.css must set scrollbar-width: thin");
  assert.ok(css.includes("::-webkit-scrollbar"), "theme.css must style ::-webkit-scrollbar");
  assert.ok(css.includes("--scrollbar-thumb"), "theme.css must define theme-aware --scrollbar-thumb");
  assert.ok(css.includes("--sidebar-status-success-text"), "theme.css must define high-contrast sidebar status tokens");
  assert.ok(css.includes(".kpi-strip"), "theme.css must define .kpi-strip");
  assert.ok(css.includes(".info-tooltip-popover"), "theme.css must define .info-tooltip-popover");
  assert.ok(css.includes(".action-menu-popover"), "theme.css must define .action-menu-popover");
  assert.ok(!/backdrop-filter\s*:\s*blur/i.test(css), "theme.css must not use glassmorphism backdrop-filter blur");
  assert.ok(css.includes("@media print"), "theme.css must preserve @media print rules");
  assert.ok(css.includes(".vtw-print-sheet"), "theme.css must preserve print sheet styles");
});

test("Redesign-P1: GuidedJourneyBar uses compact single-row structure with InfoTooltip for missing summary", async () => {
  const { GuidedJourneyBar } = await loadFrontendModule("src/components/GuidedJourneyBar.jsx");

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(GuidedJourneyBar, {
          currentPage: "dashboard",
          devices: [{ device_id: "rx-1", online: true }],
          summary: { total_devices: 1, online_devices: 1, total_discovered_networks: 0 },
          onNavigateTarget: () => {},
        })
      );
    });

    assert.ok(container.textContent.includes("1/6 مكتمل"));
    assert.ok(!container.textContent.includes("ينقص:"), "Verbose missing-steps prose should live in InfoTooltip, not inline");

    const tipBtn = findAllNodes(
      container,
      (n) => n.tagName === "BUTTON" && String(getProps(n)?.className || "").includes("info-tooltip-trigger")
    )[0];
    assert.ok(tipBtn, "GuidedJourneyBar should expose InfoTooltip trigger");

    ReactDOM.flushSync(() => getProps(tipBtn).onMouseEnter());
    const tooltips = findAllNodes(doc.body, (n) => getProps(n)?.role === "tooltip");
    assert.equal(tooltips.length, 1);
    assert.ok(tooltips[0].textContent.includes("الشبكات"));
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});
