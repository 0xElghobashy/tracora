import { useEffect, useMemo, useState } from "react";
import { useDashboard } from "./hooks/useDashboard.js";
import { PHASES, formatTime, newestFirst, phaseOf, sessionLabel } from "./lib/format.js";
import Icon from "./components/Icon.jsx";
import SessionList from "./components/SessionList.jsx";
import PhaseColumns from "./components/PhaseColumns.jsx";
import TimelineView from "./components/TimelineView.jsx";
import SettingsModal from "./components/SettingsModal.jsx";
import AddActivityModal from "./components/AddActivityModal.jsx";
import ClassificationRulesModal from "./components/ClassificationRulesModal.jsx";

function AccessScreen({ warning }) {
  return <main className="access-screen"><div className="access-card"><span className="brand-mark"><Icon name="shield" size={30} /></span><p className="eyebrow">TRACORA · LOCAL OPERATIONS</p><h1>Your workspace awaits.</h1><p>Open your dashboard link with a token to connect to your security workspace.</p><div className="access-token"><Icon name="lock" size={17} /><code>/?token=YOUR_DASHBOARD_TOKEN</code></div><p className="field-help">The token is kept in this tab’s session storage and removed from the address bar when you connect. Use the dashboard token created by your local Tracora server.</p>{warning && <p role="alert" className="text-amber-300 text-sm">{warning}</p>}<div className="access-footer"><i className="status-dot" />Local-first. Built for your workflow.</div></div></main>;
}

const connectionLabels = {
  connected: "Live connection", connecting: "Connecting", reconnecting: "Reconnecting",
  rejected: "Connection rejected", unauthenticated: "Token required",
};

