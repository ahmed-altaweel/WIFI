import React, { useEffect, useState } from "react";
import { Download } from "lucide-react";
import { downloadAuthorizedFile, fetchAuthorizedBlobUrl } from "../../api/client";

export function AuthorizedMedia({ runId, relPath, title }) {
  const [blobUrl, setBlobUrl] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    if (!runId || !relPath) return;
    let active = true;
    let created = "";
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
        if (active) setError(err.message);
      });
    return () => {
      active = false;
      if (created) URL.revokeObjectURL(created);
    };
  }, [runId, relPath]);

  if (!relPath) return null;

  return (
    <div className="section-block" style={{ gap: 8 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8 }}>
        <span style={{ fontWeight: 600, fontSize: 12.5 }}>{title || relPath}</span>
        <button
          type="button"
          className="btn btn-sm"
          onClick={() =>
            downloadAuthorizedFile(
              `/api/processing/runs/${encodeURIComponent(runId)}/media/${relPath}`,
              relPath.split("/").pop()
            )
          }
        >
          <Download size={12} /> تنزيل
        </button>
      </div>
      {error && <div className="field-hint" style={{ color: "var(--danger)" }}>{error}</div>}
      {blobUrl ? (
        <img
          src={blobUrl}
          alt={title || relPath}
          style={{ width: "100%", height: "auto", borderRadius: 8, border: "1px solid var(--border-color)", background: "#fff" }}
        />
      ) : (
        !error && <div className="field-hint">جاري تحميل الرسم...</div>
      )}
    </div>
  );
}
