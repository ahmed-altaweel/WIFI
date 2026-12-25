import React from "react";
import { Search, X } from "lucide-react";

export function PageToolbar({
  search = "",
  onSearchChange,
  searchPlaceholder = "بحث...",
  searchLabel = "بحث",
  children,
  actions,
  className = "",
}) {
  return (
    <div className={`toolbar ${className}`.trim()} role="region" aria-label={searchLabel}>
      {onSearchChange && (
        <div className="search-box">
          <Search size={14} className="search-box-icon" aria-hidden="true" />
          <input
            type="search"
            className="input"
            placeholder={searchPlaceholder}
            aria-label={searchLabel}
            value={search}
            onChange={(e) => onSearchChange(e.target.value)}
          />
          {search && (
            <button
              type="button"
              className="search-clear-btn"
              onClick={() => onSearchChange("")}
              aria-label="مسح البحث"
              title="مسح البحث"
            >
              <X size={13} />
            </button>
          )}
        </div>
      )}
      {children && <div className="toolbar-filters">{children}</div>}
      {actions && <div className="toolbar-actions">{actions}</div>}
    </div>
  );
}
