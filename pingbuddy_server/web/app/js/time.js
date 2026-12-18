// Times are shown in the server's time zone, the one schedules are written in.

let zone = "UTC";
export const setZone = (tz) => {
  try {
    new Intl.DateTimeFormat(undefined, { timeZone: tz });
    zone = tz;
  } catch {
    zone = "UTC";
  }
};
export const getZone = () => zone;

const parts = (ts, opts) => new Intl.DateTimeFormat("en-GB", { timeZone: zone, ...opts }).format(new Date(ts));
const dayKey = (ts) => parts(ts, { year: "numeric", month: "2-digit", day: "2-digit" });

export const clock = (ts) => parts(ts, { hour: "2-digit", minute: "2-digit", hour12: false });
export const day = (ts) => parts(ts, { weekday: "short", day: "numeric", month: "short" });

// "09:30", "Yesterday 09:30", "Tomorrow 09:30" or "Fri 18 Dec 09:30".
export function when(ts) {
  if (!ts) return "";
  const t = new Date(ts).getTime();
  const k = dayKey(t);
  if (k === dayKey(Date.now())) return clock(t);
  if (k === dayKey(Date.now() - 86400e3)) return "Yesterday " + clock(t);
  if (k === dayKey(Date.now() + 86400e3)) return "Tomorrow " + clock(t);
  return day(t) + " " + clock(t);
}

function span(sec) {
  const m = Math.round(sec / 60);
  if (m < 1) return "less than a minute";
  if (m < 60) return m + " min";
  const hrs = Math.floor(m / 60);
  if (hrs < 24) return hrs + " h" + (m % 60 ? " " + (m % 60) + " min" : "");
  const d = Math.round(hrs / 24);
  return d === 1 ? "1 day" : d + " days";
}

export function until(ts) {
  const sec = (new Date(ts).getTime() - Date.now()) / 1000;
  if (sec < 30) return "now";
  return "in " + span(sec);
}

export function ago(ts) {
  const sec = (Date.now() - new Date(ts).getTime()) / 1000;
  if (sec < 45) return "just now";
  return span(sec) + " ago";
}

// "in 12 min · 09:30", or with the day when it isn't today.
export const next = (ts) => until(ts) + " · " + when(ts);

export function duration(s) {
  if (s == null) return "";
  if (s < 60) return Math.round(s) + " s";
  const m = Math.floor(s / 60);
  if (m < 60) return m + " min " + Math.round(s % 60) + " s";
  return Math.floor(m / 60) + " h " + (m % 60) + " min";
}

// For <input type=date|time> defaults in the server's zone.
export function localParts(ts = Date.now()) {
  const p = Object.fromEntries(
    new Intl.DateTimeFormat("en-CA", {
      timeZone: zone,
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      hour12: false,
    })
      .formatToParts(new Date(ts))
      .map((x) => [x.type, x.value]),
  );
  return { date: `${p.year}-${p.month}-${p.day}`, time: `${p.hour === "24" ? "00" : p.hour}:${p.minute}` };
}
