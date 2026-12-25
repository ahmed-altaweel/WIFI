import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

test("P4-1: apiRequest formats FastAPI array validation errors and shares 401 handling in media/download", async () => {
  const client = await loadFrontendModule("src/api/client.js");
  const { apiRequest, fetchAuthorizedBlobUrl, downloadAuthorizedFile, saveAuth, getStoredToken } = client;

  const origFetch = globalThis.fetch;
  let unauthorizedEvents = 0;
  const onUnauth = () => { unauthorizedEvents += 1; };
  globalThis.addEventListener("vtw:unauthorized", onUnauth);

  try {
    saveAuth("tok-123", "admin");

    // 1. 422 Pydantic array detail must NOT produce [object Object]
    globalThis.fetch = async () => ({
      ok: false,
      status: 422,
      statusText: "Unprocessable Entity",
      headers: { get: () => "application/json" },
      json: async () => ({
        detail: [
          { loc: ["body", "room", "length"], msg: "Input should be greater than 0" },
          { loc: ["body", "threshold"], msg: "Field required" },
        ],
      }),
      text: async () => "",
    });

    await assert.rejects(
      () => apiRequest("/api/processing/runs", { method: "POST", body: "{}" }),
      (err) => {
        assert.ok(!err.message.includes("[object Object]"), `Unexpected [object Object] in: ${err.message}`);
        assert.ok(err.message.includes("Input should be greater than 0"), `Missing validation msg in: ${err.message}`);
        assert.ok(err.message.includes("Field required"), `Missing second validation msg in: ${err.message}`);
        return true;
      }
    );

    // 2. fetchAuthorizedBlobUrl 401 must clearAuth and dispatch vtw:unauthorized
    saveAuth("tok-expired", "admin");
    unauthorizedEvents = 0;
    globalThis.fetch = async () => ({
      ok: false,
      status: 401,
      statusText: "Unauthorized",
      headers: { get: () => "application/json" },
      json: async () => ({ detail: "Token expired" }),
      text: async () => "",
    });

    await assert.rejects(() => fetchAuthorizedBlobUrl("/api/processing/runs/r1/media/plot.png"));
    assert.equal(getStoredToken(), "", "fetchAuthorizedBlobUrl 401 should clear stored token");
    assert.equal(unauthorizedEvents, 1, "fetchAuthorizedBlobUrl 401 should dispatch vtw:unauthorized");

    // 3. downloadAuthorizedFile 401 must clearAuth and dispatch vtw:unauthorized
    saveAuth("tok-expired-2", "admin");
    unauthorizedEvents = 0;
    await assert.rejects(() => downloadAuthorizedFile("/api/processing/runs/r1/export/bundle", "b.zip"));
    assert.equal(getStoredToken(), "", "downloadAuthorizedFile 401 should clear stored token");
    assert.equal(unauthorizedEvents, 1, "downloadAuthorizedFile 401 should dispatch vtw:unauthorized");
  } finally {
    globalThis.fetch = origFetch;
    globalThis.removeEventListener("vtw:unauthorized", onUnauth);
  }
});

