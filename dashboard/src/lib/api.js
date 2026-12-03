const TOKEN_KEY = "tracora.dashboard.token";

export function readDashboardToken() {
  const url = new URL(window.location.href);
  const supplied = url.searchParams.has("token");
  let token = supplied ? url.searchParams.get("token") || "" : "";
  let warning = "";

  if (supplied) {
    url.searchParams.delete("token");
    window.history.replaceState(window.history.state, "", `${url.pathname}${url.search}${url.hash}`);
  }

  try {
    if (supplied) {
      if (token) window.sessionStorage.setItem(TOKEN_KEY, token);
      else window.sessionStorage.removeItem(TOKEN_KEY);
    } else {
      token = window.sessionStorage.getItem(TOKEN_KEY) || "";
    }
  } catch {
    warning = "Session storage is unavailable. Reopen your dashboard link after a page reload.";
  }
  return { token, warning };
}

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export async function apiRequest(path, token, options = {}) {
  const headers = new Headers(options.headers);
  headers.set("Accept", "application/json");
  if (token) headers.set("Authorization", `Bearer ${token}`);
  if (options.body) headers.set("Content-Type", "application/json");
  const response = await fetch(path, {
    ...options,
    headers,
    cache: "no-store",
    referrerPolicy: "no-referrer",
  });
  if (!response.ok) {
    let detail;
    try {
      const body = await response.json();
      detail = typeof body.detail === "string" ? body.detail : null;
    } catch { /* The server may return an empty or non-JSON error response. */ }
    throw new ApiError(detail || `Request failed (${response.status}).`, response.status);
  }
  return response.json();
}

export function dashboardSocketUrl(token) {
  const url = new URL("/ws/dashboard", window.location.origin);
  url.protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
  url.searchParams.set("token", token);
  return url.toString();
}

export function errorMessage(error) {
  if (error instanceof TypeError) return "Cannot reach the backend. Check that Tracora is running.";
  if (error.status === 401 || error.status === 403) return "Access denied. Open a dashboard link with a valid token.";
  return error.message || "Something went wrong. Please try again.";
}
