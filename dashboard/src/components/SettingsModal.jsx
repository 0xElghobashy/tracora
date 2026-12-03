import { useEffect, useRef, useState } from "react";
import { apiRequest, errorMessage } from "../lib/api.js";
import Icon from "./Icon.jsx";

function prettyPatterns(value) {
  if (!value) return "[]";
  try { return JSON.stringify(JSON.parse(value), null, 2); } catch { return value; }
}

export default function SettingsModal({ token, settings, onSaved, onClose }) {
  const dialogRef = useRef(null);
  const saveController = useRef(null);
  const [value, setValue] = useState(() => prettyPatterns(settings?.redaction_patterns));
  const [original, setOriginal] = useState(() => prettyPatterns(settings?.redaction_patterns));
  const [useDefaults, setUseDefaults] = useState(!settings?.redaction_patterns);
  const [originalDefaults, setOriginalDefaults] = useState(!settings?.redaction_patterns);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [loadFailed, setLoadFailed] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    dialog.showModal();
    return () => {
      saveController.current?.abort();
      dialog.close();
      document.body.style.overflow = previousOverflow;
      previousFocus?.focus();
    };
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError("");
    setLoadFailed(false);
    apiRequest("/api/settings", token, { signal: controller.signal }).then((result) => {
      if (controller.signal.aborted) return;
      if (typeof result?.redaction_patterns !== "string") throw new Error("Invalid settings response.");
      const text = prettyPatterns(result.redaction_patterns);
      setValue(text);
      setOriginal(text);
      setUseDefaults(!result.redaction_patterns);
      setOriginalDefaults(!result.redaction_patterns);
      setLoading(false);
    }).catch((failure) => {
      if (controller.signal.aborted) return;
      setError(errorMessage(failure));
      setLoadFailed(true);
      setLoading(false);
    });
    return () => controller.abort();
  }, [token, loadAttempt]);

  async function save(event) {
    event.preventDefault();
    if (loading || loadFailed || saving) return;
    let patterns;
    try {
      patterns = useDefaults ? [] : JSON.parse(value || "[]");
      if (!Array.isArray(patterns) || !patterns.every((pattern) => typeof pattern === "string")) throw new Error();
    } catch {
      setError("Enter a valid JSON array of regular expression strings.");
      return;
    }
    const controller = new AbortController();
    saveController.current = controller;
    setSaving(true);
    setError("");
    try {
      // Python's regex engine validates patterns on the backend.
      const result = await apiRequest("/api/settings/redaction_patterns", token, {
        method: "PUT", body: JSON.stringify({ value: useDefaults ? "" : JSON.stringify(patterns) }), signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      onSaved(result.value);
      onClose();
    } catch (failure) {
      if (!controller.signal.aborted) { setError(errorMessage(failure)); setSaving(false); }
    }
  }

  return <dialog ref={dialogRef} className="settings-modal" aria-labelledby="settings-title" aria-describedby="settings-description" onCancel={(event) => { event.preventDefault(); if (!saving) onClose(); }} onClick={(event) => { if (event.target === event.currentTarget && !saving) onClose(); }}>
    <form onSubmit={save} className="modal-surface">
      <header className="modal-header"><span className="modal-icon"><Icon name="settings" size={21} /></span><div><p className="eyebrow">WORKSPACE SETTINGS</p><h2 id="settings-title">Output redaction</h2></div><button type="button" className="icon-button" aria-label="Close settings" disabled={saving} onClick={onClose}><Icon name="close" /></button></header>
      <div className="modal-body">
        <p id="settings-description">Choose which patterns mask sensitive values in captured terminal output.</p>
        <label className="defaults-toggle"><input type="checkbox" checked={useDefaults} onChange={(event) => setUseDefaults(event.target.checked)} disabled={loading || loadFailed || saving} /><span><strong>Use built-in patterns</strong><span>Mask common secrets and email addresses.</span></span></label>
        <div className="settings-field-heading"><label htmlFor="redaction-patterns">Redaction patterns</label><span>JSON ARRAY</span></div>
        <textarea id="redaction-patterns" value={value} onChange={(event) => setValue(event.target.value)} disabled={useDefaults || loading || saving || loadFailed} spellCheck={false} autoCapitalize="off" autoCorrect="off" rows={7} aria-describedby="patterns-help" aria-invalid={Boolean(error) && !loadFailed} />
        <p id="patterns-help" className="field-help">Custom patterns replace the built-in patterns. Enter Python regular expressions as JSON strings, escaping backslashes twice. An empty array <code>[]</code> disables redaction.</p>
        <details className="pattern-example"><summary>View an example</summary><pre>{'[\n  "internal-[A-Za-z0-9]+",\n  "client_id=\\\\S+"\n]'}</pre></details>
        <div className="settings-note"><Icon name="shield" size={17} /><p>Patterns are applied to API output and the live feed. Saving refreshes open output panels. Stored raw captures are unchanged.</p></div>
        {loading && <p role="status" className="text-sm text-slate-400">Loading current settings…</p>}
        {error && <div className="modal-error" role="alert"><Icon name="alert" size={17} /><span>{error}</span>{loadFailed && <button type="button" className="text-button" onClick={() => setLoadAttempt((value) => value + 1)}>Retry</button>}</div>}
      </div>
      <footer className="modal-footer"><button type="button" className="button secondary" disabled={saving} onClick={onClose}>Cancel</button><button type="submit" className="button primary" disabled={loading || loadFailed || saving || (useDefaults === originalDefaults && (useDefaults || value === original))}>{saving ? <><Icon name="refresh" className="animate-spin" size={15} />Saving…</> : <><Icon name="check" size={15} />Save changes</>}</button></footer>
    </form>
  </dialog>;
}
