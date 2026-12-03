export const PHASES = [
  { id: "recon", label: "Reconnaissance", short: "Recon", icon: "radar", description: "Discover the attack surface" },
  { id: "testing", label: "Testing", short: "Testing", icon: "bolt", description: "Investigate and validate" },
  { id: "reporting", label: "Reporting", short: "Reporting", icon: "file", description: "Document your findings" },
  { id: "uncategorized", label: "Uncategorized", short: "Uncategorized", icon: "layers", description: "Ready to be classified" },
];

export function phaseOf(activity) {
  return PHASES.some((phase) => phase.id === activity.phase) ? activity.phase : "uncategorized";
}

export function sessionName(session) {
  return session?.name || session?.id || "Unknown session";
}

export function sessionLabel(session) {
  return [sessionName(session), session?.shell, session?.tty?.replace(/^\/dev\//, "")].filter(Boolean).join(" · ");
}

export function formatDuration(activity, now = Date.now()) {
  let duration = activity.duration_ms;
  if (duration == null) {
    const start = Date.parse(activity.started_at);
    const end = activity.ended_at ? Date.parse(activity.ended_at) : now;
    if (!Number.isFinite(start) || !Number.isFinite(end)) return "—";
    duration = end - start;
  }
  const seconds = Math.max(0, duration / 1000);
  if (seconds < 1) return `${Math.round(seconds * 1000)} ms`;
  if (seconds < 60) return `${seconds.toFixed(1)} s`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)}m ${Math.floor(seconds % 60)}s`;
  return `${Math.floor(seconds / 3600)}h ${Math.floor((seconds % 3600) / 60)}m`;
}

export function formatTime(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "—" : date.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit", hour12: false });
}

export function formatDate(value) {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "Unknown date" : date.toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
}

export function newestFirst(a, b) {
  return (Date.parse(b.started_at) || 0) - (Date.parse(a.started_at) || 0) || Number(b.id) - Number(a.id);
}
