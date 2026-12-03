import { PHASES, formatDate, formatTime, phaseOf } from "../lib/format.js";
import ActivityCard from "./ActivityCard.jsx";
import Icon from "./Icon.jsx";

export default function TimelineView({ activities, sessionMap, pending, ...cardProps }) {
  let previousDay;
  return <div className="timeline-view"><div className="timeline-heading"><Icon name="timeline" size={16} /><span>ACTIVITY TIMELINE</span><span>Newest first</span></div>
    <ol className="timeline-list">{activities.map((activity) => {
      const date = formatDate(activity.started_at);
      const showDate = date !== previousDay;
      previousDay = date;
      const phase = PHASES.find((item) => item.id === phaseOf(activity));
      return <li key={activity.id} className="timeline-item">
        {showDate && <div className="timeline-date">{date}</div>}
        <div className="timeline-row"><div className={`timeline-stamp phase-${phase.id}`}><time dateTime={activity.started_at}>{formatTime(activity.started_at)}</time><span><Icon name={phase.icon} size={13} />{phase.short}</span></div><div className={`timeline-marker phase-${phase.id}`}><i /></div><ActivityCard activity={activity} session={sessionMap.get(activity.session_id)} pendingPhase={pending[activity.id]} {...cardProps} /></div>
      </li>;
    })}</ol>
  </div>;
}
