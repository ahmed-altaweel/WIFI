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

test("Stage 3: arTranslator translates backend errors, preserves/isolates technical tokens, and falls back for unknown messages", async () => {
  const {
    LTR_ISOLATE_START,
    LTR_ISOLATE_END,
    isolateLtr,
    isolateTechnicalTokens,
    translateBackendMessage,
    translateStatus,
    translateStageName,
    translatePipelineName,
    translateMethodName,
    translateColumnHeader,
    translateFactKey,
  } = await loadFrontendModule("src/utils/arTranslator.js");

  // 1. Unknown-message fallback must preserve original text cleanly
  assert.equal(translateBackendMessage("Custom unknown error XYZ"), "Custom unknown error XYZ");
  assert.equal(translateBackendMessage("Export zip failed"), "Export zip failed");
  assert.equal(translateBackendMessage(""), "");
  assert.equal(translateBackendMessage(null), "");

  // 2. Exact & parameterized backend errors with BiDi LTR isolate marks (\u2066...\u2069)
  assert.equal(
    translateBackendMessage("Invalid username or password"),
    "اسم المستخدم أو كلمة المرور غير صحيحة."
  );

  const busyMsg = translateBackendMessage("Receiver 'rx-01' is already active in session 'sess-42'.");
  assert.ok(busyMsg.includes("نشط بالفعل"));
  assert.ok(busyMsg.includes(`${LTR_ISOLATE_START}rx-01${LTR_ISOLATE_END}`));
  assert.ok(busyMsg.includes(`${LTR_ISOLATE_START}sess-42${LTR_ISOLATE_END}`));

  const txMapMsg = translateBackendMessage(
    "Transmitter ID 'TX1' on receiver 'rx-01' is already mapped to BSSID 'aa:bb:cc:dd:ee:01'. Refusing to silently reassign to '11:22:33:44:55:66'."
  );
  assert.ok(txMapMsg.includes(`${LTR_ISOLATE_START}TX1${LTR_ISOLATE_END}`));
  assert.ok(txMapMsg.includes(`${LTR_ISOLATE_START}aa:bb:cc:dd:ee:01${LTR_ISOLATE_END}`));
  assert.ok(txMapMsg.includes(`${LTR_ISOLATE_START}11:22:33:44:55:66${LTR_ISOLATE_END}`));

  // 3. Multi-clause & Pydantic field prefix translation
  const pydanticMsg = translateBackendMessage("room.length: Input should be greater than 0؛ threshold: Field required");
  assert.ok(pydanticMsg.includes(`${LTR_ISOLATE_START}room.length${LTR_ISOLATE_END}`));
  assert.ok(pydanticMsg.includes(`${LTR_ISOLATE_START}0${LTR_ISOLATE_END}`));
  assert.ok(pydanticMsg.includes("حقل مطلوب"));

  // 4. Activity log translation + BiDi isolation for paths, IPs, negative RSSI, timestamps
  const actMsg = translateBackendMessage("Wi-Fi scan completed on 'rx-03': 12 networks discovered.");
  assert.ok(actMsg.includes(`${LTR_ISOLATE_START}rx-03${LTR_ISOLATE_END}`));
  assert.ok(actMsg.includes(`${LTR_ISOLATE_START}12${LTR_ISOLATE_END}`));

  const arabicWithTokens = isolateTechnicalTokens(
    "فشل الجهاز rx-01 عند IP 192.168.1.50 بإشارة -72 dBm في المسار /data/rx-01/RSSI.csv بتاريخ 2026-12-25 12:34:00"
  );
  for (const token of ["rx-01", "192.168.1.50", "-72 dBm", "/data/rx-01/RSSI.csv", "2026-12-25 12:34:00"]) {
    assert.ok(
      arabicWithTokens.includes(`${LTR_ISOLATE_START}${token}${LTR_ISOLATE_END}`),
      `Expected LTR isolation around '${token}' in: ${arabicWithTokens}`
    );
  }
  // Avoid double wrapping
  assert.equal(isolateLtr(isolateLtr("rx-01")), `${LTR_ISOLATE_START}rx-01${LTR_ISOLATE_END}`);

  // 5. Statuses, stages, pipelines, methods, columns & facts
  assert.equal(translateStatus("Recording"), "جاري التسجيل");
  assert.equal(translateStatus("timed_out"), "انتهت المهلة");
  assert.equal(translateStatus("CustomStatus"), "CustomStatus");
  assert.equal(translateStageName("original_localization", "Orig"), "التوطين الأصلي (Original)");
  assert.equal(translatePipelineName("pipeline_a_v5"), "المسار أ: التوطين والتتبع المشترك (V5)");
  assert.equal(translateMethodName("Improved"), "التوطين المقترح (Improved)");
  assert.equal(translateColumnHeader("RSSI_dBm"), "قوة الإشارة (dBm)");
  assert.equal(translateColumnHeader("Unknown_Col_123"), "Unknown_Col_123");
  assert.equal(translateFactKey("Number of Sources"), "عدد المصادر المكتشفة");
});

