import { useId, useState } from "react";
import { PHASES, formatDuration, formatTime, phaseOf, sessionName } from "../lib/format.js";
import Icon from "./Icon.jsx";
import OutputView from "./OutputView.jsx";

export default function ActivityCard({ activity, session, now, connected, pendingPhase, onReassign, token, subscribeOutput, outputVersion }) {
  const [expanded, setExpanded] = useState(false);
  const outputId = useId();
  const phase = phaseOf(activity);
  const status = ["running", "success", "failed", "interrupted"].includes(activity.status) ? activity.status : "interrupted";

  return <article className={`activity-card status-${status}`} aria-label={`Activity ${activity.id}: ${activity.command}`}>
    <div className="card-top"><span className="tool-badge"><Icon name="terminal" size={12} />{activity.tool_name || "shell"}</span><span className={`activity-status ${status}`}><i className="status-dot" />{status === "success" ? "Completed" : status[0].toUpperCase() + status.slice(1)}</span></div>
    <p className="card-command"><span className="command-prompt">$</span><code>{activity.command}</code></p>
    <div className="card-cwd" title={activity.cwd || "Working directory unavailable"}><Icon name="folder" size={13} /><span>{activity.cwd || "No working directory"}</span></div>
    <div className="card-metadata"><span><Icon name="clock" size={12} />{formatDuration(activity, now)}</span><span className={activity.exit_code != null && activity.exit_code !== 0 ? "failed-code" : ""}>exit <code>{activity.exit_code ?? "—"}</code></span>{Boolean(activity.interactive) && <span className="interactive-tag">interactive</span>}</div>
    <div className="card-session"><span title={session?.id || activity.session_id}><Icon name="terminal" size={12} />{session ? sessionName(session) : activity.session_id}</span><time dateTime={activity.started_at} title={activity.started_at}>{formatTime(activity.started_at)}</time></div>
    <div className="card-actions"><button type="button" className={`output-toggle ${expanded ? "expanded" : ""}`} aria-expanded={expanded} aria-controls={outputId} onClick={() => setExpanded((value) => !value)}><Icon name="chevron" size={13} />{expanded ? "Hide output" : "View output"}</button><label className={`phase-select phase-${phase}`} title={!connected ? "Connect to change the phase" : "Reassign activity phase"}><span className="sr-only">Phase for activity {activity.id}</span><select value={pendingPhase || phase} disabled={!connected || Boolean(pendingPhase)} onChange={(event) => onReassign(activity.id, event.target.value)}>{PHASES.map((item) => <option value={item.id} key={item.id}>{item.short}</option>)}</select><Icon name="down" size={11} /></label></div>
    {(pendingPhase || activity.phase_source === "manual") && <p className="phase-source">{pendingPhase ? "Saving phase…" : "Manually classified"}</p>}
    <div id={outputId} hidden={!expanded}>{expanded && <OutputView activity={activity} token={token} subscribeOutput={subscribeOutput} outputVersion={outputVersion} />}</div>
  </article>;
}
