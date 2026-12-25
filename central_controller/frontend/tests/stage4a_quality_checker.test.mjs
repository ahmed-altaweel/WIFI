import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("Stage 4A: QualityReportPanel renders recommendation badges, KPIs, and links breakdown on SessionsPage", async () => {
  const { SessionsPage } = await loadFrontendModule("src/pages/SessionsPage.jsx");
  const { saveAuth } = await loadFrontendModule("src/api/client.js");
  saveAuth("tok-valid", "admin");

  const origFetch = globalThis.fetch;
  let lastQualityUrl = "";

  const mockReportCaution = {
    scope_type: "session",
    scope_id: "sess-q1",
    recommendation_code: "proceed_with_caution",
    recommendation_label: "تابع بحذر",
    badge_variant: "warning",
    summary_ar: "البيانات صالحة للمسار أ (V5) فقط؛ عدد الروابط (12) دون عتبة المسار ب (18).",
    causes: ["عدد الروابط الصالحة (12) أقل من عتبة المسار ب الشامل (min_valid_links = 18)."],
    metrics: {
      total_rows: 360,
      valid_rows: 350,
      missing_rows: 10,
      missing_rate_pct: 2.78,
      repeat_ratio_pct: 4.5,
      max_stuck_seconds: 2.0,
      stuck_links_count: 0,
      weak_links_count: 1,
      unstable_links_count: 0,
      weak_or_unstable_count: 1,
      total_links_observed: 12,
      valid_links_count: 12,
      min_valid_links_threshold: 18,
      pipeline_a_ready: true,
      pipeline_b_ready: false,
      duration_seconds: 60,
    },
    links: [
      {
        link: "RX1-TX1",
        total_rows: 30,
        valid_count: 29,
        missing_pct: 3.33,
        repeat_pct: 0,
        mean_rssi_dbm: -54.2,
        std_rssi_db: 1.4,
        valid_for_processing: true,
        status_label: "صالح",
      },
    ],
  };

  const mockReportRec = {
    ...mockReportCaution,
    recommendation_code: "re_record",
    recommendation_label: "أعد التسجيل",
    badge_variant: "danger",
    summary_ar: "جودة التسجيل غير كافية لمسار التحليل الشامل.",
    causes: ["عدد الروابط الصالحة (12) أقل من الحد الأدنى المطلوب (min_valid_links = 18)."],
  };

  globalThis.fetch = async (url) => {
    const sUrl = String(url);
    if (sUrl === "/api/sessions") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [
          {
            session_id: "sess-q1",
            name: "Quality Session",
            status: "Completed",
            selected_receivers: ["rx-1", "rx-2"],
            network_selections: {},
            schema_id: "vtw-default-rssi-v1",
            schema_version: 1,
            output_formats: ["CSV"],
            recording_config: {},
            storage_config: {},
            created_at: "2026-12-25T10:00:00Z",
          },
        ],
      };
    }
    if (sUrl === "/api/sessions/sess-q1/recordings") {
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => [{ recording_id: "rec-1", device_id: "rx-1", status: "Stopped", measurement_count: 180 }],
      };
    }
    if (sUrl.startsWith("/api/sessions/sess-q1/quality-check")) {
      lastQualityUrl = sUrl;
      const isB = sUrl.includes("pipeline_b_comprehensive");
      return {
        ok: true,
        status: 200,
        headers: { get: () => "application/json" },
        json: async () => (isB ? mockReportRec : mockReportCaution),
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
    await new Promise((r) => setTimeout(r, 100));

    const checkBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("فحص جودة التسجيل"))[0];
    assert.ok(checkBtn, "Quality check button should appear on SessionsPage");
    await getProps(checkBtn).onClick();
    await new Promise((r) => setTimeout(r, 100));

    assert.equal(lastQualityUrl, "/api/sessions/sess-q1/quality-check");
    assert.ok(container.textContent.includes("تابع بحذر"), `Expected badge text in: ${container.textContent}`);
    assert.ok(container.textContent.includes("12 / 18"));
    assert.ok(container.textContent.includes("2.78%"));

    // Expand links table
    const linksBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && n.textContent.includes("عرض تفاصيل الروابط"))[0];
    assert.ok(linksBtn);
    ReactDOM.flushSync(() => getProps(linksBtn).onClick());
    assert.ok(container.textContent.includes("RX1-TX1"));

    // Switch target pipeline selector to Pipeline B -> triggers re-check with target_pipeline param
    const targetSelect = findAllNodes(
      container,
      (n) => n.tagName === "SELECT" && getProps(n)?.["aria-label"] === "تقييم الجاهزية حسب المسار"
    )[0];
    assert.ok(targetSelect);
    await getProps(targetSelect).onChange({ target: { value: "pipeline_b_comprehensive" } });
    await new Promise((r) => setTimeout(r, 60));
    assert.ok(lastQualityUrl.includes("target_pipeline=pipeline_b_comprehensive"));
    assert.ok(container.textContent.includes("أعد التسجيل"));
  } finally {
    globalThis.fetch = origFetch;
    ReactDOM.flushSync(() => root.unmount());
  }
});
