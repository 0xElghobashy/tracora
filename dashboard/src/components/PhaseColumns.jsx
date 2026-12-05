import { PHASES, phaseOf } from "../lib/format.js";
import ActivityCard from "./ActivityCard.jsx";
import Icon from "./Icon.jsx";

export default function PhaseColumns({ activities, sessionMap, pending, phaseFilter, onAddActivity, ...cardProps }) {
  const phases = PHASES.filter((phase) => phaseFilter === "all" || phase.id === phaseFilter);
  return <div className={`phase-columns ${phases.length === 1 ? "single-phase" : ""}`}>
    {phases.map((phase) => {
      const items = activities.filter((activity) => phaseOf(activity) === phase.id);
      return <section className={`phase-column phase-${phase.id}`} key={phase.id} aria-label={`${phase.label} activities`}>
        <header className="column-header"><span className="phase-icon"><Icon name={phase.icon} size={16} /></span><h2>{phase.label}</h2><span className="column-count">{items.length}</span><span className="column-line" /><button type="button" className="column-add-button" onClick={() => onAddActivity(phase.id)} aria-label={`Add activity to ${phase.label}`} title={`Add activity to ${phase.label}`}><Icon name="plus" size={14} /></button></header>
        <p className="column-description">{phase.description}</p>
        <div className="column-cards">{items.map((activity) => <ActivityCard key={activity.id} activity={activity} session={sessionMap.get(activity.session_id)} pendingPhase={pending[activity.id]} {...cardProps} />)}</div>
        {!items.length && <div className="column-empty"><Icon name={phase.icon} size={23} /><p>No {phase.short.toLowerCase()} activity</p><span>Commands appear here as they’re classified.</span></div>}
      </section>;
    })}
  </div>;
}
