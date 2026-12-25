import test from "node:test";
import assert from "node:assert/strict";
import { installDomShim, loadFrontendModule, findAllNodes } from "./helpers/react_dom_harness.mjs";

const { React, ReactDOM, createRoot, makeNode } = installDomShim();

function getProps(node) {
  const k = Object.keys(node).find((key) => key.startsWith("__reactProps"));
  return k ? node[k] : null;
}

test("Stage 2 (D3): geometryPreview computes uncovered zones and clamps CSS-scaled drag coordinates", async () => {
  const {
    computeGeometricCoveragePreview,
    clampDraggedRoomCoord,
    hitTestDeviceMarker,
  } = await loadFrontendModule("src/components/processing/geometryPreview.js");

  // 1. Coverage preview with 1 link along bottom edge (y=1) leaves upper half uncovered
  const preview = computeGeometricCoveragePreview({
    roomLength: 5,
    roomWidth: 8,
    devices: { TX1: [0, 1], RX1: [5, 1] },
    corridorMode: "excess",
    corridorWidthM: 0.45,
  });
  assert.equal(preview.stats.linkCount, 1);
  assert.ok(preview.stats.uncoveredPct > 50, `Expected >50% uncovered with single edge link, got ${preview.stats.uncoveredPct}`);
  assert.ok(preview.stats.lowDensityPct > 0, "Expected single-link coverage zone");

  const fresnelPreview = computeGeometricCoveragePreview({
    roomLength: 5,
    roomWidth: 8,
    devices: { TX1: [0, 4], RX1: [5, 4], TX2: [2.5, 0], RX2: [2.5, 8] },
    corridorMode: "fresnel",
    frequencyGhz: 2.4,
  });
  assert.equal(fresnelPreview.stats.linkCount, 4);
  assert.ok(fresnelPreview.stats.multiLinkPct > 0, "Crossing links should create multi-link coverage near center");

  // 2. CSS scaling & clamping: canvas logical width 244 (plotW=180, margin.left=42), scaled by 0.5 in CSS (rect.width=122)
  const metrics = {
    canvasW: 244,
    canvasH: 350,
    margin: { top: 24, right: 22, bottom: 36, left: 42 },
    plotW: 180,
    plotH: 290,
    roomLength: 5,
    roomWidth: 8,
    snapStep: 0.05,
  };
  const scaledRect = { left: 100, top: 50, width: 122, height: 175 }; // 0.5x CSS scale

  // Center of plot in logical px = (42 + 90, 24 + 145) = (132, 169) -> CSS offset (66, 84.5)
  const hit = hitTestDeviceMarker(166, 134.5, scaledRect, {
    ...metrics,
    devices: { TX1: [2.5, 4.0], RX1: [0, 0] },
  });
  assert.equal(hit, "TX1", "CSS-scaled hit test must locate centered TX1 marker");

  // Out-of-bounds drag beyond top-right must clamp strictly to [5, 8]
  const clampedMax = clampDraggedRoomCoord(999, -50, scaledRect, metrics);
  assert.deepEqual(clampedMax, { x: 5, y: 8 });

  // Out-of-bounds drag beyond bottom-left must clamp strictly to [0, 0]
  const clampedMin = clampDraggedRoomCoord(10, 999, scaledRect, metrics);
  assert.deepEqual(clampedMin, { x: 0, y: 0 });
});

test("Stage 2 (D3): RoomGeometryEditor syncs canvas pointer drag and numeric inputs two-way", async () => {
  const { RoomGeometryEditor } = await loadFrontendModule("src/components/processing/RoomGeometryEditor.jsx");

  let latestDevices = { TX1: [2.5, 4.0], RX1: [5.0, 4.0] };
  const container = makeNode("DIV");
  const root = createRoot(container);

  function Wrapper() {
    const [devs, setDevs] = React.useState(latestDevices);
    return React.createElement(RoomGeometryEditor, {
      devices: devs,
      roomLength: 5,
      roomWidth: 8,
      cellSize: 1,
      detectedTransmitters: ["TX1"],
      detectedReceivers: ["RX1"],
      onChange: (next) => {
        latestDevices = next;
        setDevs(next);
      },
    });
  }

  try {
    ReactDOM.flushSync(() => root.render(React.createElement(Wrapper)));

    const canvas = findAllNodes(container, (n) => n.tagName === "CANVAS")[0];
    assert.ok(canvas, "Interactive canvas must render");
    const cw = Number(getProps(canvas).width);
    const ch = Number(getProps(canvas).height);
    const margin = { top: 24, right: 22, bottom: 36, left: 42 };
    const plotW = cw - margin.left - margin.right;
    const plotH = ch - margin.top - margin.bottom;

    // Mock 1:1 CSS bounding rect
    canvas.getBoundingClientRect = () => ({ left: 0, top: 0, width: cw, height: ch });

    // Pointer down on TX1 at (2.5, 4.0) -> center of plot
    const txPxX = margin.left + (2.5 / 5) * plotW;
    const txPxY = margin.top + (1 - 4.0 / 8) * plotH;
    ReactDOM.flushSync(() => {
      getProps(canvas).onPointerDown({ clientX: txPxX, clientY: txPxY, pointerId: 1 });
    });

    // Drag TX1 to (1.0, 6.0)
    const destPxX = margin.left + (1.0 / 5) * plotW;
    const destPxY = margin.top + (1 - 6.0 / 8) * plotH;
    ReactDOM.flushSync(() => {
      getProps(canvas).onPointerMove({ clientX: destPxX, clientY: destPxY, pointerId: 1 });
    });
    ReactDOM.flushSync(() => {
      getProps(canvas).onPointerUp({ clientX: destPxX, clientY: destPxY, pointerId: 1 });
    });

    assert.equal(latestDevices.TX1[0], 1.0, "Canvas drag should update TX1 X coordinate");
    assert.equal(latestDevices.TX1[1], 6.0, "Canvas drag should update TX1 Y coordinate");

    // Verify numeric input reflects dragged value and syncs back on edit
    const txXInput = findAllNodes(
      container,
      (n) => n.tagName === "INPUT" && getProps(n)?.["aria-label"] === "إحداثي X للجهاز TX1"
    )[0];
    assert.ok(txXInput);
    assert.equal(getProps(txXInput).value, "1", "Numeric input must sync immediately from canvas drag");

    ReactDOM.flushSync(() => getProps(txXInput).onChange({ target: { value: "3.25" } }));
    assert.equal(latestDevices.TX1[0], 3.25, "Numeric input edit must update TX1 coordinate");

    // Verify uncovered zone summary badges render
    assert.ok(container.textContent.includes("غير مغطاة (0 روابط):"));
    assert.ok(container.textContent.includes("تغطية منخفضة (رابط 1):"));
  } finally {
    ReactDOM.flushSync(() => root.unmount());
  }
});
