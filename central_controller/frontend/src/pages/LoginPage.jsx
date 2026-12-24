import React, { useEffect, useState } from "react";
import { Eye, EyeOff, Moon, Radio, ShieldCheck, Sun } from "lucide-react";
import { apiRequest, saveAuth } from "../api/client";
import { AlertBanner } from "../components/AlertBanner";

export function LoginPage({ onAuthenticated, theme, onToggleTheme }) {
  const [setupRequired, setSetupRequired] = useState(false);
  const [loading, setLoading] = useState(true);
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    apiRequest("/api/auth/status")
      .then((res) => setSetupRequired(Boolean(res.setup_required)))
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      const endpoint = setupRequired ? "/api/auth/setup" : "/api/auth/login";
      const res = await apiRequest(endpoint, {
        method: "POST",
        body: JSON.stringify({ username: username.trim(), password }),
      });
      saveAuth(res.access_token, res.username);
      onAuthenticated(res.username);
    } catch (err) {
      setError(err.message);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      style={{
        minHeight: "100vh",
        display: "grid",
        placeItems: "center",
        padding: 20,
        position: "relative",
      }}
    >
      {onToggleTheme && (
        <button
          type="button"
          className="btn btn-sm"
          onClick={onToggleTheme}
          style={{ position: "absolute", top: 18, insetInlineEnd: 18 }}
          title="تبديل المظهر الفاتح/الداكن"
        >
          {theme === "dark" ? <Sun size={14} /> : <Moon size={14} />}
          {theme === "dark" ? "فاتح" : "داكن"}
        </button>
      )}

      <div className="card" style={{ width: "100%", maxWidth: 430, padding: 28 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 20 }}>
          <div className="brand-icon" style={{ width: 44, height: 44 }}>
            <Radio size={22} />
          </div>
          <div>
            <h2 style={{ margin: 0, fontSize: 18.5 }}>الرؤية عبر الواي فاي</h2>
            <div style={{ color: "var(--text-muted)", fontSize: 12.5 }}>
              وحدة التحكم المركزية — إدارة قياسات RSSI الموزعة
            </div>
          </div>
        </div>

        {loading ? (
          <div style={{ color: "var(--text-muted)", padding: "12px 0" }}>
            جاري التحقق من حالة الخادم...
          </div>
        ) : (
          <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            {setupRequired && (
              <div className="alert alert-info">
                <ShieldCheck size={16} style={{ flexShrink: 0, marginTop: 2 }} />
                <div>
                  <strong>الإعداد الأولي:</strong> أنشئ حساب المسؤول الأول للبدء باستخدام وحدة التحكم.
                </div>
              </div>
            )}

            <AlertBanner type="danger" onClose={() => setError("")}>
              {error}
            </AlertBanner>

            <div className="field-group">
              <label className="field-label" htmlFor="login-username">
                اسم مستخدم المسؤول
              </label>
              <input
                id="login-username"
                className="input ltr-input"
                type="text"
                dir="ltr"
                autoComplete="username"
                value={username}
                onChange={(e) => {
                  setUsername(e.target.value);
                  if (error) setError("");
                }}
                required
                minLength={3}
                autoFocus
                placeholder="admin"
              />
            </div>

            <div className="field-group">
              <label className="field-label" htmlFor="login-password">
                كلمة المرور
              </label>
              <div style={{ position: "relative" }}>
                <input
                  id="login-password"
                  className="input ltr-input"
                  type={showPassword ? "text" : "password"}
                  dir="ltr"
                  autoComplete={setupRequired ? "new-password" : "current-password"}
                  value={password}
                  onChange={(e) => {
                    setPassword(e.target.value);
                    if (error) setError("");
                  }}
                  required
                  minLength={6}
                  placeholder="••••••"
                  style={{ paddingInlineEnd: 38 }}
                />
                <button
                  type="button"
                  className="btn btn-sm btn-ghost"
                  onClick={() => setShowPassword((v) => !v)}
                  aria-label={showPassword ? "إخفاء كلمة المرور" : "إظهار كلمة المرور"}
                  title={showPassword ? "إخفاء كلمة المرور" : "إظهار كلمة المرور"}
                  style={{
                    position: "absolute",
                    top: "50%",
                    insetInlineEnd: 4,
                    transform: "translateY(-50%)",
                    padding: "4px 6px",
                  }}
                >
                  {showPassword ? <EyeOff size={15} /> : <Eye size={15} />}
                </button>
              </div>
              {setupRequired && (
                <span className="field-hint">الحد الأدنى 6 أحرف لكلمة مرور المسؤول.</span>
              )}
            </div>

            <button
              className="btn btn-primary"
              type="submit"
              disabled={submitting}
              style={{ marginTop: 4, padding: "9px 14px" }}
            >
              {submitting
                ? "جاري التحقق..."
                : setupRequired
                ? "إنشاء حساب المسؤول والدخول"
                : "تسجيل الدخول إلى وحدة التحكم"}
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
