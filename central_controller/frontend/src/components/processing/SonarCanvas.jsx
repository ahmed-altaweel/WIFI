import React, { useEffect, useRef, useState } from "react";
import { Pause, Play, RotateCcw } from "lucide-react";
import { translateMethodName } from "../../utils/arTranslator";

function readSonarTokens() {
  const defaults = {
    monoFont: '"JetBrains Mono", Consolas, monospace',
    bg: "#030805",
    ring: "#1f6f3f",
    accent: "#3ddc84",
    sweep: "#9dffc3",
    deviceLabel: "#5eead4",
  };
  if (typeof document === "undefined" || typeof getComputedStyle !== "function") {
    return defaults;
  }
  const cs = getComputedStyle(document.documentElement);
  const pick = (varName, fallback) => cs.getPropertyValue(varName).trim() || fallback;
  return {
    monoFont: pick("--font-mono", defaults.monoFont),
    bg: pick("--sonar-bg", defaults.bg),
    ring: pick("--sonar-ring", defaults.ring),
    accent: pick("--sonar-accent", defaults.accent),
    sweep: pick("--sonar-sweep", defaults.sweep),
    deviceLabel: pick("--sonar-device-label", defaults.deviceLabel),
  };
}

export function SonarCanvas({ sonarData, methodName = "Original" }) {
  const method = sonarData?.methods?.[methodName];
  const frames = method?.frames || [];
  const rMax = sonarData?.r_max_m || 5.0;
  const trail = sonarData?.sonar_trail ?? 6;
  const devicesPolar = sonarData?.devices_polar || {};

  const [frameIdx, setFrameIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [renderTick, setRenderTick] = useState(0);
  const canvasRef = useRef(null);

  useEffect(() => {
    let active = true;
    let observer = null;
    if (typeof MutationObserver !== "undefined" && typeof document !== "undefined" && document.documentElement) {
      observer = new MutationObserver(() => {
        if (active) setRenderTick((t) => t + 1);
      });
      observer.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ["data-theme"],
      });
    }
    if (typeof document !== "undefined" && document.fonts?.ready?.then) {
      document.fonts.ready.then(() => {
        if (active) setRenderTick((t) => t + 1);
      });
    }
    return () => {
      active = false;
      observer?.disconnect();
    };
  }, []);

  useEffect(() => {
    setFrameIdx(0);
    setPlaying(false);
  }, [methodName, frames.length]);

  useEffect(() => {
    if (!playing || frames.length <= 1) return;
    const timer = setInterval(() => {
      setFrameIdx((idx) => (idx + 1 >= frames.length ? 0 : idx + 1));
    }, 220);
    return () => clearInterval(timer);
  }, [playing, frames.length]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    const size = canvas.width;
    const cx = size / 2;
    const cy = size / 2;
    const maxRpx = size * 0.41;
    const tok = readSonarTokens();

    ctx.fillStyle = tok.bg;
    ctx.fillRect(0, 0, size, size);

    // Range rings
    ctx.strokeStyle = tok.ring;
    ctx.lineWidth = 1;
    const stepR = Math.max(1, Math.floor(rMax / 5));
    for (let r = stepR; r <= rMax + 0.01; r += stepR) {
      const rp = (r / rMax) * maxRpx;
      ctx.beginPath();
      ctx.arc(cx, cy, rp, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = tok.accent;
      ctx.font = `10px ${tok.monoFont}`;
      ctx.fillText(`${r.toFixed(0)}m`, cx + rp * 0.707 + 4, cy + rp * 0.707);
    }

    // Outer circle & crosshairs (North = 0 deg top, clockwise)
    ctx.strokeStyle = tok.accent;
    ctx.lineWidth = 1.6;
    ctx.beginPath();
    ctx.arc(cx, cy, maxRpx, 0, Math.PI * 2);
    ctx.stroke();

    ctx.strokeStyle = "rgba(61, 220, 132, 0.25)";
    ctx.lineWidth = 1;
    for (let deg = 0; deg < 360; deg += 45) {
      const rad = ((deg - 90) * Math.PI) / 180;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + maxRpx * Math.cos(rad), cy + maxRpx * Math.sin(rad));
      ctx.stroke();
    }

    // Devices
    Object.entries(devicesPolar).forEach(([name, info]) => {
      const rad = ((info.theta_deg - 90) * Math.PI) / 180;
      const rp = (info.r_m / rMax) * maxRpx;
      const px = cx + rp * Math.cos(rad);
      const py = cy + rp * Math.sin(rad);
      ctx.fillStyle = "rgba(42, 143, 85, 0.75)";
      if (info.type === "TX") {
        ctx.beginPath();
        ctx.moveTo(px, py - 5);
        ctx.lineTo(px + 5, py + 4);
        ctx.lineTo(px - 5, py + 4);
        ctx.closePath();
        ctx.fill();
      } else {
        ctx.fillRect(px - 4, py - 4, 8, 8);
      }
      ctx.fillStyle = tok.deviceLabel;
      ctx.font = `9.5px ${tok.monoFont}`;
      ctx.fillText(name, px + 6, py + 3);
    });

    const cur = frames[frameIdx];
    if (cur) {
      // Sweep wedge
      for (let i = 0; i < 16; i++) {
        const deg = cur.sweep_deg - i * 2.8;
        const rad = ((deg - 90) * Math.PI) / 180;
        ctx.strokeStyle = `rgba(61, 220, 132, ${0.32 * (1 - i / 16)})`;
        ctx.lineWidth = 3;
        ctx.beginPath();
        ctx.moveTo(cx, cy);
        ctx.lineTo(cx + maxRpx * Math.cos(rad), cy + maxRpx * Math.sin(rad));
        ctx.stroke();
      }
      const leadRad = ((cur.sweep_deg - 90) * Math.PI) / 180;
      ctx.strokeStyle = tok.sweep;
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(cx, cy);
      ctx.lineTo(cx + maxRpx * Math.cos(leadRad), cy + maxRpx * Math.sin(leadRad));
      ctx.stroke();

      // Fading detections
      for (let age = trail; age >= 0; age--) {
        const j = frameIdx - age;
        if (j < 0 || !frames[j]) continue;
        // Do not bleed EMPTY points into PERSON across period boundary if separated
        const fade = 1 - age / (trail + 1);
        for (const p of frames[j].points || []) {
          const rad = ((p.theta_deg - 90) * Math.PI) / 180;
          const rp = (p.r_m / rMax) * maxRpx;
          const px = cx + rp * Math.cos(rad);
          const py = cy + rp * Math.sin(rad);
          ctx.fillStyle = `rgba(186, 255, 208, ${0.9 * fade})`;
          ctx.strokeStyle = tok.accent;
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.arc(px, py, 4 + Math.min(5, p.score * 4), 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
      }

      ctx.fillStyle = tok.accent;
      ctx.font = `bold 12px ${tok.monoFont}`;
      ctx.textAlign = "center";
      ctx.fillText(`${cur.time_label} · ${cur.period}`, cx, 20);
    }
  }, [frames, frameIdx, rMax, trail, devicesPolar, renderTick]);

  if (!frames.length) {
    return (
      <div className="field-hint">
        لا توجد مصادر ضمن مجال عرض السونار لطريقة {translateMethodName(methodName)}.
      </div>
    );
  }

  return (
    <div className="viz-stage">
      <div className="viz-stage-header">
        <span className="viz-stage-title">العرض القطبي الهندسي — {translateMethodName(methodName)}</span>
        <span className="mono field-hint" dir="ltr">
          r_max={rMax}m · {frames[frameIdx]?.time_label || ""}
        </span>
      </div>
      <canvas
        ref={canvasRef}
        width={420}
        height={420}
        className="viz-canvas-sonar"
      />
      <div className="viz-controls" style={{ maxWidth: 460 }}>
        <button type="button" className="btn btn-sm btn-primary" onClick={() => setPlaying((p) => !p)}>
          {playing ? <Pause size={13} /> : <Play size={13} />}
          {playing ? "إيقاف" : "تشغيل"}
        </button>
        <button
          type="button"
          className="btn btn-sm"
          aria-label="العودة إلى الإطار الأول"
          title="العودة إلى الإطار الأول"
          onClick={() => {
            setPlaying(false);
            setFrameIdx(0);
          }}
        >
          <RotateCcw size={13} />
        </button>
        <input
          type="range"
          aria-label="مؤشر إطار السونار"
          min={0}
          max={Math.max(0, frames.length - 1)}
          value={frameIdx}
          onChange={(e) => {
            setPlaying(false);
            setFrameIdx(Number(e.target.value));
          }}
          style={{ flex: 1 }}
        />
        <span className="mono field-hint" dir="ltr">
          {frameIdx + 1}/{frames.length}
        </span>
      </div>
      {sonarData?.note && (
        <div className="field-hint" style={{ textAlign: "center" }}>
          {sonarData.note}
        </div>
      )}
    </div>
  );
}
