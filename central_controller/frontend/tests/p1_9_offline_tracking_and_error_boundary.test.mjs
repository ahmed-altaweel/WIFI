import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

test("P1-9: PipelineBResults switches between stages including offline_tracking without hook violations", async () => {
  const { PipelineBResults } = await loadFrontendModule("src/components/processing/PipelineBResults.jsx");

  const run = { run_id: "run-p1-9-test", pipeline_id: "pipeline_b" };
  const stages = [
    {
      id: "load_data",
      data: {
        status: "Completed",
        data: {
          summary: {
            rows: 10,
            columns_count: 5,
            rows_in_experiment_window: 10,
            invalid_time: 0,
            missing_rssi: 0,
            unknown_devices: 0,
          },
          dtypes: { columns: ["col"], rows: [{ col: "rssi" }], total_rows: 1 },
          status_counts: { columns: ["status"], rows: [{ status: "EMPTY" }], total_rows: 1 },
          pair_counts_matrix: { rows: ["r1"], cols: ["t1"], values: [[5]] },
          sample_head: { columns: ["col"], rows: [], total_rows: 0 },
        },
        artifacts: {},
      },
    },
    {
      id: "offline_tracking",
      data: {
        status: "Completed",
        data: {
          room: { length: 6, width: 5, devices: { r1: [0, 0] } },
          methods: {
            Original: {
              track_count: 1,
              points: {
                columns: ["Track", "X", "Y", "Xs", "Ys"],
                rows: [{ Track: "T1", X: 1, Y: 2, Xs: 1.1, Ys: 2.1 }],
                total_rows: 1,
              },
              metrics: { columns: ["Track"], rows: [{ Track: "T1" }], total_rows: 1 },
            },
          },
        },
        artifacts: {},
      },
    },
    {
      id: "final_report",
      data: {
        status: "Completed",
        data: {
          facts: { links: 4 },
          warnings: [],
          assessment: { columns: ["Metric"], rows: [], total_rows: 0 },
          counts: { columns: ["Start"], rows: [], total_rows: 0 },
          execution: { columns: ["Stage"], rows: [], total_rows: 0 },
          limitations: ["test"],
        },
        artifacts: {},
      },
    },
  ];

  const container = makeNode("DIV");
  const root = createRoot(container);

  const origConsoleError = console.error;
  const hookErrors = [];
  console.error = (...args) => {
    const msg = args.map((a) => String(a)).join(" ");
    if (msg.includes("Hooks") || msg.includes("Rendered more hooks") || msg.includes("Rendered fewer hooks")) {
      hookErrors.push(msg);
    }
  };

  try {
    for (const st of [stages[0], stages[1], stages[2], stages[1], stages[0]]) {
      ReactDOM.flushSync(() => {
        root.render(
          React.createElement(PipelineBResults, {
            run,
            activeStageId: st.id,
            stageData: st.data,
          })
        );
      });
    }
    assert.equal(hookErrors.length, 0, `Expected zero hook errors, got: ${hookErrors.join(" | ")}`);
  } finally {
    console.error = origConsoleError;
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P1-9: PageErrorBoundary catches page crash and allows retry recovery", async () => {
  const { PageErrorBoundary } = await loadFrontendModule("src/components/PageErrorBoundary.jsx");

  let shouldCrash = true;
  function FlakyPage() {
    if (shouldCrash) {
      throw new Error("Simulated stage render crash");
    }
    return React.createElement("div", { "data-testid": "recovered" }, "تم الاسترجاع");
  }

  const container = makeNode("DIV");
  const root = createRoot(container);

  const origConsoleError = console.error;
  console.error = () => {};

  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(
          PageErrorBoundary,
          { resetKey: "processing" },
          React.createElement(FlakyPage)
        )
      );
    });

    const buttons = findAllNodes(container, (n) => n.tagName === "BUTTON");
    assert.ok(buttons.length >= 1, "ErrorBoundary fallback should render a retry button");

    shouldCrash = false;
    const retryBtn = buttons[0];
    const clickHandlers = [];
    // Invoke React's internal props onClick if attached via React DOM or fallback
    const reactPropsKey = Object.keys(retryBtn).find((k) => k.startsWith("__reactProps"));
    assert.ok(reactPropsKey, "Retry button should have React event props");
    ReactDOM.flushSync(() => {
      retryBtn[reactPropsKey].onClick({ preventDefault() {} });
    });

    const recovered = findAllNodes(container, (n) => n.attributes?.["data-testid"] === "recovered");
    assert.equal(recovered.length, 1, "Clicking retry should re-render the child cleanly");
  } finally {
    console.error = origConsoleError;
    ReactDOM.flushSync(() => root.unmount());
  }
});
