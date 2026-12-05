import { useId, useState } from "react";
import { PHASES, formatDuration, formatTime, phaseOf, sessionName } from "../lib/format.js";
import Icon from "./Icon.jsx";
import OutputView from "./OutputView.jsx";

const SOURCE_LABELS = {
  live: "Live",
  spool: "Spool",
  bash_history: "Bash History",
  zsh_history: "Zsh History",
};

export default function ActivityCard({ activity, session, now, connected, pendingPhase, onReassign, onDelete, token, subscribeOutput, outputVersion }) {
  const [expanded, setExpanded] = useState(false);
  const outputId = useId();
  const isNote = activity.command === "tracora note";
  const source = activity.source || activity.ingestion_source || "live";
  const phase = phaseOf(activity);
  const status = ["running", "success", "failed", "interrupted"].includes(activity.status) ? activity.status : "interrupted";

  function requestDelete(event) {
    event.stopPropagation();
    if (window.confirm(`Delete this activity?\n\n${activity.command}`)) onDelete?.(activity);
  }

  return <article className={`activity-card status-${status}`} aria-label={`Activity ${activity.id}: ${activity.command}`}>
    <div className="card-top"><div className="card-identifiers"><span className="tool-badge" title={activity.tool_name || "shell"}><Icon name="terminal" size={12} /><span>{activity.tool_name || "shell"}</span></span><span className={`source-badge source-${source}`}>{SOURCE_LABELS[source] || "Live"}</span></div><div className="card-top-actions"><span className={`activity-status ${status}`}><i className="status-dot" />{status === "success" ? "Completed" : status[0].toUpperCase() + status.slice(1)}</span><button type="button" className="activity-delete-button" aria-label={`Delete activity ${activity.id}`} title="Delete activity" onClick={requestDelete}><Icon name="close" size={14} /></button></div></div>
    <p className="card-command"><span className="command-prompt">$</span><code>{activity.command}</code></p>
    <div className="card-cwd" title={activity.cwd || "Working directory unavailable"}><Icon name="folder" size={13} /><span>{activity.cwd || "No working directory"}</span></div>
    <div className="card-metadata"><span><Icon name="clock" size={12} />{formatDuration(activity, now)}</span><span className={activity.exit_code != null && activity.exit_code !== 0 ? "failed-code" : ""}>exit <code>{activity.exit_code ?? "—"}</code></span>{Boolean(activity.interactive) && <span className="interactive-tag">interactive</span>}</div>
    <div className="card-session"><span title={session?.id || activity.session_id}><Icon name="terminal" size={12} />{session ? sessionName(session) : activity.session_id}</span><time dateTime={activity.started_at} title={activity.started_at}>{formatTime(activity.started_at)}</time></div>
    <div className="card-actions"><button type="button" className={`output-toggle ${expanded ? "expanded" : ""}`} aria-expanded={expanded} aria-controls={outputId} onClick={() => setExpanded((value) => !value)}><Icon name="chevron" size={13} />{expanded ? (isNote ? "Hide note" : "Hide output") : (isNote ? "View note" : "View output")}</button><label className={`phase-select phase-${phase}`} title={!connected ? "Connect to change the phase" : "Reassign activity phase"}><span className="sr-only">Phase for activity {activity.id}</span><select value={pendingPhase || phase} disabled={!connected || Boolean(pendingPhase)} onChange={(event) => onReassign(activity.id, event.target.value)}>{PHASES.map((item) => <option value={item.id} key={item.id}>{item.short}</option>)}</select><Icon name="down" size={11} /></label></div>
    {(pendingPhase || activity.phase_source === "manual") && <p className="phase-source">{pendingPhase ? "Saving phase…" : "Manually classified"}</p>}
      <div id={outputId} hidden={!expanded}>{expanded && <OutputView activity={activity} token={token} subscribeOutput={subscribeOutput} outputVersion={outputVersion} onDelete={onDelete} />}</div>
  </article>;
}
