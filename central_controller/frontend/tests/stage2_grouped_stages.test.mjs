import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

const ALL_21_STAGE_IDS = [
  "load_data",
  "raw_analysis",
  "signal_analysis",
  "link_quality_analysis",
  "preprocessing",
  "window_analysis",
  "reference_analysis",
  "detection_analysis",
  "diagnostics",
  "pca",
  "nmf",
  "original_localization",
  "improved_localization",
  "localization_comparison",
  "parameter_sweep",
  "spatial_analysis",
  "export_windows",
  "offline_tracking",
  "live_tracking",
  "sonar_visualization",
  "final_report",
];

test("Stage 2 (D6): All 21 Pipeline B stage IDs map cleanly into 5 Arabic groups without drops or duplicates", async () => {
  const { PIPELINE_B_STAGE_GROUPS, groupPipelineBStages } = await loadFrontendModule(
    "src/components/processing/PipelineBResults.jsx"
  );

  assert.deepEqual(
    PIPELINE_B_STAGE_GROUPS.map((g) => g.label),
    ["البيانات", "التحليل", "التوطين", "التتبع", "التقرير"]
  );

  const mockStages = ALL_21_STAGE_IDS.map((id, i) => ({
    stage_id: id,
    stage_order: i + 1,
    stage_name: id,
    status: "Completed",
  }));

  const grouped = groupPipelineBStages(mockStages);
  assert.equal(grouped.length, 5);
  const flattened = grouped.flatMap((g) => g.stages.map((s) => s.stage_id));
  assert.equal(flattened.length, 21);
  assert.equal(new Set(flattened).size, 21);
  for (const id of ALL_21_STAGE_IDS) {
    assert.ok(flattened.includes(id), `Missing stage ID ${id} from grouped output`);
  }
});

test("Stage 2 (D6): PipelineBStageSelector switches between the 5 Arabic tabs and updates active stage", async () => {
  const { PipelineBStageSelector } = await loadFrontendModule("src/components/processing/PipelineBResults.jsx");

  const mockStages = ALL_21_STAGE_IDS.map((id, i) => ({
    stage_id: id,
    stage_order: i + 1,
    stage_name: id,
    status: i === 18 ? "Skipped" : "Completed",
  }));

  let active = "load_data";
  const container = makeNode("DIV");
  const root = createRoot(container);

  function Wrapper() {
    const [cur, setCur] = React.useState(active);
    return React.createElement(PipelineBStageSelector, {
      stages: mockStages,
      activeStageId: cur,
      onSelectStage: (sid) => {
        active = sid;
        setCur(sid);
      },
    });
  }

  try {
    ReactDOM.flushSync(() => root.render(React.createElement(Wrapper)));

    const tabs = findAllNodes(container, (n) => n.tagName === "BUTTON" && getProps(n)?.role === "tab");
    assert.equal(tabs.length, 5);
    assert.equal(getProps(tabs[0])["aria-selected"], true); // البيانات
    assert.ok(container.textContent.includes("قراءة ملفات القياس"), "Initial group should show Data stages");
    assert.ok(!container.textContent.includes("التوطين الأصلي"), "Localization stage should stay hidden under Localization tab");

    // Click التوطين tab
    const locTab = tabs.find((t) => t.textContent.includes("التوطين"));
    assert.ok(locTab);
    ReactDOM.flushSync(() => getProps(locTab).onClick());
    assert.equal(active, "original_localization", "Clicking التوطين tab should select first localization stage");
    assert.ok(container.textContent.includes("التوطين الأصلي (Original)"));
    assert.ok(container.textContent.includes("التوطين المقترح متعدد المصادر (Improved)"));

    // Click التتبع tab
    const trackTab = findAllNodes(container, (n) => n.tagName === "BUTTON" && getProps(n)?.role === "tab").find((t) =>
      t.textContent.includes("التتبع")
    );
    ReactDOM.flushSync(() => getProps(trackTab).onClick());
    assert.equal(active, "offline_tracking");
    assert.ok(container.textContent.includes("التتبع غير المتصل"));

    // Click التقرير tab
    const repTab = findAllNodes(container, (n) => n.tagName === "BUTTON" && getProps(n)?.role === "tab").find((t) =>
      t.textContent.includes("التقرير")
    );
    ReactDOM.flushSync(() => getProps(repTab).onClick());
    assert.equal(active, "final_report");
    assert.ok(container.textContent.includes("التقرير النهائي"));
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});
