/**
 * Lightweight frontend-only geometric coverage & Fresnel/excess-path corridor preview.
 * Strictly visual/advisory before execution — never duplicates or alters backend math_core.py.
 */

export function classifyGeometryDevices(devices = {}, detectedTransmitters = [], detectedReceivers = []) {
  const txList = [];
  const rxList = [];
  for (const [id, coords] of Object.entries(devices || {})) {
    if (!Array.isArray(coords) || coords.length < 2) continue;
    const x = Number(coords[0]);
    const y = Number(coords[1]);
    if (!Number.isFinite(x) || !Number.isFinite(y)) continue;
    const isTx =
      (detectedTransmitters || []).includes(id) ||
      (!(detectedReceivers || []).includes(id) && /^tx/i.test(id));
    if (isTx) txList.push({ id, x, y });
    else rxList.push({ id, x, y });
  }
  return { txList, rxList };
}

export function buildPreviewLinks(txList, rxList) {
  const links = [];
  for (const rx of rxList) {
    for (const tx of txList) {
      const dx = tx.x - rx.x;
      const dy = tx.y - rx.y;
      const length = Math.hypot(dx, dy);
      if (length > 1e-4) {
        links.push({
          rxId: rx.id,
          txId: tx.id,
          ax: rx.x,
          ay: rx.y,
          bx: tx.x,
          by: tx.y,
          length,
        });
      }
    }
  }
  return links;
}

export function countPointCoverage(
  px,
  py,
  links,
  { corridorMode = "excess", corridorWidthM = 0.45, frequencyGhz = 2.4 } = {}
) {
  if (!links.length) return 0;
  const widthM = Math.max(0.12, Number(corridorWidthM) || 0.45);
  const freq = Math.max(0.5, Number(frequencyGhz) || 2.4);
  const wavelength = 0.299792458 / freq;
  let count = 0;

  for (let i = 0; i < links.length; i++) {
    const lk = links[i];
    if (corridorMode === "fresnel") {
      const ux = (lk.bx - lk.ax) / lk.length;
      const uy = (lk.by - lk.ay) / lk.length;
      const vx = px - lk.ax;
      const vy = py - lk.ay;
      const h = vx * ux + vy * uy;
      if (h <= 0 || h >= lk.length) continue;
      const perp = Math.abs(vx * uy - vy * ux);
      const fresnelR = Math.sqrt((wavelength * h * (lk.length - h)) / lk.length);
      const threshold = Math.max(0.12, fresnelR * (widthM / 0.45));
      if (perp <= threshold) count += 1;
    } else {
      const d1 = Math.hypot(px - lk.ax, py - lk.ay);
      const d2 = Math.hypot(px - lk.bx, py - lk.by);
      const excess = d1 + d2 - lk.length;
      if (excess <= widthM) count += 1;
    }
  }
  return count;
}

export function computeGeometricCoveragePreview({
  roomLength = 5,
  roomWidth = 8,
  devices = {},
  detectedTransmitters = [],
  detectedReceivers = [],
  corridorMode = "excess",
  corridorWidthM = 0.45,
  frequencyGhz = 2.4,
  cols = 28,
  rows = 36,
}) {
  const L = Math.max(0.5, Number(roomLength) || 5);
  const W = Math.max(0.5, Number(roomWidth) || 8);
  const { txList, rxList } = classifyGeometryDevices(devices, detectedTransmitters, detectedReceivers);
  const links = buildPreviewLinks(txList, rxList);

  const gridCols = Math.max(8, Math.min(60, Math.round(cols)));
  const gridRows = Math.max(8, Math.min(60, Math.round(rows)));
  const grid = [];
  let uncoveredCells = 0;
  let singleLinkCells = 0;
  let multiLinkCells = 0;
  let sumLinks = 0;

  for (let r = 0; r < gridRows; r++) {
    const py = ((r + 0.5) / gridRows) * W;
    const rowArr = [];
    for (let c = 0; c < gridCols; c++) {
      const px = ((c + 0.5) / gridCols) * L;
      const cnt = countPointCoverage(px, py, links, {
        corridorMode,
        corridorWidthM,
        frequencyGhz,
      });
      rowArr.push(cnt);
      sumLinks += cnt;
      if (cnt === 0) uncoveredCells += 1;
      else if (cnt === 1) singleLinkCells += 1;
      else multiLinkCells += 1;
    }
    grid.push(rowArr);
  }

  const totalCells = gridCols * gridRows;
  return {
    txList,
    rxList,
    links,
    grid,
    rows: gridRows,
    cols: gridCols,
    stats: {
      linkCount: links.length,
      uncoveredPct: Number(((uncoveredCells / totalCells) * 100).toFixed(1)),
      lowDensityPct: Number(((singleLinkCells / totalCells) * 100).toFixed(1)),
      multiLinkPct: Number(((multiLinkCells / totalCells) * 100).toFixed(1)),
      meanLinks: Number((sumLinks / totalCells).toFixed(2)),
    },
  };
}

export function clampDraggedRoomCoord(
  clientX,
  clientY,
  rect,
  { canvasW, canvasH, margin, plotW, plotH, roomLength, roomWidth, snapStep = 0.05 }
) {
  if (!rect || rect.width <= 0 || rect.height <= 0 || plotW <= 0 || plotH <= 0) return null;
  const scaleX = canvasW / rect.width;
  const scaleY = canvasH / rect.height;
  const px = (clientX - rect.left) * scaleX;
  const py = (clientY - rect.top) * scaleY;
  const L = Math.max(0.5, Number(roomLength) || 5);
  const W = Math.max(0.5, Number(roomWidth) || 8);

  let x = ((px - margin.left) / plotW) * L;
  let y = (1 - (py - margin.top) / plotH) * W;

  x = Math.min(L, Math.max(0, x));
  y = Math.min(W, Math.max(0, y));

  if (snapStep > 0) {
    x = Math.min(L, Math.max(0, Math.round(x / snapStep) * snapStep));
    y = Math.min(W, Math.max(0, Math.round(y / snapStep) * snapStep));
  }
  return {
    x: Number(x.toFixed(2)),
    y: Number(y.toFixed(2)),
  };
}

export function hitTestDeviceMarker(
  clientX,
  clientY,
  rect,
  { canvasW, canvasH, margin, plotW, plotH, roomLength, roomWidth, devices = {}, hitRadiusPx = 14 }
) {
  if (!rect || rect.width <= 0 || rect.height <= 0 || plotW <= 0 || plotH <= 0) return null;
  const scaleX = canvasW / rect.width;
  const scaleY = canvasH / rect.height;
  const px = (clientX - rect.left) * scaleX;
  const py = (clientY - rect.top) * scaleY;
  const L = Math.max(0.5, Number(roomLength) || 5);
  const W = Math.max(0.5, Number(roomWidth) || 8);

  let bestId = null;
  let bestDist = hitRadiusPx;
  for (const [id, coords] of Object.entries(devices || {})) {
    if (!Array.isArray(coords) || coords.length < 2) continue;
    const mx = margin.left + (Number(coords[0]) / L) * plotW;
    const my = margin.top + (1 - Number(coords[1]) / W) * plotH;
    const dist = Math.hypot(px - mx, py - my);
    if (dist <= bestDist) {
      bestDist = dist;
      bestId = id;
    }
  }
  return bestId;
}
