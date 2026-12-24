import React, { useEffect, useRef, useState } from "react";
import { Pause, Play, RotateCcw } from "lucide-react";

export function SonarCanvas({ sonarData, methodName = "Original" }) {
  const method = sonarData?.methods?.[methodName];
  const frames = method?.frames || [];
  const rMax = sonarData?.r_max_m || 5.0;
  const trail = sonarData?.sonar_trail ?? 6;
  const devicesPolar = sonarData?.devices_polar || {};

  const [frameIdx, setFrameIdx] = useState(0);
  const [playing, setPlaying] = useState(false);
  const canvasRef = useRef(null);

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

    ctx.fillStyle = "#030704";
    ctx.fillRect(0, 0, size, size);

    // Range rings
    ctx.strokeStyle = "#1f6f3f";
    ctx.lineWidth = 1;
    const stepR = Math.max(1, Math.floor(rMax / 5));
    for (let r = stepR; r <= rMax + 0.01; r += stepR) {
      const rp = (r / rMax) * maxRpx;
      ctx.beginPath();
      ctx.arc(cx, cy, rp, 0, Math.PI * 2);
      ctx.stroke();
      ctx.fillStyle = "#3ddc84";
      ctx.font = "10px monospace";
      ctx.fillText(`${r.toFixed(0)}m`, cx + rp * 0.707 + 4, cy + rp * 0.707);
    }

    // Outer circle & crosshairs (North = 0 deg top, clockwise)
    ctx.strokeStyle = "#3ddc84";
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
      ctx.fillStyle = "#5eead4";
      ctx.font = "9px monospace";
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
      ctx.strokeStyle = "#9dffc3";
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
          ctx.strokeStyle = "#3ddc84";
          ctx.lineWidth = 1.4;
          ctx.beginPath();
          ctx.arc(px, py, 4 + Math.min(5, p.score * 4), 0, Math.PI * 2);
          ctx.fill();
          ctx.stroke();
        }
      }

      ctx.fillStyle = "#3ddc84";
      ctx.font = "bold 12px monospace";
      ctx.textAlign = "center";
      ctx.fillText(`${cur.time_label} · ${cur.period}`, cx, 20);
    }
  }, [frames, frameIdx, rMax, trail, devicesPolar]);

  if (!frames.length) {
    return <div className="field-hint">لا توجد مصادر ضمن مجال عرض السونار لطريقة {methodName}.</div>;
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 10, alignItems: "center" }}>
      <canvas
        ref={canvasRef}
        width={420}
        height={420}
        style={{ maxWidth: "100%", height: "auto", borderRadius: "50%", border: "2px solid #1f6f3f" }}
      />
      <div style={{ display: "flex", alignItems: "center", gap: 8, width: "100%", maxWidth: 460 }}>
        <button type="button" className="btn btn-sm btn-primary" onClick={() => setPlaying((p) => !p)}>
          {playing ? <Pause size={13} /> : <Play size={13} />}
          {playing ? "إيقاف" : "تشغيل"}
        </button>
        <button type="button" className="btn btn-sm" onClick={() => { setPlaying(false); setFrameIdx(0); }}>
          <RotateCcw size={13} />
        </button>
        <input
          type="range"
          min={0}
          max={Math.max(0, frames.length - 1)}
          value={frameIdx}
          onChange={(e) => {
            setPlaying(false);
            setFrameIdx(Number(e.target.value));
          }}
          style={{ flex: 1 }}
        />
        <span className="mono field-hint">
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
