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

test("P4-4: Shared LoadingState, SelectableCard, and PageToolbar render accessible markup", async () => {
  const { LoadingState } = await loadFrontendModule("src/components/LoadingState.jsx");
  const { SelectableCard } = await loadFrontendModule("src/components/SelectableCard.jsx");
  const { PageToolbar } = await loadFrontendModule("src/components/PageToolbar.jsx");

  const container = makeNode("DIV");
  const root = createRoot(container);
  let clicked = 0;
  let searchVal = "";

  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(
          "div",
          null,
          React.createElement(LoadingState, { label: "جاري التحميل..." }),
          React.createElement(
            SelectableCard,
            { active: true, onClick: () => { clicked += 1; } },
            React.createElement("span", null, "بطاقة")
          ),
          React.createElement(PageToolbar, {
            search: "",
            onSearchChange: (v) => { searchVal = v; },
            searchPlaceholder: "بحث...",
          })
        )
      );
    });

    const statusNodes = findAllNodes(container, (n) => getProps(n)?.role === "status");
    assert.equal(statusNodes.length, 1, "LoadingState should expose role='status'");
    assert.ok(statusNodes[0].textContent.includes("جاري التحميل"));

    const cardBtn = findAllNodes(container, (n) => n.tagName === "BUTTON" && getProps(n)?.["aria-pressed"] === true);
    assert.equal(cardBtn.length, 1, "SelectableCard should set aria-pressed=true when active");
    assert.ok(String(getProps(cardBtn[0]).className).includes("selectable-card"));
    ReactDOM.flushSync(() => getProps(cardBtn[0]).onClick());
    assert.equal(clicked, 1);

    const searchInput = findAllNodes(container, (n) => n.tagName === "INPUT")[0];
    assert.ok(searchInput, "PageToolbar should render search input");
    ReactDOM.flushSync(() => getProps(searchInput).onChange({ target: { value: "rx-01" } }));
    assert.equal(searchVal, "rx-01");
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});

test("P4-4: Modal manages focus on open and restores previous focus on unmount", async () => {
  const { Modal } = await loadFrontendModule("src/components/Modal.jsx");

  const triggerBtn = makeNode("BUTTON");
  triggerBtn.focus();
  assert.ok(doc.activeElement === triggerBtn);

  const container = makeNode("DIV");
  const root = createRoot(container);
  try {
    ReactDOM.flushSync(() => {
      root.render(
        React.createElement(Modal, { title: "عنوان", onClose: () => {} }, React.createElement("div", null, "محتوى"))
      );
    });
    await new Promise((r) => setTimeout(r, 20));

    const dialog = findAllNodes(container, (n) => getProps(n)?.role === "dialog")[0];
    assert.ok(dialog, "Modal should render dialog element");
    assert.ok(doc.activeElement === dialog, "Modal should move focus into the dialog on open");

    ReactDOM.flushSync(() => root.unmount());
    assert.ok(doc.activeElement === triggerBtn, "Closing/unmounting Modal should restore prior focus");
  } catch (err) {
    ReactDOM.flushSync(() => root.unmount());
    throw err;
  }
});

test("P4-4: theme.css defines sticky opaque headers/action bar below modal z-index and responsive breakpoints", () => {
  const cssPath = path.resolve(process.cwd(), "central_controller/frontend/src/styles/theme.css");
  const css = fs.readFileSync(cssPath, "utf8");

  assert.ok(css.includes(".selectable-card"), "theme.css must style .selectable-card");
  assert.ok(css.includes(".action-bar-sticky"), "theme.css must define .action-bar-sticky");
  assert.ok(css.includes("position: sticky"), "theme.css must include sticky positioning for headers/action bar");
  assert.ok(css.includes("var(--table-header-bg)"), "theme.css must use opaque --table-header-bg token for sticky th");
  assert.ok(css.includes("@media (max-width: 480px)"), "theme.css must include mobile 375px breakpoint");

  // Verify sticky z-index values stay strictly below modal-backdrop (100)
  const modalZMatch = css.match(/\.modal-backdrop\s*\{[^}]*z-index:\s*(\d+)/s);
  const stickyBarZMatch = css.match(/\.action-bar-sticky\s*\{[^}]*z-index:\s*(\d+)/s);
  const thZMatch = css.match(/th\s*\{[^}]*z-index:\s*(\d+)/s);
  assert.ok(modalZMatch && stickyBarZMatch && thZMatch, "z-index declarations must exist for modal, sticky bar, and th");
  const modalZ = Number(modalZMatch[1]);
  assert.ok(Number(stickyBarZMatch[1]) < modalZ, "action-bar-sticky z-index must be strictly below modal-backdrop");
  assert.ok(Number(thZMatch[1]) < modalZ, "thead th z-index must be strictly below modal-backdrop");
});
