import { useMemo, useState } from "react";
import { sessionLabel, sessionName } from "../lib/format.js";
import Icon from "./Icon.jsx";

export default function SessionList({ sessions, activities, selectedId, onSelect, loading, onSettings, mobileOpen, onClose }) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const activeCount = sessions.filter((session) => session.status === "active").length;
  const counts = useMemo(() => {
    const result = new Map();
    for (const activity of activities) result.set(activity.session_id, (result.get(activity.session_id) || 0) + 1);
    return result;
  }, [activities]);
  const filtered = sessions.filter((session) =>
    (filter === "all" || session.status === filter) &&
    `${sessionLabel(session)} ${session.hostname || ""}`.toLowerCase().includes(query.toLowerCase()),
  );

  function select(id) { onSelect(id); onClose(); }

  return <>
    {mobileOpen && <button type="button" className="sidebar-backdrop" aria-label="Close session navigation" onClick={onClose} />}
    <aside className={`sidebar ${mobileOpen ? "is-open" : ""}`} aria-label="Session navigation">
      <div className="brand"><span className="brand-mark"><Icon name="shield" size={23} /></span><span>tracora<span className="brand-period">.</span></span><span className="brand-tag">LOCAL</span><button className="icon-button mobile-close" type="button" onClick={onClose} aria-label="Close session navigation"><Icon name="close" /></button></div>
      <div className="workspace-label"><span className="workspace-avatar">W</span><div><strong>Security workspace</strong><span>Local environment</span></div><Icon name="lock" size={14} /></div>
      <nav aria-label="Workspace"><button type="button" className={`overview-link ${selectedId == null ? "selected" : ""}`} onClick={() => select(null)}><Icon name="grid" size={17} /><span>All activity</span><span className="nav-count">{activities.length}</span></button></nav>
      <div className="sidebar-heading"><h2>TERMINAL SESSIONS</h2><span>{activeCount} live</span></div>
      <label className="sidebar-search"><Icon name="search" size={15} /><input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Find a session…" aria-label="Search sessions" /></label>
      <div className="session-filters" role="group" aria-label="Filter sessions by status">{["all", "active", "closed"].map((value) => <button type="button" key={value} aria-pressed={filter === value} onClick={() => setFilter(value)}>{value[0].toUpperCase() + value.slice(1)}</button>)}</div>
      <div className="session-scroll">
        {loading && !sessions.length ? <p className="sidebar-empty" role="status">Loading sessions…</p> : !filtered.length ? <div className="sidebar-empty"><Icon name="terminal" size={22} /><p>{sessions.length ? "No matching sessions." : "No terminal sessions yet."}</p><span>{sessions.length ? "Try another filter or search." : "Connect a terminal to get started."}</span></div> : <ul className="session-list">{filtered.map((session) => <li key={session.id}><button type="button" className={`session-item ${selectedId === session.id ? "selected" : ""}`} onClick={() => select(session.id)} aria-current={selectedId === session.id ? "page" : undefined} title={sessionLabel(session)}>
          <span className={`session-terminal ${session.status === "active" ? "active" : ""}`}><Icon name="terminal" size={17} /></span>
          <span className="session-info"><span className="session-title">{sessionName(session)}</span><span className="session-detail">{[session.shell, session.tty?.replace(/^\/dev\//, "")].filter(Boolean).join(" · ") || "Terminal session"}</span><span className={`session-status ${session.status === "active" ? "active" : ""}`}><i className="status-dot" />{session.status === "active" ? "Active" : "Closed"}<span className="session-command-count">{counts.get(session.id) || 0} commands</span></span></span>
        </button></li>)}</ul>}
      </div>
      <div className="sidebar-bottom"><div className="capture-note"><Icon name="shield" size={16} /><div><strong>Your operations, on your machine.</strong><p>Local capture. Live visibility.</p></div></div><button type="button" className="settings-link" onClick={() => { onSettings(); onClose(); }}><Icon name="settings" size={18} /><span>Workspace settings</span><Icon name="chevron" size={14} /></button><div className="sidebar-footer"><span>TRACORA</span><span>v0.1.0</span></div></div>
    </aside>
  </>;
}