export default function App({ authentication }) {
  const { token, warning } = authentication;
  const dashboard = useDashboard(token);
  const [selectedId, setSelectedId] = useState(null);
  const [view, setView] = useState("columns");
  const [query, setQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [phaseFilter, setPhaseFilter] = useState("all");
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [addActivityPhase, setAddActivityPhase] = useState(null);
  const [rulesOpen, setRulesOpen] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [now, setNow] = useState(Date.now());
  const [notice, setNotice] = useState("");
  useEffect(() => { const timer = window.setInterval(() => setNow(Date.now()), 1000); return () => clearInterval(timer); }, []);
  useEffect(() => {
    if (!notice) return;
    const timer = window.setTimeout(() => setNotice(""), 5000);
    return () => clearTimeout(timer);
  }, [notice]);
  useEffect(() => {
    if (!mobileOpen) return;
    const closeOnEscape = (event) => { if (event.key === "Escape") setMobileOpen(false); };
    window.addEventListener("keydown", closeOnEscape);
    return () => window.removeEventListener("keydown", closeOnEscape);
  }, [mobileOpen]);

  const sessionMap = useMemo(() => new Map(dashboard.sessions.map((session) => [session.id, session])), [dashboard.sessions]);
  const selectedSession = sessionMap.get(selectedId);
  const scoped = useMemo(() => dashboard.activities.filter((activity) => selectedId == null || activity.session_id === selectedId).sort(newestFirst), [dashboard.activities, selectedId]);
  const activities = useMemo(() => scoped.filter((activity) =>
    (statusFilter === "all" || activity.status === statusFilter) &&
    (phaseFilter === "all" || phaseOf(activity) === phaseFilter) &&
    `${activity.command} ${activity.cwd} ${activity.tool_name || ""} ${sessionLabel(sessionMap.get(activity.session_id))}`.toLowerCase().includes(query.toLowerCase().trim()),
  ), [scoped, statusFilter, phaseFilter, query, sessionMap]);
  const metrics = [
    { label: "Captured commands", value: scoped.length, icon: "terminal", detail: "Across this workspace", color: "neutral" },
    { label: "Running now", value: scoped.filter((item) => item.status === "running").length, icon: "activity", detail: "Live terminal activity", color: "teal" },
    { label: "Completed", value: scoped.filter((item) => item.status === "success").length, icon: "check", detail: "Successful executions", color: "purple" },
    { label: "Needs attention", value: scoped.filter((item) => ["failed", "interrupted"].includes(item.status)).length, icon: "alert", detail: "Failed or interrupted", color: "amber" },
  ];
  if (selectedId != null) metrics[0].detail = "In the selected session";

  const connected = dashboard.connection === "connected";
  const filtersActive = query !== "" || statusFilter !== "all" || phaseFilter !== "all";
  function clearFilters() { setQuery(""); setStatusFilter("all"); setPhaseFilter("all"); }
  function openAddActivity(phase = phaseFilter === "all" ? "uncategorized" : phaseFilter) {
    setAddActivityPhase(phase);
  }
  const cardProps = {
    now, connected, token, onReassign: dashboard.reassignPhase,
    onDelete: dashboard.deleteActivity,
    subscribeOutput: dashboard.subscribeOutput, outputVersion: dashboard.outputVersion,
  };

  if (!token) return <AccessScreen warning={warning} />;

  return <div className="app-shell">
    <a className="skip-link" href="#main-content">Skip to activities</a>
    <SessionList sessions={dashboard.sessions} activities={dashboard.activities} selectedId={selectedId} onSelect={setSelectedId} loading={dashboard.loading} onSettings={() => setSettingsOpen(true)} mobileOpen={mobileOpen} onClose={() => setMobileOpen(false)} />
    <div className="main-shell">
      <header className="topbar"><div className="breadcrumb"><button type="button" className="icon-button mobile-menu" aria-label="Open session navigation" aria-expanded={mobileOpen} onClick={() => setMobileOpen(true)}><Icon name="menu" /></button><Icon name="shield" size={16} /><span>Workspace</span><Icon name="chevron" size={12} /><strong>Operations</strong></div><div className="topbar-right"><span className="local-badge"><Icon name="lock" size={12} />Local only</span><span className="topbar-divider" /><button type="button" className="rules-header-button" onClick={() => setRulesOpen(true)}><Icon name="layers" size={15} /><span>Classification Rules</span></button><button type="button" className="icon-button" onClick={() => setSettingsOpen(true)} aria-label="Open workspace settings"><Icon name="settings" size={18} /></button><span className="user-avatar" title="Local operator">OP</span></div></header>
      <main id="main-content" className="main-content" tabIndex={-1}>
        <div className="page-heading"><div><p className="eyebrow"><span className="tiny-square" />SECURITY OPERATIONS</p><h1>Activity overview<span className="heading-dot">.</span></h1><p className="page-description">Your terminal workflow. Organized, connected, in real time.</p></div><div className="heading-actions"><div className={`connection-pill ${dashboard.connection}`} role="status"><i className="status-dot" />{connectionLabels[dashboard.connection]}</div><button type="button" className="button primary add-activity-button" onClick={() => openAddActivity()}><Icon name="plus" size={16} />Add Activity</button><button type="button" className="button secondary refresh-button" onClick={connected ? dashboard.refresh : dashboard.reconnect} disabled={dashboard.loading} title={connected ? "Refresh workspace" : "Reconnect to backend"}><Icon name="refresh" size={15} className={dashboard.loading ? "animate-spin" : ""} /><span>{dashboard.loading ? "Syncing" : connected ? "Refresh" : "Reconnect"}</span></button></div></div>
        {warning && <div className="notice-banner" role="status"><Icon name="alert" size={17} /><span>{warning}</span></div>}
        {dashboard.error && <div className="error-banner" role="alert"><Icon name="alert" size={18} /><span>{dashboard.error}</span><button type="button" className="text-button" onClick={connected ? dashboard.refresh : dashboard.reconnect}>Retry</button><button type="button" className="icon-button small" onClick={dashboard.dismissError} aria-label="Dismiss error"><Icon name="close" size={15} /></button></div>}
        {dashboard.connection === "reconnecting" && !dashboard.error && <div className="notice-banner" role="status"><Icon name="refresh" size={16} /><span>Live feed disconnected. Reconnecting automatically; captured activity remains available.</span></div>}
        <section className="metrics-grid" aria-label="Activity statistics">{metrics.map((metric) => <div className={`metric-card metric-${metric.color}`} key={metric.label}><div className="metric-heading"><span>{metric.label}</span><span className="metric-icon"><Icon name={metric.icon} size={16} /></span></div><strong>{dashboard.loading && !scoped.length ? "—" : metric.value.toLocaleString()}</strong><span className="metric-detail">{metric.detail}</span></div>)}</section>
        <section className="activity-section" aria-labelledby="activity-heading">
          <div className="section-heading"><div><h2 id="activity-heading">Activity stream <span className="section-count">{scoped.length}</span></h2><p>{selectedId == null ? "All terminal sessions" : selectedSession ? sessionLabel(selectedSession) : selectedId}<span className="middle-dot">·</span>Grouped by engagement phase</p></div><div className="view-switch" role="group" aria-label="Activity view"><button type="button" aria-pressed={view === "columns"} onClick={() => setView("columns")}><Icon name="grid" size={14} /><span>Board</span></button><button type="button" aria-pressed={view === "timeline"} onClick={() => setView("timeline")}><Icon name="timeline" size={15} /><span>Timeline</span></button></div></div>
          <div className="activity-toolbar"><label className="activity-search"><Icon name="search" size={17} /><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search commands, tools, or paths…" aria-label="Search activities" /></label><div className="toolbar-filters"><label className="filter-select"><span className="sr-only">Activity status</span><select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}><option value="all">All statuses</option><option value="running">Running</option><option value="success">Completed</option><option value="failed">Failed</option><option value="interrupted">Interrupted</option></select><Icon name="down" size={13} /></label><label className="filter-select"><span className="sr-only">Engagement phase</span><select value={phaseFilter} onChange={(event) => setPhaseFilter(event.target.value)}><option value="all">All phases</option>{PHASES.map((phase) => <option key={phase.id} value={phase.id}>{phase.label}</option>)}</select><Icon name="down" size={13} /></label>{filtersActive && <button type="button" className="clear-filters" onClick={clearFilters}>Clear</button>}</div></div>
          {dashboard.loading && !dashboard.activities.length ? <div className="loading-board" role="status"><Icon name="refresh" size={22} className="animate-spin" /><p>Loading your workspace…</p></div> : activities.length === 0 && filtersActive ? <div className="empty-state"><span className="empty-icon"><Icon name="search" size={25} /></span><h3>No matching activity</h3><p>Try a different search or remove a filter.</p><button type="button" className="button secondary" onClick={clearFilters}>Clear filters</button></div> : <>
            {!scoped.length && <div className="onboarding-empty"><span className="empty-icon"><Icon name="terminal" size={24} /></span><div><h3>{selectedId ? "This session is quiet." : "Ready when you are."}</h3><p>Run a command in a connected terminal. Activity will appear here as it happens.</p></div><code><span>$</span> tracora connect</code></div>}
            {view === "columns" ? <PhaseColumns activities={activities} sessionMap={sessionMap} pending={dashboard.pending} phaseFilter={phaseFilter} onAddActivity={openAddActivity} {...cardProps} /> : <TimelineView activities={activities} sessionMap={sessionMap} pending={dashboard.pending} {...cardProps} />}
          </>}
        </section>
        <footer className="workspace-footer"><span><Icon name="shield" size={13} />Captured locally. Redacted on display.</span><span>{activities.length} shown · up to 1,000 recent commands <span className="footer-time">/ {formatTime(now)}</span></span></footer>
      </main>
    </div>
    {settingsOpen && <SettingsModal token={token} settings={dashboard.settings} onSaved={(value) => { dashboard.settingsSaved(value); setNotice("Workspace settings updated."); }} onClose={() => setSettingsOpen(false)} />}
    {addActivityPhase && <AddActivityModal sessions={dashboard.sessions} selectedSessionId={selectedId} initialPhase={addActivityPhase} createActivity={dashboard.createActivity} onClose={() => setAddActivityPhase(null)} onCreated={(activity) => { if (selectedId && selectedId !== activity.session_id) setSelectedId(activity.session_id); setNotice(`Activity added to ${PHASES.find((phase) => phase.id === activity.phase)?.short || "the board"}.`); }} />}
    {rulesOpen && <ClassificationRulesModal token={token} onClose={() => setRulesOpen(false)} onSaved={() => { setNotice("Classification rules updated."); dashboard.refresh(); }} />}
    {notice && <div className="toast" role="status"><Icon name="check" size={17} />{notice}<button type="button" className="icon-button small" onClick={() => setNotice("")} aria-label="Dismiss notification"><Icon name="close" size={14} /></button></div>}
  </div>;
}
