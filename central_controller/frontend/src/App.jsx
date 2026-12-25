import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  Activity,
  Cpu,
  Database,
  HardDrive,
  LayoutDashboard,
  LogOut,
  Moon,
  Radio,
  RefreshCw,
  Shield,
  Sun,
  Wifi,
} from "lucide-react";
import { apiRequest, clearAuth, getStoredToken, getStoredUser } from "./api/client";
import { PageErrorBoundary } from "./components/PageErrorBoundary";
import { useWebSocket } from "./hooks/useWebSocket";
import { AuditPage } from "./pages/AuditPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DevicesPage } from "./pages/DevicesPage";
import { LoginPage } from "./pages/LoginPage";
import { NetworksPage } from "./pages/NetworksPage";
import { ProcessingPage } from "./pages/ProcessingPage";
import { SchemaDesignerPage } from "./pages/SchemaDesignerPage";
import { SessionsPage } from "./pages/SessionsPage";
import { StoragePage } from "./pages/StoragePage";

const NAV_ITEMS = [
  { id: "dashboard", label: "لوحة القيادة", subtitle: "نظرة عامة على حالة النظام والأجهزة والعمليات النشطة", icon: LayoutDashboard },
  { id: "devices", label: "إدارة الأجهزة", subtitle: "تهيئة ومراقبة أجهزة الاستقبال المتصلة", icon: Cpu },
  { id: "networks", label: "اكتشاف شبكات Wi-Fi", subtitle: "مسح الشبكات وربط معرفات المرسلات لكل جهاز", icon: Wifi },
  { id: "sessions", label: "جلسات التسجيل", subtitle: "إنشاء الجلسات وتشغيل التسجيل المتزامن ومراقبته", icon: Radio },
  { id: "processing", label: "المعالجة والتوطين", subtitle: "تشغيل خوارزميات الدفاتر العلمية ومراقبة مراحل التحليل والتتبع", icon: Activity },
  { id: "schemas", label: "مصمم بنية البيانات", subtitle: "تخصيص حقول القياس وصيغ التصدير وإصداراتها", icon: Database },
  { id: "storage", label: "التخزين والملفات", subtitle: "إدارة مجلد التخزين المركزي والملفات المرفوعة", icon: HardDrive },
  { id: "audit", label: "سجل الأوامر والمراجعة", subtitle: "تتبع تنفيذ الأوامر وسجل التدقيق الأمني", icon: Shield },
];