test("Stage 3: DataTable translates column headers display-only while preserving underlying row keys for filtering", async () => {
  const { DataTable } = await loadFrontendModule("src/components/processing/DataTable.jsx");

  const rows = [
    { filename: "rx01.csv", uploading_device: "rx-01", row_count: 120, sha256: "abcdef123456" },
    { filename: "rx02.csv", uploading_device: "rx-02", row_count: 85, sha256: "fedcba654321" },
    { filename: "rx03.csv", uploading_device: "rx-03", row_count: 90, sha256: "111111222222" },
    { filename: "rx04.csv", uploading_device: "rx-04", row_count: 95, sha256: "333333444444" },
    { filename: "rx05.csv", uploading_device: "rx-05", row_count: 100, sha256: "555555666666" },
    { filename: "rx06.csv", uploading_device: "rx-06", row_count: 105, sha256: "777777888888" },
  ];
  const data = {
    columns: ["filename", "uploading_device", "row_count", "sha256"],
    rows,
    total_rows: 6,
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(DataTable, { data, title: "ملفات الإدخال", searchable: true, pageSize: 10 }));
    });

    const ths = findAllNodes(container, (n) => n.tagName === "TH");
    assert.equal(ths.length, 4);
    assert.equal(ths[0].textContent, "File");
    assert.ok(getProps(ths[0]).title.includes("filename"));
    assert.equal(ths[1].textContent, "Device");
    assert.ok(getProps(ths[1]).title.includes("uploading_device"));
    assert.equal(ths[2].textContent, "Rows");
    assert.equal(ths[3].textContent, "SHA-256");

    // Underlying row keys remain untouched so cells & search work on raw keys
    assert.ok(container.textContent.includes("rx01.csv"));
    assert.ok(container.textContent.includes("rx02.csv"));
    // Verify filtering still works against raw row keys even though headers are translated
    const searchInput = findAllNodes(container, (n) => n.tagName === "INPUT")[0];
    assert.ok(searchInput, "Search input should exist");
    ReactDOM.flushSync(() => getProps(searchInput).onChange({ target: { value: "rx-02" } }));
    assert.ok(!container.textContent.includes("rx01.csv"));
    assert.ok(container.textContent.includes("rx02.csv"));
    // Verify original data object keys were never mutated
    assert.deepEqual(Object.keys(rows[0]), ["filename", "uploading_device", "row_count", "sha256"]);
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 3: AlertBanner translates backend error messages while passing unknown messages cleanly", async () => {
  const { AlertBanner } = await loadFrontendModule("src/components/AlertBanner.jsx");
  const { LTR_ISOLATE_START, LTR_ISOLATE_END } = await loadFrontendModule("src/utils/arTranslator.js");

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(AlertBanner, {
          type: "danger",
          children: "Device 'rx-04' not found",
        })
      );
    });
    assert.ok(container.textContent.includes("غير موجود"));
    assert.ok(container.textContent.includes(`${LTR_ISOLATE_START}rx-04${LTR_ISOLATE_END}`));

    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(AlertBanner, {
          type: "warning",
          children: "Custom unknown notice XYZ",
        })
      );
    });
    assert.ok(container.textContent.includes("Custom unknown notice XYZ"));
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 3: HeatmapCanvas and SonarCanvas redraw on [data-theme] MutationObserver and document.fonts.ready", async () => {
  const { HeatmapCanvas } = await loadFrontendModule("src/components/processing/HeatmapCanvas.jsx");
  const { SonarCanvas } = await loadFrontendModule("src/components/processing/SonarCanvas.jsx");

  const origMO = globalThis.MutationObserver;
  const origGetCS = globalThis.getComputedStyle;
  const origFonts = doc.fonts;

  const observerCallbacks = [];
  let resolveFonts;
  const fontsPromise = new Promise((r) => {
    resolveFonts = r;
  });

  globalThis.MutationObserver = class MockMutationObserver {
    constructor(cb) {
      this.cb = cb;
      observerCallbacks.push(cb);
    }
    observe() {}
    disconnect() {}
  };
  globalThis.getComputedStyle = () => ({
    getPropertyValue: (k) => (k === "--viz-schematic-bg" ? "#f8fafc" : ""),
  });
  doc.fonts = { ready: fontsPromise };

  let fillRectCalls = 0;
  const origMakeCreate = doc.createElement;
  doc.createElement = (tag) => {
    const node = origMakeCreate(tag);
    if (String(tag).toUpperCase() === "CANVAS") {
      const baseGetCtx = node.getContext.bind(node);
      node.getContext = (kind) => {
        const ctx = baseGetCtx(kind);
        const origFillRect = ctx.fillRect;
        ctx.fillRect = (...args) => {
          fillRectCalls += 1;
          return origFillRect.apply(ctx, args);
        };
        return ctx;
      };
    }
    return node;
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(
          "div",
          null,
          React.createElement(HeatmapCanvas, {
            roomLength: 5,
            roomWidth: 8,
            devices: { TX1: [0, 4], RX1: [5, 4] },
            title: "هندسة الغرفة",
          }),
          React.createElement(SonarCanvas, {
            methodName: "Original",
            sonarData: {
              r_max_m: 5,
              devices_polar: {},
              methods: {
                Original: {
                  frames: [{ k: 0, time_label: "12:00:00", period: "PERSON", sweep_deg: 0, points: [] }],
                },
              },
            },
          })
        )
      );
    });
    const initialDraws = fillRectCalls;
    assert.ok(initialDraws >= 2, "Both HeatmapCanvas and SonarCanvas should draw initially");
    assert.ok(observerCallbacks.length >= 2, "Both canvases should subscribe to [data-theme] MutationObserver");

    // 1. Simulate [data-theme] toggle via MutationObserver
    ReactDOM.flushSync(() => {
      for (const cb of observerCallbacks) cb([{ attributeName: "data-theme" }]);
    });
    const afterThemeDraws = fillRectCalls;
    assert.ok(afterThemeDraws > initialDraws, "Toggling [data-theme] should trigger canvas redraw");

    // 2. Simulate bundled fonts becoming ready
    resolveFonts();
    await new Promise((r) => setTimeout(r, 20));
    assert.ok(fillRectCalls > afterThemeDraws, "document.fonts.ready should trigger canvas redraw");
  } finally {
    doc.createElement = origMakeCreate;
    doc.fonts = origFonts;
    globalThis.MutationObserver = origMO;
    globalThis.getComputedStyle = origGetCS;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("Stage 3: Local offline fonts bundled via @fontsource with zero external font CDN URLs", () => {
  const frontendRoot = path.resolve(process.cwd(), "central_controller/frontend");
  const indexHtml = fs.readFileSync(path.join(frontendRoot, "index.html"), "utf8");
  const mainJsx = fs.readFileSync(path.join(frontendRoot, "src/main.jsx"), "utf8");
  const themeCss = fs.readFileSync(path.join(frontendRoot, "src/styles/theme.css"), "utf8");
  const pkgJson = JSON.parse(fs.readFileSync(path.join(frontendRoot, "package.json"), "utf8"));

  assert.ok(pkgJson.dependencies["@fontsource/ibm-plex-sans-arabic"], "IBM Plex Sans Arabic must be in dependencies");
  assert.ok(pkgJson.dependencies["@fontsource/jetbrains-mono"], "JetBrains Mono must be in dependencies");
  assert.ok(mainJsx.includes("@fontsource/ibm-plex-sans-arabic"), "main.jsx must import local Arabic font");
  assert.ok(mainJsx.includes("@fontsource/jetbrains-mono"), "main.jsx must import local monospace font");

  for (const content of [indexHtml, mainJsx, themeCss]) {
    assert.ok(!/fonts\.googleapis\.com|fonts\.gstatic\.com|cdn\.|unpkg\.com/i.test(content), "Must have zero external font CDN URLs");
  }

  assert.ok(themeCss.includes("--viz-stage-bg"), "theme.css must define visualization focal-point tokens");
  assert.ok(themeCss.includes("--viz-schematic-bg"), "theme.css must define schematic canvas tokens");
  assert.ok(themeCss.includes("--viz-heatmap-bg"), "theme.css must define heatmap canvas tokens");
  assert.ok(themeCss.includes(".viz-stage"), "theme.css must define .viz-stage focal container");
});

test("Stage 3: Modal traps Tab/Shift+Tab inside focusable controls and closes on Escape", async () => {
  const { Modal } = await loadFrontendModule("src/components/Modal.jsx");

  let closed = 0;
  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(
          Modal,
          { title: "نافذة اختبار", onClose: () => { closed += 1; } },
          React.createElement("button", { type: "button", id: "btn-first" }, "الأول"),
          React.createElement("button", { type: "button", id: "btn-last" }, "الأخير")
        )
      );
    });
    await new Promise((r) => setTimeout(r, 20));

    const dialog = findAllNodes(container, (n) => getProps(n)?.role === "dialog")[0];
    assert.ok(dialog);
    const buttons = findAllNodes(dialog, (n) => n.tagName === "BUTTON");
    assert.ok(buttons.length >= 3); // close X + btn-first + btn-last

    // Simulate querySelectorAll returning focusable buttons inside panelRef
    dialog.querySelectorAll = () => buttons;
    const lastBtn = buttons[buttons.length - 1];
    const firstBtn = buttons[0];
    lastBtn.focus();

    let prevented = false;
    globalThis.dispatchEvent({
      type: "keydown",
      key: "Tab",
      shiftKey: false,
      preventDefault() {
        prevented = true;
      },
    });
    assert.equal(prevented, true, "Tab on last focusable element should wrap to first");
    assert.equal(doc.activeElement, firstBtn);

    prevented = false;
    globalThis.dispatchEvent({
      type: "keydown",
      key: "Tab",
      shiftKey: true,
      preventDefault() {
        prevented = true;
      },
    });
    assert.equal(prevented, true, "Shift+Tab on first focusable element should wrap to last");
    assert.equal(doc.activeElement, lastBtn);

    globalThis.dispatchEvent({ type: "keydown", key: "Escape" });
    assert.equal(closed, 1, "Escape should close modal");
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});
