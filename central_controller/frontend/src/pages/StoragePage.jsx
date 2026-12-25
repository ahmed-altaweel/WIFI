import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowUp, Download, FileText, Folder, HardDrive, RefreshCw, Save, Search, UploadCloud } from "lucide-react";
import { apiRequest, downloadAuthorizedFile } from "../api/client";
import { AlertBanner } from "../components/AlertBanner";
import { EmptyState } from "../components/EmptyState";
import { PageToolbar } from "../components/PageToolbar";
import { StatusBadge } from "../components/StatusBadge";
import { useNotice } from "../hooks/useNotice";
import { translateBackendMessage } from "../utils/arTranslator";
import { formatBytes, formatDateTime } from "../utils/formatters";

export function StoragePage({ storageConfig, onRefreshStorage, liveUploadEvent, reconnectCount = 0 }) {
  const [uploads, setUploads] = useState([]);
  const [uploadSearch, setUploadSearch] = useState("");
  const [uploadStatusFilter, setUploadStatusFilter] = useState("all");
  const [destRoot, setDestRoot] = useState(storageConfig?.default_root || "");
  const [subdir, setSubdir] = useState("");
  const [entries, setEntries] = useState([]);
  const [savingRoot, setSavingRoot] = useState(false);
  const [loadingUploads, setLoadingUploads] = useState(false);
  const [loadingBrowse, setLoadingBrowse] = useState(false);
  const lastCompletedBrowseRef = useRef("");
  const { notice, clearNotice, showError, showSuccess } = useNotice();

  useEffect(() => {
    if (storageConfig?.default_root && !destRoot) {
      setDestRoot(storageConfig.default_root);
    }
  }, [storageConfig, destRoot]);

  const loadUploads = useCallback(
    async ({ preserveNotice = false } = {}) => {
      if (!preserveNotice) clearNotice();
      setLoadingUploads(true);
      try {
        setUploads(await apiRequest("/api/uploads"));
      } catch (err) {
        showError(err.message);
      } finally {
        setLoadingUploads(false);
      }
    },
    [clearNotice, showError]
  );

  const browse = useCallback(
    async (targetDir = "", { preserveNotice = false } = {}) => {
      if (!preserveNotice) clearNotice();
      setLoadingBrowse(true);
      try {
        const res = await apiRequest(`/api/storage/browse?subdir=${encodeURIComponent(targetDir || "")}`);
        setSubdir(res.subdir || "");
        setEntries(res.entries || []);
      } catch (err) {
        showError(err.message);
      } finally {
        setLoadingBrowse(false);
      }
    },
    [clearNotice, showError]
  );

  useEffect(() => {
    loadUploads({ preserveNotice: true });
    browse("", { preserveNotice: true });
  }, [loadUploads, browse]);

  const lastReconnectRef = useRef(reconnectCount);
  useEffect(() => {
    if (reconnectCount > 0 && reconnectCount !== lastReconnectRef.current) {
      lastReconnectRef.current = reconnectCount;
      loadUploads({ preserveNotice: true });
      browse(subdir, { preserveNotice: true });
    }
  }, [reconnectCount, loadUploads, browse, subdir]);

  useEffect(() => {
    if (!liveUploadEvent) return;
    const { _ts, ...patch } = liveUploadEvent;
    if (patch.upload_id) {
      setUploads((prev) => {
        const idx = prev.findIndex((u) => u.upload_id === patch.upload_id);
        if (idx === -1) return [patch, ...prev];
        const next = [...prev];
        next[idx] = { ...next[idx], ...patch };
        return next;
      });
    } else {
      loadUploads({ preserveNotice: true });
    }
    if (patch.status === "Completed") {
      const doneKey = `${patch.upload_id || ""}::${_ts || ""}`;
      if (lastCompletedBrowseRef.current !== doneKey) {
        lastCompletedBrowseRef.current = doneKey;
        browse(subdir, { preserveNotice: true });
      }
    }
  }, [liveUploadEvent, loadUploads, browse, subdir]);

  const handleSaveRoot = async (e) => {
    e.preventDefault();
    clearNotice();
    setSavingRoot(true);
    try {
      await apiRequest("/api/storage/config", {
        method: "PUT",
        body: JSON.stringify({ destination_root: destRoot }),
      });
      showSuccess("تم تحديث مجلد التخزين المركزي الافتراضي.");
      onRefreshStorage();
      browse("", { preserveNotice: true });
    } catch (err) {
      showError(err.message);
    } finally {
      setSavingRoot(false);
    }
  };

  const handleDownload = async (url, filename) => {
    clearNotice();
    try {
      await downloadAuthorizedFile(url, filename);
    } catch (err) {
      showError(err.message);
    }
  };

  const goUp = () => {
    if (!subdir) return;
    const parts = subdir.split("/").filter(Boolean);
    parts.pop();
    browse(parts.join("/"));
  };

  const breadcrumbs = useMemo(() => {
    const parts = subdir ? subdir.split("/").filter(Boolean) : [];
    return parts.map((name, i) => ({
      name,
      path: parts.slice(0, i + 1).join("/"),
    }));
  }, [subdir]);

  const filteredUploads = useMemo(() => {
    const q = uploadSearch.trim().toLowerCase();
    return uploads.filter((u) => {
      if (uploadStatusFilter !== "all" && u.status !== uploadStatusFilter) return false;
      if (!q) return true;
      return (
        u.filename.toLowerCase().includes(q) ||
        u.session_id.toLowerCase().includes(q) ||
        u.device_id.toLowerCase().includes(q)
      );
    });
  }, [uploads, uploadSearch, uploadStatusFilter]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card">
        <div className="card-header">
          <div>
            <h3 className="card-title">
              <HardDrive size={16} /> التخزين المركزي
            </h3>
            <div className="card-subtitle">تحديد مسار حفظ ملفات القياسات المرفوعة ضمن المسارات المسموح بها</div>
          </div>
        </div>
        <AlertBanner notice={notice} onClose={clearNotice} style={{ marginBottom: 12 }} />

        <form onSubmit={handleSaveRoot} style={{ display: "flex", gap: 10, alignItems: "flex-end", flexWrap: "wrap" }}>
          <div className="field-group" style={{ flex: 1, minWidth: 260 }}>
            <label className="field-label" htmlFor="storage-root-input">مجلد الوجهة المركزي النشط</label>
            <input
              id="storage-root-input"
              className="input mono"
              dir="ltr"
              value={destRoot}
              onChange={(e) => setDestRoot(e.target.value)}
              required
            />
          </div>
          <button type="submit" className="btn btn-primary" disabled={savingRoot}>
            <Save size={14} /> {savingRoot ? "جاري الحفظ..." : "تحديث الوجهة"}
          </button>
        </form>
      </div>

      <div className="card">
        <div className="card-header">
          <div>
            <h3 className="card-title">
              <UploadCloud size={16} /> الملفات المرفوعة ({uploads.length})
            </h3>
            <div className="card-subtitle">تتبع حالة رفع الملفات من أجهزة الاستقبال والتحقق من SHA-256</div>
          </div>
          <button type="button" className="btn btn-sm" disabled={loadingUploads} onClick={() => loadUploads()}>
            <RefreshCw size={13} className={loadingUploads ? "spin" : ""} /> تحديث
          </button>
        </div>

        {uploads.length > 0 && (
          <PageToolbar
            search={uploadSearch}
            onSearchChange={setUploadSearch}
            searchPlaceholder="بحث باسم الملف، الجلسة، أو الجهاز..."
            searchLabel="البحث في الملفات المرفوعة"
          >
            <div className="pill-tabs">
              {[
                { id: "all", label: "الكل" },
                { id: "Completed", label: "مكتمل" },
                { id: "Uploading", label: "جاري الرفع" },
                { id: "Failed", label: "فشل" },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  className={`pill-tab ${uploadStatusFilter === tab.id ? "active" : ""}`}
                  aria-pressed={uploadStatusFilter === tab.id}
                  onClick={() => setUploadStatusFilter(tab.id)}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          </PageToolbar>
        )}

        {uploads.length === 0 ? (
          <EmptyState
            compact
            icon={UploadCloud}
            title="لا توجد ملفات تسجيل مرفوعة بعد"
            description="بعد إيقاف أي جلسة تسجيل، سيقوم جهاز الاستقبال برفع الملفات تلقائياً والتحقق من بصمتها."
          />
        ) : filteredUploads.length === 0 ? (
          <EmptyState compact icon={Search} title="لا توجد ملفات تطابق البحث" />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>اسم الملف</th>
                  <th>الجلسة</th>
                  <th>جهاز الاستقبال</th>
                  <th>الصيغة</th>
                  <th>التقدم والحجم</th>
                  <th>SHA-256</th>
                  <th>الحالة</th>
                  <th>تنزيل</th>
                </tr>
              </thead>
              <tbody>
                {filteredUploads.map((u) => {
                  const pct = u.total_bytes > 0 ? Math.min(100, Math.round((u.uploaded_bytes / u.total_bytes) * 100)) : 100;
                  const fillCls =
                    u.status === "Completed" ? "success" : u.status === "Failed" ? "danger" : "";
                  return (
                    <tr key={u.upload_id}>
                      <td className="mono" dir="ltr">{u.filename}</td>
                      <td className="mono" dir="ltr">{u.session_id}</td>
                      <td className="mono" dir="ltr">{u.device_id}</td>
                      <td className="mono" dir="ltr">{u.format}</td>
                      <td style={{ minWidth: 165 }}>
                        <div className="mono" dir="ltr" style={{ fontSize: 11.5, marginBottom: 4 }}>
                          {pct}% ({formatBytes(u.uploaded_bytes)} / {formatBytes(u.total_bytes)})
                        </div>
                        <div className="progress-track">
                          <div className={`progress-fill ${fillCls}`} style={{ width: `${pct}%` }} />
                        </div>
                      </td>
                      <td className="mono" dir="ltr" title={u.actual_checksum || u.expected_checksum}>
                        {(u.actual_checksum || u.expected_checksum).slice(0, 12)}...
                      </td>
                      <td>
                        <StatusBadge status={u.status} />
                        {u.error_message && (
                          <div style={{ color: "var(--danger)", fontSize: 11, marginTop: 3 }}>
                            {translateBackendMessage(u.error_message)}
                          </div>
                        )}
                      </td>
                      <td>
                        {u.status === "Completed" && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            onClick={() => handleDownload(`/api/storage/download/${u.upload_id}`, u.filename)}
                          >
                            <Download size={13} /> تنزيل
                          </button>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card">
        <div className="card-header">
          <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
            <h3 className="card-title">متصفح الملفات</h3>
            <div style={{ display: "flex", alignItems: "center", gap: 4, fontSize: 12, flexWrap: "wrap" }} dir="ltr">
              <button
                type="button"
                className="btn btn-sm btn-ghost mono"
                style={{ padding: "2px 6px" }}
                onClick={() => browse("")}
              >
                /root
              </button>
              {breadcrumbs.map((bc) => (
                <React.Fragment key={bc.path}>
                  <span style={{ color: "var(--text-muted)" }}>/</span>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost mono"
                    style={{ padding: "2px 6px" }}
                    onClick={() => browse(bc.path)}
                  >
                    {bc.name}
                  </button>
                </React.Fragment>
              ))}
            </div>
          </div>
          <div className="row-actions">
            {subdir && (
              <button type="button" className="btn btn-sm" onClick={goUp}>
                <ArrowUp size={13} /> للأعلى
              </button>
            )}
            <button type="button" className="btn btn-sm" disabled={loadingBrowse} onClick={() => browse(subdir)}>
              <RefreshCw size={13} className={loadingBrowse ? "spin" : ""} /> تحديث
            </button>
          </div>
        </div>

        {entries.length === 0 ? (
          <EmptyState compact icon={Folder} title="المجلد فارغ" description="لا توجد ملفات أو مجلدات في هذا المسار." />
        ) : (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th>الاسم</th>
                  <th>النوع</th>
                  <th>الحجم</th>
                  <th>تاريخ التعديل</th>
                  <th>إجراء</th>
                </tr>
              </thead>
              <tbody>
                {entries.map((item) => (
                  <tr key={item.relative_path}>
                    <td>
                      <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
                        {item.is_dir ? (
                          <Folder size={15} color="var(--warning)" />
                        ) : (
                          <FileText size={15} color="var(--accent)" />
                        )}
                        {item.is_dir ? (
                          <button
                            type="button"
                            className="btn btn-sm btn-ghost mono"
                            dir="ltr"
                            style={{ padding: 0, fontWeight: 600 }}
                            onClick={() => browse(item.relative_path)}
                          >
                            {item.name}
                          </button>
                        ) : (
                          <span className="mono" dir="ltr">{item.name}</span>
                        )}
                      </div>
                    </td>
                    <td>{item.is_dir ? "مجلد" : "ملف بيانات"}</td>
                    <td className="mono" dir="ltr">{item.is_dir ? "—" : formatBytes(item.size_bytes)}</td>
                    <td className="mono" dir="ltr" style={{ fontSize: 11.5 }}>{formatDateTime(item.modified_at)}</td>
                    <td>
                      {!item.is_dir && (
                        <button
                          type="button"
                          className="btn btn-sm"
                          onClick={() =>
                            handleDownload(
                              `/api/storage/download-path?path=${encodeURIComponent(item.relative_path)}`,
                              item.name
                            )
                          }
                        >
                          <Download size={13} /> تنزيل
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
