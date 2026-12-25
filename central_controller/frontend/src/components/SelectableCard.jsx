import React from "react";

export function SelectableCard({
  active = false,
  onClick,
  children,
  className = "",
  size = "md",
  style,
  disabled = false,
}) {
  return (
    <button
      type="button"
      disabled={disabled}
      aria-pressed={active}
      onClick={onClick}
      style={style}
      className={`selectable-card ${size === "lg" ? "selectable-card-lg" : ""} ${
        active ? "active" : ""
      } ${className}`.trim()}
    >
      {children}
    </button>
  );
}
