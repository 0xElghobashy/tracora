import { useEffect, useRef, useState } from "react";
import { apiRequest, errorMessage } from "../lib/api.js";
import Icon from "./Icon.jsx";

const PHASES = [
  { id: "recon", label: "Recon" },
  { id: "testing", label: "Testing" },
  { id: "reporting", label: "Reporting" },
];

function suggestedPattern(tool) {
  const value = tool.trim().split(/\s+/).at(-1) || "";
  if (!value) return "";
  return `(?:^|\\s)${value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}(?:\\s|$)`;
}

function generatedName(tool) {
  const value = tool.trim().toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  return value ? `custom-${value}` : "";
}

export default function ClassificationRulesModal({ token, onClose, onSaved }) {
  const dialogRef = useRef(null);
  const [rules, setRules] = useState([]);
  const [loading, setLoading] = useState(true);
  const [loadFailed, setLoadFailed] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [editingName, setEditingName] = useState(null);
  const [tool, setTool] = useState("");
  const [name, setName] = useState("");
  const [phase, setPhase] = useState("recon");
  const [pattern, setPattern] = useState("");
  const [confidence, setConfidence] = useState("0.90");
  const [reclassify, setReclassify] = useState(false);
  const [patternEdited, setPatternEdited] = useState(false);
  const [nameEdited, setNameEdited] = useState(false);
  const [patternValidity, setPatternValidity] = useState({ status: "idle", message: "Type a pattern to validate it with Python's regex engine." });

  useEffect(() => {
    const dialog = dialogRef.current;
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    dialog.showModal();
    return () => {
      dialog.close();
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus();
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setLoadFailed(false);
    setError("");
    apiRequest("/api/classifier/rules", token, { signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return;
      if (!Array.isArray(result)) throw new Error("The backend returned an invalid classifier rule list.");
      setRules(result);
      setLoadFailed(false);
      setLoading(false);
    }).catch((failure) => {
      if (controller.signal.aborted) return;
      setError(errorMessage(failure));
      setLoadFailed(true);
      setLoading(false);
    });
    return () => controller.abort();
  }, [token, loadAttempt]);

  useEffect(() => {
    const value = pattern.trim();
    if (!value) {
      setPatternValidity({ status: "idle", message: "Type a pattern to validate it with Python's regex engine." });
      return undefined;
    }
    const controller = new AbortController();
    setPatternValidity({ status: "checking", message: "Checking Python regex syntax…" });
    const timer = window.setTimeout(() => {
      apiRequest("/api/classifier/rules/validate", token, {
        method: "POST", body: JSON.stringify({ pattern: value }), signal: controller.signal,
      }).then(() => {
        if (!controller.signal.aborted) setPatternValidity({ status: "valid", message: "Valid Python regular expression." });
      }).catch((failure) => {
        if (controller.signal.aborted) return;
        setPatternValidity({ status: failure.status === 422 ? "invalid" : "error", message: errorMessage(failure) });
      });
    }, 250);
    return () => { window.clearTimeout(timer); controller.abort(); };
  }, [pattern, token]);

  function resetForm() {
    setEditingName(null);
    setTool(""); setName(""); setPhase("recon"); setPattern("");
    setConfidence("0.90"); setReclassify(false); setPatternEdited(false); setNameEdited(false);
  }

  function editRule(rule) {
    setEditingName(rule.name);
    setTool(rule.tool || ""); setName(rule.name); setPhase(rule.phase);
    setPattern(rule.pattern); setConfidence(String(rule.confidence));
    setReclassify(false); setPatternEdited(true); setNameEdited(true); setError("");
  }

  function changeTool(value) {
    setTool(value);
    if (!patternEdited) setPattern(suggestedPattern(value));
    if (!nameEdited) setName(generatedName(value));
  }

  async function reloadRules() {
    const result = await apiRequest("/api/classifier/rules", token);
    setRules(result);
    setLoadFailed(false);
  }

  async function saveRule(event) {
    event.preventDefault();
    if (saving || loading || loadFailed) return;
    const ruleName = name.trim() || generatedName(tool);
    const numericConfidence = Number(confidence);
    if (!ruleName) { setError("Enter a rule name or tool / command name."); return; }
    if (!pattern.trim()) { setError("Enter a regular expression pattern."); return; }
    if (!Number.isFinite(numericConfidence) || numericConfidence < 0 || numericConfidence > 1) {
      setError("Confidence must be between 0 and 1."); return;
    }
    if (patternValidity.status !== "valid") { setError(patternValidity.message); return; }

    setSaving(true); setError("");
    const body = { name: ruleName, phase, pattern: pattern.trim(), tool: tool.trim() || null,
      confidence: numericConfidence, reclassify_existing: reclassify };
    try {
      await apiRequest(editingName ? `/api/classifier/rules/${encodeURIComponent(editingName)}` : "/api/classifier/rules", token, {
        method: editingName ? "PUT" : "POST", body: JSON.stringify(body),
      });
      await reloadRules();
      resetForm();
      onSaved();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setSaving(false); }
  }

  async function deleteRule(rule) {
    if (!window.confirm(`Delete classifier rule “${rule.name}”?`)) return;
    setSaving(true); setError("");
    try {
      await apiRequest(`/api/classifier/rules/${encodeURIComponent(rule.name)}`, token, { method: "DELETE" });
      setRules((current) => current.filter((item) => item.name !== rule.name));
      if (editingName === rule.name) resetForm();
      onSaved();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setSaving(false); }
  }

  async function moveRule(rule, offset) {
    const index = rules.findIndex((item) => item.name === rule.name);
    const position = index + offset;
    if (position < 0 || position >= rules.length || saving) return;
    setSaving(true); setError("");
    try {
      await apiRequest(`/api/classifier/rules/${encodeURIComponent(rule.name)}`, token, {
        method: "PUT", body: JSON.stringify({ position }),
      });
      await reloadRules();
      onSaved();
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setSaving(false); }
  }

  const invalidPattern = patternValidity.status === "invalid";

  return <dialog ref={dialogRef} className="settings-modal rules-modal" aria-labelledby="rules-title" onCancel={(event) => { event.preventDefault(); if (!saving) onClose(); }} onClick={(event) => { if (event.target === event.currentTarget && !saving) onClose(); }}>
    <section className="modal-surface">
      <header className="modal-header"><span className="modal-icon"><Icon name="layers" size={21} /></span><div><p className="eyebrow">WORKSPACE CLASSIFICATION</p><h2 id="rules-title">Classification Rules</h2></div><button type="button" className="icon-button" aria-label="Close classification rules" disabled={saving} onClick={onClose}><Icon name="close" /></button></header>
      <div className="modal-body rules-modal-body">
        <p>Rules match in priority order. The first matching rule classifies each new command.</p>
        <div className="rules-table-wrap"><table className="rules-table"><thead><tr><th>Priority</th><th>Rule name</th><th>Phase</th><th>Tool</th><th>Regex pattern</th><th>Confidence</th><th><span className="sr-only">Actions</span></th></tr></thead><tbody>
          {rules.map((rule, index) => <tr key={rule.name}>
            <td className="rule-priority">{index + 1}<div className="rule-order-buttons"><button type="button" aria-label={`Move ${rule.name} up`} disabled={saving || index === 0} onClick={() => moveRule(rule, -1)}><Icon name="up" size={12} /></button><button type="button" aria-label={`Move ${rule.name} down`} disabled={saving || index === rules.length - 1} onClick={() => moveRule(rule, 1)}><Icon name="down" size={12} /></button></div></td>
            <td className="rule-name">{rule.name}</td><td><span className={`rule-phase phase-${rule.phase}`}>{PHASES.find((item) => item.id === rule.phase)?.label || rule.phase}</span></td><td>{rule.tool || "—"}</td><td><code className="rule-pattern" title={rule.pattern}>{rule.pattern}</code></td><td>{Number(rule.confidence).toFixed(2)}</td>
            <td className="rule-row-actions"><button type="button" className="icon-button small" aria-label={`Edit ${rule.name}`} disabled={saving} onClick={() => editRule(rule)}><Icon name="edit" size={14} /></button><button type="button" className="icon-button small danger-icon" aria-label={`Delete ${rule.name}`} disabled={saving} onClick={() => deleteRule(rule)}><Icon name="trash" size={14} /></button></td>
          </tr>)}
        </tbody></table>{loading && <p className="rules-empty" role="status">Loading classifier rules…</p>}{!loading && !loadFailed && !rules.length && <p className="rules-empty">No classifier rules configured.</p>}</div>

        <form className="rule-form" onSubmit={saveRule}>
          <div className="rule-form-heading"><div><p className="eyebrow">{editingName ? "EDIT RULE" : "NEW PRIORITY RULE"}</p><h3>{editingName ? `Editing ${editingName}` : "Add a rule"}</h3></div>{editingName && <button type="button" className="text-button" disabled={saving} onClick={resetForm}>Cancel edit</button>}</div>
          <div className="rule-form-grid">
            <div className="manual-field"><label htmlFor="rule-tool">Tool / command name</label><input id="rule-tool" value={tool} onChange={(event) => changeTool(event.target.value)} placeholder="e.g. hydra" maxLength={128} autoComplete="off" disabled={saving} /></div>
            <div className="manual-field"><label htmlFor="rule-name">Rule name</label><input id="rule-name" value={name} onChange={(event) => { setName(event.target.value); setNameEdited(true); }} placeholder={generatedName(tool) || "custom-tool-name"} maxLength={128} disabled={saving} /></div>
            <div className="manual-field"><label htmlFor="rule-phase">Target phase</label><select id="rule-phase" value={phase} onChange={(event) => setPhase(event.target.value)} disabled={saving}>{PHASES.map((item) => <option value={item.id} key={item.id}>{item.label}</option>)}</select></div>
            <div className="manual-field"><label htmlFor="rule-confidence">Confidence</label><input id="rule-confidence" type="number" min="0" max="1" step="0.01" value={confidence} onChange={(event) => setConfidence(event.target.value)} disabled={saving} /></div>
          </div>
          <div className="manual-field rule-pattern-field"><label htmlFor="rule-pattern">Regex pattern <span>PYTHON REGEX · CASE INSENSITIVE</span></label><input id="rule-pattern" className="rule-pattern-input" value={pattern} onChange={(event) => { setPattern(event.target.value); setPatternEdited(true); }} placeholder="(?:^|\\s)hydra(?:\\s|$)" maxLength={2048} spellCheck={false} disabled={saving} aria-invalid={invalidPattern} /><p className={`rule-pattern-feedback ${invalidPattern ? "invalid" : ""}`} role="status">{patternValidity.message}</p></div>
          <label className="defaults-toggle rule-reclassify"><input type="checkbox" checked={reclassify} onChange={(event) => setReclassify(event.target.checked)} disabled={saving} /><span><strong>Apply to existing uncategorized activities</strong><span>Re-evaluate eligible saved activities with the updated rule order.</span></span></label>
          {error && <div className="modal-error" role="alert"><Icon name="alert" size={17} /><span>{error}</span>{loadFailed && <button type="button" className="text-button" onClick={() => setLoadAttempt((value) => value + 1)}>Retry</button>}</div>}
          <div className="rule-form-actions"><button type="submit" className="button primary" disabled={saving || loading || loadFailed || patternValidity.status !== "valid"}>{saving ? <><Icon name="refresh" className="animate-spin" size={15} />Saving…</> : <><Icon name={editingName ? "check" : "plus"} size={15} />{editingName ? "Save rule" : "Add rule"}</>}</button></div>
        </form>
      </div>
      <footer className="modal-footer"><button type="button" className="button secondary" disabled={saving} onClick={onClose}>Done</button></footer>
    </section>
  </dialog>;
}
