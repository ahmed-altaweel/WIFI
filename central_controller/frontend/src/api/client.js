const TOKEN_KEY = "vtw_access_token";
const USER_KEY = "vtw_username";

export function getStoredToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function getStoredUser() {
  return localStorage.getItem(USER_KEY) || "";
}

export function saveAuth(token, username) {
  localStorage.setItem(TOKEN_KEY, token);
  localStorage.setItem(USER_KEY, username);
}

export function clearAuth() {
  localStorage.removeItem(TOKEN_KEY);
  localStorage.removeItem(USER_KEY);
}

export function notifyUnauthorized() {
  clearAuth();
  window.dispatchEvent(new Event("vtw:unauthorized"));
}

function formatErrorValue(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "string") return value.trim();
  if (typeof value === "number" || typeof value === "boolean") return String(value);
  if (Array.isArray(value)) {
    return value
      .map((item) => formatErrorValue(item))
      .filter(Boolean)
      .join("؛ ");
  }
  if (typeof value === "object") {
    if (value.detail !== undefined && value.detail !== null) {
      return formatErrorValue(value.detail);
    }
    if (value.msg !== undefined) {
      const loc = Array.isArray(value.loc)
        ? value.loc.filter((part) => part !== "body").join(".")
        : value.loc
        ? String(value.loc)
        : "";
      return loc ? `${loc}: ${value.msg}` : String(value.msg);
    }
    if (value.message !== undefined) {
      return formatErrorValue(value.message);
    }
    try {
      return JSON.stringify(value);
    } catch {
      return "خطأ غير معروف";
    }
  }
  return String(value);
}

export function formatApiError(data, fallbackText = "فشل الطلب") {
  const formatted = formatErrorValue(data);
  return formatted || fallbackText;
}

async function readResponsePayload(res) {
  const contentType = res.headers?.get?.("content-type") || "";
  if (contentType.includes("application/json")) {
    try {
      return await res.json();
    } catch {
      // fall through to text
    }
  }
  try {
    const text = await res.text();
    if (text && (text.trim().startsWith("{") || text.trim().startsWith("["))) {
      try {
        return JSON.parse(text);
      } catch {
        return text;
      }
    }
    return text;
  } catch {
    return "";
  }
}

async function throwForFailedResponse(res, fallbackLabel) {
  if (res.status === 401) {
    notifyUnauthorized();
    const data = await readResponsePayload(res);
    const detail = formatApiError(data, "");
    throw new Error(detail || "انتهت صلاحية الجلسة؛ يرجى تسجيل الدخول مجدداً.");
  }
  const data = await readResponsePayload(res);
  const fallback = `${fallbackLabel} (${res.status}${res.statusText ? ` ${res.statusText}` : ""})`;
  throw new Error(formatApiError(data, fallback));
}

export async function apiRequest(path, options = {}) {
  const token = getStoredToken();
  const headers = {
    ...(options.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(options.headers || {}),
  };

  const res = await fetch(path, { ...options, headers });
  if (!res.ok) {
    await throwForFailedResponse(res, "فشل الطلب");
  }
  return readResponsePayload(res);
}

export async function fetchAuthorizedBlobUrl(url) {
  const token = getStoredToken();
  const res = await fetch(url, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    await throwForFailedResponse(res, "تعذّر تحميل الوسائط");
  }
  const blob = await res.blob();
  return URL.createObjectURL(blob);
}

export async function downloadAuthorizedFile(url, filename) {
  const token = getStoredToken();
  const res = await fetch(url, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!res.ok) {
    await throwForFailedResponse(res, "تعذّر تنزيل الملف");
  }
  const blob = await res.blob();
  const objUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = objUrl;
  a.download = filename || "download";
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(objUrl);
}
