import React, { useMemo, useState } from "react";
import { ChevronLeft, ChevronRight, Search } from "lucide-react";
import { formatEngineeringColumnHeader, translateColumnHeader } from "../../utils/arTranslator";

function formatCell(val) {
  if (val === null || val === undefined) return "—";
  if (typeof val === "boolean") return val ? "نعم" : "لا";
  if (typeof val === "number") {
    if (Number.isInteger(val)) return String(val);
    return Number.isFinite(val) ? val.toFixed(4).replace(/\.?0+$/, "") : "—";
  }
  if (Array.isArray(val)) return val.join(", ");
  if (typeof val === "object") return JSON.stringify(val);
  return String(val);
}

export function DataTable({ data, title, pageSize = 15, searchable = true, maxHeight = 360 }) {
  const [page, setPage] = useState(0);
  const [query, setQuery] = useState("");

  const columns = data?.columns || [];
  const rawRows = data?.rows || [];
  const totalRows = data?.total_rows ?? rawRows.length;

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return rawRows;
    return rawRows.filter((row) =>
      columns.some((col) => String(row[col] ?? "").toLowerCase().includes(q))
    );
  }, [rawRows, columns, query]);

  const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
  const safePage = Math.min(page, totalPages - 1);
  const visible = filtered.slice(safePage * pageSize, (safePage + 1) * pageSize);

  if (!columns.length) {
    return (
      <div className="field-hint" style={{ padding: "8px 0" }}>
        {title ? `${title}: ` : ""}لا توجد صفوف للعرض.
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
      {(title || searchable) && (
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
          <div style={{ fontWeight: 600, fontSize: 13 }}>
            {title} <span className="field-hint">({filtered.length}{totalRows > rawRows.length ? ` من أصل ${totalRows}` : ""})</span>
          </div>
          {searchable && rawRows.length > 5 && (
            <div className="search-box" style={{ maxWidth: 240, minWidth: 160 }}>
              <Search size={13} className="search-box-icon" />
              <input
                type="search"
                aria-label="تصفية الجدول"
                className="input"
                style={{ paddingBlock: 4, fontSize: 12 }}
                placeholder="تصفية الجدول..."
                value={query}
                onChange={(e) => {
                  setQuery(e.target.value);
                  setPage(0);
                }}
              />
            </div>
          )}
        </div>
      )}
      <div className="table-wrap" style={{ maxHeight, overflow: "auto" }}>
        <table>
          <thead>
            <tr>
              {columns.map((c) => {
                const label = formatEngineeringColumnHeader(c);
                const arLabel = translateColumnHeader(c);
                const tip = arLabel && arLabel !== c ? `${c} — ${arLabel}` : c;
                return (
                  <th
                    key={c}
                    dir="ltr"
                    title={tip}
                    style={{ fontSize: 11.5 }}
                  >
                    {label}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {visible.map((row, idx) => (
              <tr key={idx}>
                {columns.map((c) => (
                  <td key={c} className="mono" dir="ltr" style={{ fontSize: 12, whiteSpace: "nowrap" }}>
                    {formatCell(row[c])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {totalPages > 1 && (
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", fontSize: 12 }}>
          <span className="field-hint">
            صفحة {safePage + 1} من {totalPages}
          </span>
          <div style={{ display: "flex", gap: 6 }}>
            <button type="button" className="btn btn-sm" disabled={safePage === 0} onClick={() => setPage((p) => Math.max(0, p - 1))}>
              <ChevronRight size={13} /> السابق
            </button>
            <button type="button" className="btn btn-sm" disabled={safePage >= totalPages - 1} onClick={() => setPage((p) => Math.min(totalPages - 1, p + 1))}>
              التالي <ChevronLeft size={13} />
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