test("P4-1: AuthorizedMedia catches download rejections instead of causing unhandled rejection", async () => {
  const { AuthorizedMedia } = await loadFrontendModule("src/components/processing/AuthorizedMedia.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  let callCount = 0;
  globalThis.fetch = async () => {
    callCount += 1;
    if (callCount === 1) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "image/png" },
        blob: async () => new Blob(["png"]),
      };
    }
    return {
      ok: false,
      status: 500,
      statusText: "Internal Server Error",
      headers: { get: () => "application/json" },
      json: async () => ({ detail: "Bundle error" }),
      text: async () => "",
    };
  };

  let unhandledCount = 0;
  const onUnhandled = () => { unhandledCount += 1; };
  process.on("unhandledRejection", onUnhandled);

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(AuthorizedMedia, { runId: "run1", relPath: "plots/fig.png", title: "رسم" }));
    });
    await new Promise((r) => setTimeout(r, 30));

    const buttons = findAllNodes(container, (n) => n.tagName === "BUTTON");
    assert.equal(buttons.length, 1);
    const propsKey = Object.keys(buttons[0]).find((k) => k.startsWith("__reactProps"));
    await buttons[0][propsKey].onClick();
    await new Promise((r) => setTimeout(r, 30));

    assert.equal(unhandledCount, 0, "Download failure must not leak an unhandled promise rejection");
    assert.ok(container.textContent.includes("Bundle error") || container.textContent.includes("500"), `Expected visible error in component, got: ${container.textContent}`);
  } finally {
    process.off("unhandledRejection", onUnhandled);
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P4-1: useWebSocket stops reconnecting on 1008 auth rejection and increments reconnectCount after disconnect", async () => {
  const { useWebSocket } = await loadFrontendModule("src/hooks/useWebSocket.js");
  const { saveAuth, getStoredToken } = await loadFrontendModule("src/api/client.js");

  const origWebSocket = globalThis.WebSocket;
  const origSetTimeout = globalThis.setTimeout;
  const origClearTimeout = globalThis.clearTimeout;

  const sockets = [];
  let scheduledTimers = [];
  let timerSeq = 1;

    class MockWebSocket {
      constructor(url) {
        this.url = url;
        this.readyState = 0;
        this.sentMessages = [];
        sockets.push(this);
      }
      send(msg) {
        this.sentMessages.push(msg);
      }
      close(code = 1000) {
        this.readyState = 3;
        if (this.onclose) this.onclose({ code });
      }
    }
  MockWebSocket.OPEN = 1;

  globalThis.WebSocket = MockWebSocket;
  globalThis.setTimeout = (fn, ms) => {
    if (ms >= 2000) {
      const id = timerSeq++;
      scheduledTimers.push({ id, fn, ms, cleared: false });
      return id;
    }
    return origSetTimeout(fn, ms);
  };
  globalThis.clearTimeout = (id) => {
    const t = scheduledTimers.find((x) => x.id === id);
    if (t) t.cleared = true;
    return origClearTimeout(id);
  };

  let latestState = null;
  function Probe() {
    latestState = useWebSocket(() => {});
    return React.createElement("div", null, String(latestState.wsConnected));
  }

  let unauthCount = 0;
  const onUnauth = () => { unauthCount += 1; };
  globalThis.addEventListener("vtw:unauthorized", onUnauth);

  const container = makeNode("DIV");
  const root = createRoot(container);

  try {
    // Part A: clean /ws URL without ?token= and expired token rejected with 1008 must NOT schedule reconnect
    saveAuth("expired-jwt", "admin");
    ReactDOM.flushSync(() => root.render(React.createElement(Probe)));
    assert.equal(sockets.length, 1);
    assert.ok(!sockets[0].url.includes("?token="), `WebSocket URL must not expose token in query: ${sockets[0].url}`);
    assert.ok(sockets[0].url.endsWith("/ws"));

    // First-frame auth sent on open, then server closes with 1008 after rejecting token -> must NOT reconnect
    ReactDOM.flushSync(() => {
      sockets[0].readyState = 1;
      sockets[0].onopen();
    });
    assert.equal(
      sockets[0].sentMessages[0],
      JSON.stringify({ type: "auth", token: "expired-jwt" }),
      "First frame must send JSON auth payload"
    );

    ReactDOM.flushSync(() => {
      sockets[0].onclose({ code: 1008 });
    });

    const activeReconnects = scheduledTimers.filter((t) => !t.cleared);
    assert.equal(activeReconnects.length, 0, "Auth rejection (1008) after first-frame auth must NOT schedule reconnect");
    assert.equal(unauthCount, 1, "Auth rejection (1008) must trigger vtw:unauthorized");
    assert.equal(getStoredToken(), "", "Auth rejection must clear stored token");

    ReactDOM.flushSync(() => root.unmount());

    // Part B: transient disconnect after open MUST reconnect and bump reconnectCount
    sockets.length = 0;
    scheduledTimers = [];
    saveAuth("valid-jwt", "admin");
    const container2 = makeNode("DIV");
    const root2 = createRoot(container2);

    ReactDOM.flushSync(() => root2.render(React.createElement(Probe)));
    assert.equal(sockets.length, 1);
    ReactDOM.flushSync(() => {
      sockets[0].readyState = 1;
      sockets[0].onopen();
    });
    assert.equal(latestState.reconnectCount, 0, "Initial connect should keep reconnectCount at 0");

    // Backend restart drops connection (1006)
    ReactDOM.flushSync(() => {
      sockets[0].onclose({ code: 1006 });
    });
    const pending = scheduledTimers.filter((t) => !t.cleared);
    assert.equal(pending.length, 1, "Transient disconnect should schedule reconnect");

    // Execute reconnect callback
    ReactDOM.flushSync(() => pending[0].fn());
    assert.equal(sockets.length, 2);
    ReactDOM.flushSync(() => {
      sockets[1].readyState = 1;
      sockets[1].onopen();
    });
    assert.equal(latestState.reconnectCount, 1, "Reconnect should increment reconnectCount");

    ReactDOM.flushSync(() => root2.unmount());

    // Part C: handshake failure (code 1006 before open) with /api/auth/me returning 401 must NOT reconnect
    sockets.length = 0;
    scheduledTimers = [];
    unauthCount = 0;
    const origFetch = globalThis.fetch;
    globalThis.fetch = async (url) => {
      assert.equal(url, "/api/auth/me");
      return { ok: false, status: 401 };
    };
    saveAuth("expired-before-open", "admin");
    const container3 = makeNode("DIV");
    const root3 = createRoot(container3);
    try {
      ReactDOM.flushSync(() => root3.render(React.createElement(Probe)));
      assert.equal(sockets.length, 1);
      ReactDOM.flushSync(() => {
        sockets[0].onclose({ code: 1006 });
      });
      await new Promise((r) => origSetTimeout(r, 30));
      assert.equal(scheduledTimers.filter((t) => !t.cleared).length, 0, "Handshake 401 via /api/auth/me must stop reconnect");
      assert.equal(unauthCount, 1, "Handshake 401 via /api/auth/me must trigger vtw:unauthorized");
      assert.equal(getStoredToken(), "", "Handshake 401 must clear stored token");
    } finally {
      globalThis.fetch = origFetch;
      ReactDOM.flushSync(() => root3.unmount());
    }
  } finally {
    globalThis.WebSocket = origWebSocket;
    globalThis.setTimeout = origSetTimeout;
    globalThis.clearTimeout = origClearTimeout;
    globalThis.removeEventListener("vtw:unauthorized", onUnauth);
  }
});

