import { useEffect, useRef, useState } from "react";
import { errorMessage } from "../lib/api.js";
import { PHASES, sessionLabel } from "../lib/format.js";
import Icon from "./Icon.jsx";

const MAX_OUTPUT_BYTES = 64 * 1024;

export default function AddActivityModal({ sessions, selectedSessionId, initialPhase, createActivity, onClose, onCreated }) {
  const dialogRef = useRef(null);
  const commandRef = useRef(null);
  const [command, setCommand] = useState("");
  const [phase, setPhase] = useState(PHASES.some((item) => item.id === initialPhase) ? initialPhase : "uncategorized");
  const [sessionId, setSessionId] = useState(selectedSessionId || "");
  const [cwd, setCwd] = useState("dashboard");
  const [output, setOutput] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    const dialog = dialogRef.current;
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    dialog.showModal();
    commandRef.current?.focus();
    return () => {
      dialog.close();
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus();
    };
  }, []);

  async function submit(event) {
    event.preventDefault();
    if (saving) return;
    if (!command.trim()) {
      setError("Enter a command or note before adding this activity.");
      commandRef.current?.focus();
      return;
    }
    if (new TextEncoder().encode(output).byteLength > MAX_OUTPUT_BYTES) {
      setError("Output and evidence must be no larger than 64 KiB when encoded as UTF-8.");
      return;
    }
    setSaving(true);
    setError("");
    const payload = { command: command.trim(), phase, cwd: cwd.trim() || "dashboard" };
    if (sessionId) payload.session_id = sessionId;
    if (output) payload.output = output;
    try {
      const activity = await createActivity(payload);
      onCreated(activity);
      onClose();
    } catch (failure) {
      setError(errorMessage(failure));
      setSaving(false);
    }
  }

  return <dialog ref={dialogRef} className="settings-modal manual-activity-modal" aria-labelledby="add-activity-title" aria-describedby="add-activity-description" onCancel={(event) => { event.preventDefault(); if (!saving) onClose(); }} onClick={(event) => { if (event.target === event.currentTarget && !saving) onClose(); }}>
    <form onSubmit={submit} className="modal-surface">
      <header className="modal-header"><span className="modal-icon"><Icon name="terminal" size={21} /></span><div><p className="eyebrow">WORKSPACE ACTIVITY</p><h2 id="add-activity-title">Add activity</h2></div><button type="button" className="icon-button" aria-label="Close add activity dialog" disabled={saving} onClick={onClose}><Icon name="close" /></button></header>
      <div className="modal-body manual-activity-body">
        <p id="add-activity-description">Add a command, finding, or piece of evidence directly to your operation. It won’t run in a terminal.</p>
        <div className="manual-field"><label htmlFor="manual-command">Command or note <span>REQUIRED</span></label><input ref={commandRef} id="manual-command" type="text" value={command} onChange={(event) => setCommand(event.target.value)} placeholder="nmap -sV 10.10.10.5 or a finding summary" maxLength={4096} autoComplete="off" required disabled={saving} /></div>
        <div className="manual-field-grid"><div className="manual-field"><label htmlFor="manual-phase">Target phase</label><select id="manual-phase" value={phase} onChange={(event) => setPhase(event.target.value)} disabled={saving}>{PHASES.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}</select></div><div className="manual-field"><label htmlFor="manual-session">Session</label><select id="manual-session" value={sessionId} onChange={(event) => setSessionId(event.target.value)} disabled={saving}><option value="">Manual / Dashboard</option>{sessions.map((session) => <option key={session.id} value={session.id}>{sessionLabel(session)}{session.status === "closed" ? " · closed" : ""}</option>)}</select></div></div>
        <div className="manual-field"><label htmlFor="manual-cwd">Working directory <span>OPTIONAL</span></label><input id="manual-cwd" type="text" value={cwd} onChange={(event) => setCwd(event.target.value)} placeholder="/workspace/target" maxLength={4096} autoComplete="off" disabled={saving} /></div>
        <div className="manual-field"><label htmlFor="manual-output">Command output or evidence <span>OPTIONAL · 64 KiB MAX</span></label><textarea id="manual-output" value={output} onChange={(event) => setOutput(event.target.value)} placeholder="Paste command output, observations, or evidence…" rows={5} spellCheck={false} disabled={saving} /></div>
        <p className="manual-output-help"><Icon name="shield" size={14} /> Output is redacted when displayed and rendered as safe terminal text. The command is recorded, never executed.</p>
        {error && <div className="modal-error" role="alert"><Icon name="alert" size={17} /><span>{error}</span></div>}
      </div>
      <footer className="modal-footer"><button type="button" className="button secondary" disabled={saving} onClick={onClose}>Cancel</button><button type="submit" className="button primary" disabled={saving || !command.trim()}>{saving ? <><Icon name="refresh" className="animate-spin" size={15} />Adding…</> : <><Icon name="plus" size={16} />Add activity</>}</button></footer>
    </form>
  </dialog>;
}
