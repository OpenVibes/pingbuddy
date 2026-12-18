// REST client and the live stream. The app signs in with the pbs cookie, so writes carry X-PingBuddy: 1.

export class ApiError extends Error {
  constructor(status, detail) {
    super(detail);
    this.status = status;
  }
}

export async function api(path, { method = "GET", body } = {}) {
  const headers = { "X-PingBuddy": "1" };
  let payload;
  if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }
  const r = await fetch("/api/v1" + path, { method, headers, body: payload, credentials: "same-origin" });
  if (r.status === 401 && !path.startsWith("/auth/")) {
    window.dispatchEvent(new Event("signedout"));
    throw new ApiError(401, "Sign in first.");
  }
  if (!r.ok) {
    let detail = r.statusText || "Something went wrong.";
    try {
      const j = await r.json();
      if (typeof j.detail === "string") detail = j.detail;
    } catch {}
    throw new ApiError(r.status, detail);
  }
  return r.json();
}
export const get = (p) => api(p);
export const post = (p, body = {}) => api(p, { method: "POST", body });
export const patch = (p, body) => api(p, { method: "PATCH", body });
export const del = (p) => api(p, { method: "DELETE" });

// One EventSource for the whole app; handlers by frame type ("*" gets everything).
// "connected" fires on the first open and after every reconnect, so pages refetch then.
const handlers = new Map();
let es = null;
let alive = false;

function fire(e) {
  for (const k of [e.type, "*"])
    for (const fn of handlers.get(k) || []) {
      try {
        fn(e);
      } catch (err) {
        console.error(err);
      }
    }
}

export const live = {
  on(type, fn) {
    if (!handlers.has(type)) handlers.set(type, new Set());
    handlers.get(type).add(fn);
    return () => handlers.get(type)?.delete(fn);
  },
  start() {
    if (es) return;
    es = new EventSource("/api/v1/stream");
    es.onopen = () => {
      if (!alive) {
        alive = true;
        fire({ type: "connected", id: 0 });
      }
    };
    es.onerror = () => {
      if (alive) {
        alive = false;
        fire({ type: "disconnected", id: 0 });
      }
    };
    es.onmessage = (m) => {
      try {
        fire(JSON.parse(m.data));
      } catch (err) {
        console.warn(err);
      }
    };
  },
  stop() {
    es?.close();
    es = null;
    alive = false;
  },
};
