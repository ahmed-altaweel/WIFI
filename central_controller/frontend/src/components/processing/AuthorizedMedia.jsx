import React, { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { downloadAuthorizedFile, fetchAuthorizedBlobUrl } from "../../api/client";
import { translateBackendMessage } from "../../utils/arTranslator";
import { LoadingState } from "../LoadingState";

export function AuthorizedMedia({ runId, relPath, title }) {
  const [blobUrl, setBlobUrl] = useState("");
  const [error, setError] = useState("");
  const [downloading, setDownloading] = useState(false);

  useEffect(() => {
    if (!runId || !relPath) return;
    let active = true;
    let created = "";
    setBlobUrl("");
    setError("");
    const url = `/api/processing/runs/${encodeURIComponent(runId)}/media/${relPath}`;
    fetchAuthorizedBlobUrl(url)
      .then((u) => {
        created = u;
        if (active) {
          setBlobUrl(u);
          setError("");
        } else {
          URL.revokeObjectURL(u);
        }
      })
      .catch((err) => {
        if (active) setError(err?.message || "تعذّر تحميل الرسم.");
      });
    return () => {
      active = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [runId, relPath]);

  const handleDownload = async () => {
    setError("");
    setDownloading(true);
    try {
      await downloadAuthorizedFile(
        `/api/processing/runs/${encodeURIComponent(runId)}/media/${relPath}`,
        relPath.split("/").pop()
      );
    } catch (err) {
      setError(err?.message || "تعذّر تنزيل الملف.");
    } finally {
      setDownloading(false);
    }
  };

  if (!relPath) return null;

  return (
    <div className="section-block" style={{ gap: 8 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <span style={{ fontWeight: 600, fontSize: 12.5 }}>{title || relPath}</span>
        <button
          type="button"
          className="btn btn-sm"
          disabled={downloading}
          onClick={handleDownload}
        >
          <Download size={12} /> {downloading ? "جاري التنزيل..." : "تنزيل"}
        </button>
      </div>
      {error && <div className="field-hint" style={{ color: "var(--danger)" }}>{translateBackendMessage(error)}</div>}
      {blobUrl ? (
        <img
          src={blobUrl}
          alt={title || relPath}
          style={{ width: "100%", height: "auto", borderRadius: 8, border: "1px solid var(--border-color)", background: "var(--bg-surface)" }}
        />
      ) : (
        !error && <LoadingState compact label="جاري تحميل الرسم..." />
      )}
    </div>
  );
}