test("P4-1: ProcessingPage refetches runs on reconnectCount change and catches export download failures", async () => {
  const { ProcessingPage } = await loadFrontendModule("src/pages/ProcessingPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  const fetchedUrls = [];
  let unhandledCount = 0;
  const onUnhandled = () => { unhandledCount += 1; };
  process.on("unhandledRejection", onUnhandled);

  globalThis.fetch = async (url) => {
    fetchedUrls.push(String(url));
    if (String(url).includes("/export/")) {
      return {
        ok: false,
        status: 500,
        statusText: "Internal Server Error",
        headers: { get: () => "application/json" },
        json: async () => ({ detail: "Export zip failed" }),
        text: async () => "",
      };
    }
    if (url === "/api/processing/experiments") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (url === "/api/processing/pipelines") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (url === "/api/processing/configs") return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => [] };
    if (url === "/api/processing/runs") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [{ run_id: "run-abc", pipeline_id: "pipeline_b", status: "Completed", stages: [] }],
      };
    }
    if (String(url).startsWith("/api/processing/runs/run-abc")) {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => ({
          run_id: "run-abc",
          pipeline_id: "pipeline_b",
          status: "Completed",
          completed_stages: 1,
          total_stages: 1,
          input_files: ["a.csv"],
          stages: [],
        }),
      };
    }
    return { ok: true, status: 200, headers: { get: () => "application/json" }, json: async () => ({}) };
  };

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(React.createElement(ProcessingPage, { reconnectCount: 0 }));
    });
    await new Promise((r) => setTimeout(r, 40));

    const initialRunsFetches = fetchedUrls.filter((u) => u === "/api/processing/runs").length;
    assert.equal(initialRunsFetches, 1);

    // Trigger reconnect
    ReactDOM.flushSync(() => {
      root.render(React.createElement(ProcessingPage, { reconnectCount: 1 }));
    });
    await new Promise((r) => setTimeout(r, 40));

    const afterReconnectRunsFetches = fetchedUrls.filter((u) => u === "/api/processing/runs").length;
    assert.equal(afterReconnectRunsFetches, 2, "ProcessingPage should refetch runs after reconnect");

    // Switch to results tab and click ZIP export button
    const tabBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("2."));
    assert.equal(tabBtn.length, 1);
    const tabPropsKey = Object.keys(tabBtn[0]).find((k) => k.startsWith("__reactProps"));
    ReactDOM.flushSync(() => {
      tabBtn[0][tabPropsKey].onClick({ preventDefault() {} });
    });

    const zipBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("ZIP"));
    assert.equal(zipBtn.length, 1);
    const zipPropsKey = Object.keys(zipBtn[0]).find((k) => k.startsWith("__reactProps"));
    await zipBtn[0][zipPropsKey].onClick({ preventDefault() {} });
    await new Promise((r) => setTimeout(r, 30));

    assert.equal(unhandledCount, 0, "Export download failure must not cause unhandled rejection");
    assert.ok(container.textContent.includes("Export zip failed"), "Export failure message should appear in alert banner");
  } finally {
    process.off("unhandledRejection", onUnhandled);
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});
