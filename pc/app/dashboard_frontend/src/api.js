// The only place that talks to the dashboard server. The login token lives in sessionStorage:
// a refresh keeps you signed in, closing the tab signs you out.
const KEY = "heycole.token";

export class ApiError extends Error {
  constructor(status, message) {
    super(message);
    this.status = status;
  }
}

export function getToken() {
  try {
    return sessionStorage.getItem(KEY) || "";
  } catch {
    return "";
  }
}

export function setToken(token) {
  try {
    if (token) sessionStorage.setItem(KEY, token);
    else sessionStorage.removeItem(KEY);
  } catch {
    /* private mode: the token then only lives until the page is closed */
  }
}

function messageFrom(body, status) {
  const d = body && body.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d) && d.length) return "Some of the values are not valid.";
  return status === 429 ? "Too many attempts. Wait a minute." : "The request failed.";
}

export async function request(method, path, body, token = getToken()) {
  let res;
  try {
    res = await fetch(path, {
      method,
      headers: {
        ...(body !== undefined ? { "Content-Type": "application/json" } : {}),
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError(0, "Can't reach the dashboard server.");
  }
  let data = null;
  try {
    data = await res.json();
  } catch {
    /* an empty or non-JSON body */
  }
  if (!res.ok) throw new ApiError(res.status, messageFrom(data, res.status));
  return data;
}

export const api = {
  get: (path) => request("GET", path),
  post: (path, body = {}) => request("POST", path, body),
  put: (path, body) => request("PUT", path, body),
  patch: (path, body) => request("PATCH", path, body),
  del: (path) => request("DELETE", path),
};

export async function login(password) {
  const data = await request("POST", "/api/login", { password }, "");
  setToken(data.token);
  return data;
}

/** Sign in with the recovery code and set a new password in the same step (Part 7). The code is used up. */
export async function recover(code, newPassword) {
  const data = await request("POST", "/api/login/recover", { code, new_password: newPassword }, "");
  setToken(data.token);
  return data;
}

export function logout() {
  setToken("");
}
