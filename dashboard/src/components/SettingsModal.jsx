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
  const [recovery, setRecovery] = useState({ recovery_mode: "recover_all", history_import_sources: ["spool", "bash", "zsh"], history_import_scope: "count", history_import_limit: 50 });
  const [originalRecovery, setOriginalRecovery] = useState(null);
  const [pendingSpool, setPendingSpool] = useState(0);
  const [syncing, setSyncing] = useState(false);
  const [syncMessage, setSyncMessage] = useState("");
  const [statusAttempt, setStatusAttempt] = useState(0);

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
      const recoverySettings = {
        recovery_mode: result.recovery_mode || "recover_all",
        history_import_sources: Array.isArray(result.history_import_sources) ? result.history_import_sources : ["spool", "bash", "zsh"],
        history_import_scope: result.history_import_scope || "count",
        history_import_limit: Number(result.history_import_limit) > 0 ? Number(result.history_import_limit) : 50,
      };
      setRecovery(recoverySettings);
      setOriginalRecovery(recoverySettings);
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
    const controller = new AbortController();
    apiRequest("/api/recovery/status", token, { signal: controller.signal }).then((result) => {
      if (!controller.signal.aborted) setPendingSpool(Number(result.pending_spool_events) || 0);
    }).catch(() => {});
    return () => controller.abort();
  }, [token, statusAttempt]);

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
      let savedPatterns = useDefaults ? "" : JSON.stringify(patterns);
      const redactionChanged = useDefaults !== originalDefaults || (!useDefaults && value !== original);
      if (redactionChanged) {
        // Python's regex engine validates patterns on the backend.
        const result = await apiRequest("/api/settings/redaction_patterns", token, {
          method: "PUT", body: JSON.stringify({ value: savedPatterns }), signal: controller.signal,
        });
        savedPatterns = result.value;
      }
      if (JSON.stringify(recovery) !== JSON.stringify(originalRecovery)) {
        await apiRequest("/api/settings", token, {
          method: "PUT", body: JSON.stringify(recovery), signal: controller.signal,
        });
      }
      if (controller.signal.aborted) return;
      onSaved({ redaction_patterns: savedPatterns, ...recovery });
      onClose();
    } catch (failure) {
      if (!controller.signal.aborted) { setError(errorMessage(failure)); setSaving(false); }
    }
  }

  function toggleSource(source, checked) {
    setRecovery((current) => ({
      ...current,
      history_import_sources: checked
        ? [...new Set([...current.history_import_sources, source])]
        : current.history_import_sources.filter((item) => item !== source),
    }));
  }

  async function syncNow() {
    if (syncing || saving) return;
    setSyncing(true);
    setSyncMessage("");
    try {
      if (JSON.stringify(recovery) !== JSON.stringify(originalRecovery)) {
        const saved = await apiRequest("/api/settings", token, {
          method: "PUT", body: JSON.stringify(recovery),
        });
        const next = {
          recovery_mode: saved.recovery_mode,
          history_import_sources: saved.history_import_sources,
          history_import_scope: saved.history_import_scope,
          history_import_limit: saved.history_import_limit,
        };
        setRecovery(next);
        setOriginalRecovery(next);
      }
      const result = await apiRequest("/api/recovery/sync", token, { method: "POST", body: JSON.stringify({}) });
      setPendingSpool(Number(result.pending_spool_events) || 0);
      const total = Number(result.imported?.bash || 0) + Number(result.imported?.zsh || 0);
      setSyncMessage(result.workspace_reset ? "Workspace reset. New activity will be kept from now on." : `Sync complete · ${total} history command${total === 1 ? "" : "s"} imported · ${Number(result.pending_spool_events) || 0} spool event${Number(result.pending_spool_events) === 1 ? "" : "s"} pending.`);
      setStatusAttempt((attempt) => attempt + 1);
    } catch (failure) { setError(errorMessage(failure)); }
    finally { setSyncing(false); }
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
        <section className="recovery-settings" aria-labelledby="recovery-settings-title">
          <div className="recovery-heading"><div><p className="eyebrow">RECOVERY &amp; HISTORY</p><h3 id="recovery-settings-title">Session Recovery &amp; History Import</h3></div><span className="spool-count" role="status"><Icon name="refresh" size={13} />{pendingSpool} pending spool {pendingSpool === 1 ? "item" : "items"}</span></div>
          <fieldset className="recovery-fieldset"><legend>Reconnect / startup behavior</legend>
            <label className="recovery-option"><input type="radio" name="recovery-mode" value="recover_all" checked={recovery.recovery_mode === "recover_all"} onChange={() => setRecovery((current) => ({ ...current, recovery_mode: "recover_all" }))} disabled={loading || saving} /><span><strong>Recover offline commands</strong><small>Drain the agent spool and allow shell history imports.</small></span></label>
            <label className="recovery-option"><input type="radio" name="recovery-mode" value="new_only_keep_db" checked={recovery.recovery_mode === "new_only_keep_db"} onChange={() => setRecovery((current) => ({ ...current, recovery_mode: "new_only_keep_db" }))} disabled={loading || saving} /><span><strong>Capture new commands only</strong><small>Discard offline backlog and keep existing dashboard history.</small></span></label>
            <label className="recovery-option"><input type="radio" name="recovery-mode" value="new_only_clear_db" checked={recovery.recovery_mode === "new_only_clear_db"} onChange={() => setRecovery((current) => ({ ...current, recovery_mode: "new_only_clear_db" }))} disabled={loading || saving} /><span><strong>Capture new commands only · Start fresh</strong><small>On sync or startup, discard backlog and clear saved activities.</small></span></label>
          </fieldset>
          <div className="recovery-subsection"><p className="settings-subtitle">Import sources</p>
            <label className="source-option"><input type="checkbox" checked={recovery.history_import_sources.includes("spool")} onChange={(event) => toggleSource("spool", event.target.checked)} disabled={loading || saving} /><span>Agent Spool</span></label>
            <label className="source-option"><input type="checkbox" checked={recovery.history_import_sources.includes("bash")} onChange={(event) => toggleSource("bash", event.target.checked)} disabled={loading || saving} /><span>Bash History <code>~/.bash_history</code></span></label>
            <label className="source-option"><input type="checkbox" checked={recovery.history_import_sources.includes("zsh")} onChange={(event) => toggleSource("zsh", event.target.checked)} disabled={loading || saving} /><span>Zsh History <code>~/.zsh_history</code></span></label>
          </div>
          <div className="history-limit-row"><div><p className="settings-subtitle">History import limit</p><p className="field-help">Choose how many recent shell-history commands to import.</p></div><div className="history-scope-controls"><label><input type="radio" name="history-scope" checked={recovery.history_import_scope === "count" || recovery.history_import_scope === "last_n"} onChange={() => setRecovery((current) => ({ ...current, history_import_scope: "count" }))} disabled={loading || saving} />Last N</label><input aria-label="History command limit" type="number" min="1" step="1" value={recovery.history_import_limit} onChange={(event) => setRecovery((current) => ({ ...current, history_import_limit: Number(event.target.value) }))} disabled={loading || saving || recovery.history_import_scope === "all"} /><label><input type="radio" name="history-scope" checked={recovery.history_import_scope === "all"} onChange={() => setRecovery((current) => ({ ...current, history_import_scope: "all" }))} disabled={loading || saving} />All commands</label></div></div>
          <div className="recovery-actions"><button type="button" className="button secondary" onClick={syncNow} disabled={loading || loadFailed || saving || syncing}><Icon name={syncing ? "refresh" : "download"} size={15} className={syncing ? "animate-spin" : ""} />{syncing ? "Syncing…" : "Sync / Import Now"}</button></div>
          {syncMessage && <p className="recovery-sync-message" role="status">{syncMessage}</p>}
        </section>
        {loading && <p role="status" className="text-sm text-slate-400">Loading current settings…</p>}
        {error && <div className="modal-error" role="alert"><Icon name="alert" size={17} /><span>{error}</span>{loadFailed && <button type="button" className="text-button" onClick={() => setLoadAttempt((value) => value + 1)}>Retry</button>}</div>}
      </div>
      <footer className="modal-footer"><button type="button" className="button secondary" disabled={saving || syncing} onClick={onClose}>Cancel</button><button type="submit" className="button primary" disabled={loading || loadFailed || saving || syncing || (useDefaults === originalDefaults && (useDefaults || value === original) && JSON.stringify(recovery) === JSON.stringify(originalRecovery))}>{saving ? <><Icon name="refresh" className="animate-spin" size={15} />Saving…</> : <><Icon name="check" size={15} />Save Settings</>}</button></footer>
    </form>
  </dialog>;
}
