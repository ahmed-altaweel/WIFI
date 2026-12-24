import React from "react";
import { AlertTriangle, RotateCcw } from "lucide-react";

export class PageErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
    this.handleRetry = this.handleRetry.bind(this);
  }

  static getDerivedStateFromError(error) {
    return { error: error || new Error("خطأ غير متوقع") };
  }

  componentDidCatch(error, info) {
    console.error("PageErrorBoundary caught render error:", error, info);
  }

  componentDidUpdate(prevProps) {
    if (this.state.error && prevProps.resetKey !== this.props.resetKey) {
      this.setState({ error: null });
    }
  }

  handleRetry() {
    this.setState({ error: null });
    if (typeof this.props.onRetry === "function") {
      this.props.onRetry();
    }
  }

  render() {
    if (this.state.error) {
      const msg = this.state.error?.message || String(this.state.error);
      return (
        <div className="card" role="alert" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <AlertTriangle size={20} style={{ color: "var(--danger)", flexShrink: 0 }} />
            <div>
              <h3 className="card-title">تعذّر عرض هذه الصفحة بسبب خطأ غير متوقع</h3>
              <div className="card-subtitle">يمكنك إعادة المحاولة أو الانتقال إلى صفحة أخرى من القائمة الجانبية.</div>
            </div>
          </div>
          {msg && (
            <div className="alert alert-danger mono" dir="ltr" style={{ fontSize: 12 }}>
              {msg}
            </div>
          )}
          <div>
            <button type="button" className="btn btn-primary btn-sm" onClick={this.handleRetry}>
              <RotateCcw size={14} /> إعادة المحاولة
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
