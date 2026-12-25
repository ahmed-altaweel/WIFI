import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

test("P5-3: StoragePage patches rows in-place on upload_updated without full list reload", async () => {
  const { StoragePage } = await loadFrontendModule("src/pages/StoragePage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  let uploadsGetCount = 0;
  let browseGetCount = 0;

  globalThis.fetch = async (url) => {
    const sUrl = String(url);
    if (sUrl === "/api/uploads") {
      uploadsGetCount += 1;
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          {
            upload_id: "upl-1",
            session_id: "sess-1",
            device_id: "rx-1",
            filename: "RSSI.csv",
            format: "CSV",
            expected_checksum: "a".repeat(64),
            actual_checksum: null,
            total_bytes: 1000,
            uploaded_bytes: 100,
            status: "Uploading",
            error_message: null,
          },
        ],
      };
    }
    if (sUrl.startsWith("/api/storage/browse")) {
      browseGetCount += 1;
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({ root: "/recordings", subdir: "", entries: [] }),
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(StoragePage, {
          storageConfig: { default_root: "/recordings", allowed_roots: ["/recordings"], available_templates: [] },
          onRefreshStorage: () => {},
          liveUploadEvent: null,
        })
      );
    });
    await new Promise((r) => setTimeout(r, 60));

    assert.equal(uploadsGetCount, 1);
    assert.equal(browseGetCount, 1);
    assert.ok(container.textContent.includes("10%"));

    // Send 3 live chunk progress events -> uploadsGetCount MUST remain 1!
    for (const bytes of [300, 500, 800]) {
      ReactDOM.flushSync(() => {
        root.render(
          React.createElement(StoragePage, {
            storageConfig: { default_root: "/recordings", allowed_roots: ["/recordings"], available_templates: [] },
            onRefreshStorage: () => {},
            liveUploadEvent: {
              upload_id: "upl-1",
              session_id: "sess-1",
              device_id: "rx-1",
              filename: "RSSI.csv",
              format: "CSV",
              expected_checksum: "a".repeat(64),
              total_bytes: 1000,
              uploaded_bytes: bytes,
              status: "Uploading",
              _ts: bytes,
            },
          })
        );
      });
    }
    await new Promise((r) => setTimeout(r, 40));

    assert.equal(uploadsGetCount, 1, "Progress upload_updated must patch row in-place instead of reloading /api/uploads");
    assert.equal(browseGetCount, 1, "Progress events must not trigger directory browse");
    assert.ok(container.textContent.includes("80%"), `Expected 80% progress in: ${container.textContent}`);

    // Terminal Completed event patches row AND refreshes browse once without reloading /api/uploads
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(StoragePage, {
          storageConfig: { default_root: "/recordings", allowed_roots: ["/recordings"], available_templates: [] },
          onRefreshStorage: () => {},
          liveUploadEvent: {
            upload_id: "upl-1",
            session_id: "sess-1",
            device_id: "rx-1",
            filename: "RSSI.csv",
            format: "CSV",
            expected_checksum: "a".repeat(64),
            actual_checksum: "a".repeat(64),
            total_bytes: 1000,
            uploaded_bytes: 1000,
            status: "Completed",
            _ts: 9999,
          },
        })
      );
    });
    await new Promise((r) => setTimeout(r, 40));

    assert.equal(uploadsGetCount, 1, "Terminal upload_updated should patch row without /api/uploads reload");
    assert.equal(browseGetCount, 2, "Completed upload should refresh directory browser");
    assert.ok(container.textContent.includes("100%"));
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});