function ControllerApp({ username, theme, onToggleTheme, onLogout }) {
  const [page, setPage] = useState("dashboard");
  const [summary, setSummary] = useState(null);
  const [devices, setDevices] = useState([]);
  const [schemas, setSchemas] = useState([]);
  const [storageConfig, setStorageConfig] = useState(null);
  const [activityLog, setActivityLog] = useState([]);
  const [loadingInitial, setLoadingInitial] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [networkTargetDevice, setNetworkTargetDevice] = useState("");
  const [lastScanEvent, setLastScanEvent] = useState(null);
  const [liveProgress, setLiveProgress] = useState(null);
  const [liveUploadEvent, setLiveUploadEvent] = useState(null);
  const [lastCommandEvent, setLastCommandEvent] = useState(null);
  const [lastProcessingEvent, setLastProcessingEvent] = useState(null);

  const summaryTimerRef = useRef(null);
  const summaryInFlightRef = useRef(false);

  const scheduleSummaryRefresh = useCallback(() => {
    if (summaryTimerRef.current) return;
    summaryTimerRef.current = setTimeout(async () => {
      summaryTimerRef.current = null;
      if (summaryInFlightRef.current) return;
      summaryInFlightRef.current = true;
      try {
        const sum = await apiRequest("/api/dashboard/summary");
        setSummary(sum);
      } catch {
        // 401 handled globally
      } finally {
        summaryInFlightRef.current = false;
      }
    }, 1200);
  }, []);

  useEffect(() => {
    return () => {
      if (summaryTimerRef.current) {
        clearTimeout(summaryTimerRef.current);
      }
    };
  }, []);

  const loadAll = useCallback(async ({ manual = false } = {}) => {
    if (manual) setRefreshing(true);
    try {
      const [sum, devs, scs, st] = await Promise.all([
        apiRequest("/api/dashboard/summary"),
        apiRequest("/api/devices"),
        apiRequest("/api/schemas"),
        apiRequest("/api/storage/config"),
      ]);
      setSummary(sum);
      setDevices(devs);
      setSchemas(scs);
      setStorageConfig(st);
      if (sum?.activity_log) {
        setActivityLog(sum.activity_log);
      }
    } catch {
      // 401 handled globally
    } finally {
      setLoadingInitial(false);
      if (manual) setRefreshing(false);
    }
  }, []);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleWsEvent = useCallback(
    (msg) => {
      if (!msg?.event) return;
      if (msg.event === "snapshot") {
        if (msg.data?.devices) setDevices(msg.data.devices);
        if (msg.data?.activity) setActivityLog(msg.data.activity);
        if (typeof msg.data?.mqtt_connected === "boolean") {
          setSummary((prev) => (prev ? { ...prev, mqtt_connected: msg.data.mqtt_connected } : prev));
        }
      } else if (msg.event === "device_updated") {
        const updated = msg.data;
        setDevices((prev) => {
          const exists = prev.some((d) => d.device_id === updated.device_id);
          return exists
            ? prev.map((d) => (d.device_id === updated.device_id ? updated : d))
            : [...prev, updated];
        });
        scheduleSummaryRefresh();
      } else if (msg.event === "device_removed") {
        setDevices((prev) => prev.filter((d) => d.device_id !== msg.data?.device_id));
        scheduleSummaryRefresh();
      } else if (msg.event === "activity") {
        setActivityLog((prev) => [msg.data, ...prev].slice(0, 150));
      } else if (msg.event === "scan_results") {
        setLastScanEvent({ ...msg.data, _ts: Date.now() });
        scheduleSummaryRefresh();
      } else if (
        msg.event === "recording_progress" ||
        msg.event === "recording_updated" ||
        msg.event === "session_updated"
      ) {
        setLiveProgress({ _event: msg.event, ...msg.data, _ts: Date.now() });
        scheduleSummaryRefresh();
      } else if (msg.event === "upload_updated") {
        setLiveUploadEvent({ ...msg.data, _ts: Date.now() });
        scheduleSummaryRefresh();
      } else if (msg.event === "command_updated") {
        setLastCommandEvent({ ...msg.data, _ts: Date.now() });
        if (msg.data?.status === "failed" || msg.data?.status === "timed_out") {
          scheduleSummaryRefresh();
        }
      } else if (
        msg.event === "processing_run_updated" ||
        msg.event === "processing_stage_updated"
      ) {
        setLastProcessingEvent({ _event: msg.event, ...msg.data, _ts: Date.now() });
      }
    },
    [scheduleSummaryRefresh]
  );

  const { wsConnected, reconnectCount } = useWebSocket(handleWsEvent);
  const lastReconnectRef = useRef(reconnectCount);

  useEffect(() => {
    if (reconnectCount > 0 && reconnectCount !== lastReconnectRef.current) {
      lastReconnectRef.current = reconnectCount;
      loadAll();
    }
  }, [reconnectCount, loadAll]);

  const currentNav = NAV_ITEMS.find((n) => n.id === page);

  const navCounts = useMemo(() => {
    const onlineCount = devices.filter((d) => d.online).length;
    const recordingCount = devices.filter((d) => d.online && d.recording_status === "Recording").length;
    return {
      devices: devices.length > 0 ? `${onlineCount}/${devices.length}` : null,
      sessions: recordingCount > 0 ? `${recordingCount}` : null,
      recordingActive: recordingCount > 0,
    };
  }, [devices]);

  return (
    <div className="app-shell">
      <aside className="sidebar">
        <div className="sidebar-brand">
          <div className="brand-icon">
            <Radio size={19} />
          </div>
          <div>
            <div className="brand-title">الرؤية عبر الواي فاي</div>
            <div className="brand-sub">وحدة التحكم المركزية</div>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="التنقل الرئيسي">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const count =
              item.id === "devices"
                ? navCounts.devices
                : item.id === "sessions"
                ? navCounts.sessions
                : null;
            return (
              <button
                key={item.id}
                type="button"
                className={`nav-item ${page === item.id ? "active" : ""}`}
                onClick={() => setPage(item.id)}
                aria-current={page === item.id ? "page" : undefined}
              >
                <span className="nav-item-label">
                  <Icon size={16} />
                  <span>{item.label}</span>
                </span>
                {count && (
                  <span
                    dir="ltr"
                    className={`nav-item-count ${
                      item.id === "sessions" && navCounts.recordingActive ? "live" : ""
                    }`}
                  >
                    {count}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="sidebar-footer">
          <div className="sidebar-status-row">
            <span>البث المباشر (WS)</span>
            <span className={`badge ${wsConnected ? "badge-success" : "badge-danger"}`}>
              <span className={`status-dot ${wsConnected ? "" : "pulse"}`} aria-hidden="true" />
              {wsConnected ? "متصل" : "إعادة اتصال"}
            </span>
          </div>
          <div className="sidebar-status-row">
            <span>وسيط MQTT</span>
            <span className={`badge ${summary?.mqtt_connected ? "badge-success" : "badge-warning"}`}>
              <span className="status-dot" aria-hidden="true" />
              {summary?.mqtt_connected ? "متصل" : "غير متصل"}
            </span>
          </div>
          <div style={{ color: "var(--text-sidebar-muted)", marginTop: 2, fontSize: 11.5 }}>
            المستخدم: <strong className="mono" dir="ltr" style={{ color: "var(--text-sidebar-active)" }}>{username}</strong>
          </div>
        </div>
      </aside>

      <div className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <div>
              <h1 className="topbar-title">{currentNav?.label}</h1>
              {currentNav?.subtitle && <div className="topbar-subtitle">{currentNav.subtitle}</div>}
            </div>
          </div>
          <div className="topbar-actions">
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => loadAll({ manual: true })}
              disabled={refreshing}
              title="تحديث بيانات وحدة التحكم"
            >
              <RefreshCw size={14} className={refreshing ? "spin" : ""} />
              تحديث
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={onToggleTheme}
              title="تبديل المظهر الفاتح/الداكن"
            >
              {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
              {theme === "dark" ? "فاتح" : "داكن"}
            </button>
            <button type="button" className="btn btn-sm" onClick={onLogout}>
              <LogOut size={14} /> تسجيل الخروج
            </button>
          </div>
        </header>

        <main className="page-content">
          <PageErrorBoundary resetKey={page}>
            {page === "dashboard" && (
              <DashboardPage
                summary={summary}
                devices={devices}
                activityLog={activityLog}
                loading={loadingInitial}
                onNavigate={setPage}
                onOpenNetworks={(devId) => {
                  setNetworkTargetDevice(devId);
                  setPage("networks");
                }}
              />
            )}
            {page === "devices" && (
              <DevicesPage
                devices={devices}
                onRefresh={loadAll}
                onOpenNetworks={(devId) => {
                  setNetworkTargetDevice(devId);
                  setPage("networks");
                }}
              />
            )}
            {page === "networks" && (
              <NetworksPage
                devices={devices}
                initialDeviceId={networkTargetDevice}
                lastScanEvent={lastScanEvent}
                lastCommandEvent={lastCommandEvent}
                reconnectCount={reconnectCount}
              />
            )}
            {page === "sessions" && (
              <SessionsPage
                devices={devices}
                schemas={schemas}
                storageConfig={storageConfig}
                liveProgress={liveProgress}
                lastScanEvent={lastScanEvent}
                lastCommandEvent={lastCommandEvent}
                onRefreshAll={loadAll}
                reconnectCount={reconnectCount}
              />
            )}
            {page === "processing" && (
              <ProcessingPage
                lastProcessingEvent={lastProcessingEvent}
                liveUploadEvent={liveUploadEvent}
                reconnectCount={reconnectCount}
              />
            )}
            {page === "schemas" && <SchemaDesignerPage schemas={schemas} onRefresh={loadAll} />}
            {page === "storage" && (
              <StoragePage
                storageConfig={storageConfig}
                onRefreshStorage={loadAll}
                liveUploadEvent={liveUploadEvent}
                reconnectCount={reconnectCount}
              />
            )}
            {page === "audit" && <AuditPage lastCommandEvent={lastCommandEvent} reconnectCount={reconnectCount} />}
          </PageErrorBoundary>
        </main>
      </div>
    </div>
  );
}

export default function App() {
  const [authUser, setAuthUser] = useState(() => (getStoredToken() ? getStoredUser() || "admin" : ""));
  const [theme, setTheme] = useState(() => localStorage.getItem("vtw_theme") || "dark");

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
    localStorage.setItem("vtw_theme", theme);
  }, [theme]);

  const toggleTheme = useCallback(() => {
    setTheme((t) => (t === "dark" ? "light" : "dark"));
  }, []);

  useEffect(() => {
    const onUnauthorized = () => setAuthUser("");
    window.addEventListener("vtw:unauthorized", onUnauthorized);
    return () => window.removeEventListener("vtw:unauthorized", onUnauthorized);
  }, []);

  if (!authUser) {
    return (
      <LoginPage
        theme={theme}
        onToggleTheme={toggleTheme}
        onAuthenticated={(user) => setAuthUser(user)}
      />
    );
  }

  return (
    <ControllerApp
      username={authUser}
      theme={theme}
      onToggleTheme={toggleTheme}
      onLogout={() => {
        clearAuth();
        setAuthUser("");
      }}
    />
  );
}
