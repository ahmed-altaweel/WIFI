import React, { useMemo } from "react";
import { ArrowLeft, CheckCircle2, Circle, Clock } from "lucide-react";
import { evaluateJourneyStages } from "./journeyState";

function resolveCurrentStageId(currentPage, navigationContext) {
  if (currentPage === "devices") return "devices";
  if (currentPage === "networks") return "networks";
  if (currentPage === "sessions") return "sessions";
  if (currentPage === "processing") {
    if (navigationContext?.subTab === "results") return "results";
    if (navigationContext?.section === "geometry") return "geometry";
    return "processing";
  }
  return "";
}

export function GuidedJourneyBar({
  currentPage,
  navigationContext = null,
  devices = [],
  summary = null,
  sessions = [],
  experiments = [],
  runs = [],
  configs = [],
  roomProfiles = [],
  processingSnapshot = null,
  onNavigateTarget,
}) {
  const journey = useMemo(
    () =>
      evaluateJourneyStages({
        devices,
        summary,
        sessions,
        experiments,
        runs,
        configs,
        roomProfiles,
        processingSnapshot,
      }),
    [devices, summary, sessions, experiments, runs, configs, roomProfiles, processingSnapshot]
  );

  const activeStageId = resolveCurrentStageId(currentPage, navigationContext);
  const { stages, completeCount, totalCount, allComplete, missingStages, nextStage } = journey;

  return (
    <section className="journey-bar" aria-label="شريط مسار العمل الإرشادي">
      <div className="journey-bar-top">
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <span style={{ fontWeight: 700, fontSize: 12.5, color: "var(--text-primary)" }}>
            مسار العمل
          </span>
          <span className={`badge ${allComplete ? "badge-success" : "badge-info"}`}>
            {completeCount}/{totalCount} مكتمل
          </span>
          <span style={{ fontSize: 12, color: "var(--text-secondary)" }}>
            {allComplete
              ? "جميع الخطوات جاهزة — يمكنك استعراض نتائج التوطين والتقارير."
              : `ينقص: ${missingStages.map((s) => `${s.label} (${s.hint})`).slice(0, 2).join(" · ")}${
                  missingStages.length > 2 ? ` +${missingStages.length - 2}` : ""
                }`}
          </span>
        </div>

        {nextStage && (
          <button
            type="button"
            className="btn btn-sm btn-primary"
            onClick={() => onNavigateTarget?.(nextStage.target, nextStage)}
          >
            <span>
              {allComplete ? nextStage.ctaLabel : `الخطوة التالية: ${nextStage.label}`}
            </span>
            <ArrowLeft size={13} />
          </button>
        )}
      </div>

      <div className="journey-steps" role="navigation" aria-label="مراحل التجربة الست">
        {stages.map((st, idx) => {
          const isActive = activeStageId === st.id;
          const Icon =
            st.status === "complete" ? CheckCircle2 : st.status === "partial" ? Clock : Circle;
          return (
            <React.Fragment key={st.id}>
              {idx > 0 && (
                <span className="journey-arrow" aria-hidden="true">
                  ←
                </span>
              )}
              <button
                type="button"
                className={`journey-step ${st.status} ${isActive ? "active" : ""}`.trim()}
                onClick={() => onNavigateTarget?.(st.target, st)}
                aria-current={isActive ? "step" : undefined}
                title={`${st.label}: ${st.hint}`}
              >
                <Icon size={13} />
                <span>{st.label}</span>
                <span style={{ fontSize: 11, opacity: 0.85 }}>· {st.hint}</span>
              </button>
            </React.Fragment>
          );
        })}
      </div>
    </section>
  );
}
