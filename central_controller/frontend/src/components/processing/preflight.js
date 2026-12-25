export function evaluateRunPreflight({
  experiment,
  selectedFiles = [],
  config = {},
  pipeline = null,
  detectedDeviceInfo = null,
}) {
  const files = experiment?.files || [];
  const selectedSet = new Set(selectedFiles || []);
  const activeFiles = files.filter((f) => selectedSet.has(f.file_path));

  const items = [];

  // 1. CSV availability & non-empty rows
  const nonCsvFiles = activeFiles.filter(
    (f) => !String(f.filename || f.file_path || "").toLowerCase().endsWith(".csv")
  );
  const erroredFiles = activeFiles.filter((f) => Boolean(f.error));
  const emptyFiles = activeFiles.filter((f) => (f.row_count || 0) <= 0);
  const totalRows = activeFiles.reduce((acc, f) => acc + (Number(f.row_count) || 0), 0);

  if (!experiment) {
    items.push({
      id: "csv_files",
      label: "ملفات CSV للتجربة",
      status: "error",
      detail: "لم يتم اختيار تجربة للمعالجة.",
    });
  } else if (activeFiles.length === 0 || totalRows === 0) {
    items.push({
      id: "csv_files",
      label: "ملفات CSV للتجربة",
      status: "error",
      detail:
        files.length === 0
          ? "لا توجد ملفات CSV قابلة للمعالجة في هذه التجربة (تأكد من حفظ التسجيلات بصيغة CSV وليس JSON/JSONL فقط)."
          : "لم يتم تحديد ملفات CSV صالحة غير فارغة للتشغيل.",
    });
  } else if (nonCsvFiles.length > 0 || erroredFiles.length > 0) {
    const badNames = [...nonCsvFiles, ...erroredFiles].map((f) => f.filename || f.file_path).join("، ");
    items.push({
      id: "csv_files",
      label: "ملفات CSV للتجربة",
      status: "error",
      detail: `توجد ملفات غير صالحة أو ليست بصيغة CSV: ${badNames}.`,
    });
  } else if (emptyFiles.length > 0) {
    items.push({
      id: "csv_files",
      label: "ملفات CSV للتجربة",
      status: "warning",
      detail: `تم تحديد ${activeFiles.length} ملف (${totalRows} صفاً)، مع وجود ملفات فارغة: ${emptyFiles.map((f) => f.filename).join("، ")}.`,
    });
  } else {
    items.push({
      id: "csv_files",
      label: "ملفات CSV للتجربة",
      status: "ok",
      detail: `${activeFiles.length} ملف CSV صالح جاهز (${totalRows} صفاً).`,
    });
  }

  // 2. Columns & schema compatibility
  const columnErrors = [];
  const columnWarnings = [];
  for (const f of activeFiles) {
    if ((f.row_count || 0) <= 0) continue;
    const cols = Array.isArray(f.columns) ? f.columns : [];
    const colSet = new Set(cols);

    if (f.schema_type === "receiver_agent" && config?.auto_adapt_receiver_schema === false) {
      columnErrors.push(`${f.filename}: ملف وكيل استقبال يتطلب تفعيل خيار تكييف الأعمدة التلقائي`);
      continue;
    }

    if (cols.length > 0) {
      const customTime = config?.cols?.time;
      const customRx = config?.cols?.rx;
      const customRssi = config?.cols?.rssi;
      const hasTime =
        colSet.has("Scan_Start") ||
        colSet.has("Timestamp") ||
        colSet.has("time") ||
        (customTime && colSet.has(customTime));
      const hasRx =
        colSet.has("Receiver") ||
        colSet.has("Receiver_ID") ||
        colSet.has("rx") ||
        (customRx && colSet.has(customRx));
      const hasRssi = colSet.has("RSSI_dBm") || (customRssi && colSet.has(customRssi));

      const missing = [];
      if (!hasTime) missing.push("الوقت (Scan_Start/Timestamp)");
      if (!hasRx) missing.push("المستقبل (Receiver/Receiver_ID)");
      if (!hasRssi) missing.push("RSSI_dBm");
      if (missing.length > 0) {
        columnErrors.push(`${f.filename}: أعمدة مفقودة (${missing.join("، ")})`);
      } else if (f.schema_type === "unknown") {
        columnWarnings.push(`${f.filename}: بنية أعمدة غير قياسية (legacy/custom) — تحقق من مطابقة الأعمدة`);
      }

      const hasTx =
        colSet.has("Transmitter") ||
        colSet.has("Transmitter_ID") ||
        colSet.has("tx") ||
        (config?.cols?.tx && colSet.has(config.cols.tx));
      if (!hasTx && !colSet.has("BSSID")) {
        columnErrors.push(`${f.filename}: لا يحتوي على عمود المرسل (Transmitter/Transmitter_ID) أو BSSID`);
      }
    } else if (f.schema_type === "unknown") {
      columnErrors.push(`${f.filename}: بنية الملف غير مدعومة أو الأعمدة الأساسية غير متوفرة`);
    }
  }

  if (columnErrors.length === 0 && (experiment?.unmapped_bssids || []).length > 0) {
    columnWarnings.push(
      `شبكات BSSID بلا ربط Transmitter_ID: ${experiment.unmapped_bssids.join("، ")}`
    );
  }

  if (columnErrors.length > 0) {
    items.push({
      id: "columns",
      label: "توافق الأعمدة وبنية الملفات",
      status: "error",
      detail: columnErrors.join("؛ "),
    });
  } else if (columnWarnings.length > 0) {
    items.push({
      id: "columns",
      label: "توافق الأعمدة وبنية الملفات",
      status: "warning",
      detail: columnWarnings.join("؛ "),
    });
  } else if (activeFiles.length > 0) {
    items.push({
      id: "columns",
      label: "توافق الأعمدة وبنية الملفات",
      status: "ok",
      detail: "جميع الأعمدة الأساسية المطلوبة متوفرة في الملفات المحددة.",
    });
  }

  // 3. Status value match (OK vs detected)
  const aggregatedStatusCounts = {};
  for (const f of activeFiles) {
    for (const [k, v] of Object.entries(f.status_counts || {})) {
      aggregatedStatusCounts[k] = (aggregatedStatusCounts[k] || 0) + (Number(v) || 0);
    }
  }
  const statusCounts =
    Object.keys(aggregatedStatusCounts).length > 0
      ? aggregatedStatusCounts
      : experiment?.status_counts || {};
  const statusKeys = Object.keys(statusCounts);
  const configuredStatus = String(config?.status_ok ?? "").trim();

  if (activeFiles.length > 0 && statusKeys.length > 0) {
    const matchedRows = configuredStatus ? Number(statusCounts[configuredStatus] || 0) : 0;
    if (!configuredStatus || matchedRows === 0) {
      const suggested = experiment?.recommended_status_ok || statusKeys[0];
      const countsDesc = statusKeys.map((k) => `${k}: ${statusCounts[k]}`).join("، ");
      items.push({
        id: "status_ok",
        label: "تطابق قيمة Status",
        status: "warning",
        detail: `الإعداد الحالي status_ok = «${configuredStatus || "فارغ"}» يطابق 0 صفوف، بينما تحتوي البيانات على (${countsDesc}). القيمة المقترحة: «${suggested}» (لن يتم تعديلها تلقائياً).`,
      });
    } else {
      items.push({
        id: "status_ok",
        label: "تطابق قيمة Status",
        status: "ok",
        detail: `القيمة «${configuredStatus}» تطابق ${matchedRows} صفاً في البيانات.`,
      });
    }
  } else {
    items.push({
      id: "status_ok",
      label: "تطابق قيمة Status",
      status: "ok",
      detail: `القيمة المضبوطة: «${configuredStatus || "—"}».`,
    });
  }

  // 4. Device positions (missing or unpositioned [0, 0])
  const detectedAll = detectedDeviceInfo?.all || [];
  const cfgDevices = config?.devices || {};
  const defaultDevices = pipeline?.defaults?.devices || {};
  const missingDevices = [];
  const zeroDevices = [];
  const zeroRx = [];
  const zeroTx = [];

  for (const id of detectedAll) {
    const coords = cfgDevices[id];
    const validPair =
      Array.isArray(coords) &&
      coords.length === 2 &&
      Number.isFinite(Number(coords[0])) &&
      Number.isFinite(Number(coords[1]));
    if (!validPair) {
      missingDevices.push(id);
      continue;
    }
    const x = Number(coords[0]);
    const y = Number(coords[1]);
    if (x === 0 && y === 0) {
      const def = defaultDevices[id];
      const isDefaultZero =
        Array.isArray(def) &&
        def.length === 2 &&
        Number(def[0]) === 0 &&
        Number(def[1]) === 0;
      if (!isDefaultZero) {
        zeroDevices.push(id);
      }
      if ((detectedDeviceInfo?.receivers || []).includes(id)) zeroRx.push(id);
      else if ((detectedDeviceInfo?.transmitters || []).includes(id)) zeroTx.push(id);
    }
  }

  if (zeroRx.length > 1) {
    for (const id of zeroRx) {
      if (!zeroDevices.includes(id)) zeroDevices.push(id);
    }
  }
  if (zeroTx.length > 1) {
    for (const id of zeroTx) {
      if (!zeroDevices.includes(id)) zeroDevices.push(id);
    }
  }

  if (missingDevices.length > 0 || zeroDevices.length > 0) {
    const parts = [];
    if (missingDevices.length > 0) {
      parts.push(`أجهزة غير موجودة في قاموس المواقع: ${missingDevices.join("، ")}`);
    }
    if (zeroDevices.length > 0) {
      parts.push(`أجهزة لا تزال على الإحداثيات الافتراضية [0, 0] وقد تحتاج ضبطاً: ${zeroDevices.join("، ")}`);
    }
    items.push({
      id: "devices_positions",
      label: "إحداثيات الأجهزة (DEVICES)",
      status: "warning",
      detail: parts.join("؛ "),
    });
  } else {
    items.push({
      id: "devices_positions",
      label: "إحداثيات الأجهزة (DEVICES)",
      status: "ok",
      detail:
        detectedAll.length > 0
          ? `تم التحقق من إحداثيات جميع الأجهزة المكتشفة (${detectedAll.length}).`
          : "لا توجد أجهزة مكتشفة بعد؛ تحقق من اختيار الملفات.",
    });
  }

  const errors = items.filter((i) => i.status === "error");
  const warnings = items.filter((i) => i.status === "warning");

  return {
    items,
    errors,
    warnings,
    hasErrors: errors.length > 0,
    hasWarnings: warnings.length > 0,
  };
}
