import { useMemo, useState } from "react";
import { useOutput } from "../hooks/useOutput.js";
import { parseAnsi } from "../lib/ansi.js";
import Icon from "./Icon.jsx";

const DISPLAY_LIMIT = 200000;
const SOURCE_LABELS = { live: "Live", spool: "Spool", bash_history: "Bash History", zsh_history: "Zsh History" };

export default function OutputView({ activity, token, subscribeOutput, outputVersion, onDelete }) {
  const isNote = activity.command === "tracora note";
  const { chunks, loading, error, retry } = useOutput({ activityId: activity.id, token, subscribeOutput, outputVersion, status: activity.status });
  const [copyState, setCopyState] = useState("");
  const transcript = useMemo(() => {
    // Keep the latest output visible without creating an unbounded DOM tree.
    let text = "";
    let total = 0;
    for (let i = chunks.length - 1; i >= 0; i--) {
      total += chunks[i].data.length;
      if (text.length < DISPLAY_LIMIT) text = (chunks[i].data + text).slice(-DISPLAY_LIMIT);
    }
    return { text, truncated: total > DISPLAY_LIMIT };
  }, [chunks]);
  const segments = useMemo(() => isNote ? (transcript.text ? [{ text: transcript.text, style: {} }] : []) : parseAnsi(transcript.text), [transcript.text, isNote]);

  async function copyOutput() {
    try {
      await navigator.clipboard.writeText(segments.map((segment) => segment.text).join(""));
      setCopyState("Copied");
    } catch { setCopyState("Copy unavailable"); }
  }

  function requestDelete(event) {
    event.stopPropagation();
    if (window.confirm(`Delete this activity?\n\n${activity.command}`)) onDelete?.(activity);
  }

  return <section className="output-view" aria-label={`${isNote ? "Note" : "Terminal output"} for activity ${activity.id}`}>
    <div className="output-toolbar">
      <span><Icon name={isNote ? "file" : "terminal"} size={13} /> {isNote ? "Note" : "Terminal output"}<span className={`source-badge source-${activity.source || activity.ingestion_source || "live"}`}>{SOURCE_LABELS[activity.source || activity.ingestion_source] || "Live"}</span></span>
      <div className="flex items-center gap-2">
        {!isNote && activity.status === "running" && <span className="live-text"><i className="status-dot" /> Streaming</span>}
        <button type="button" className="icon-button small" onClick={copyOutput} disabled={!segments.length} aria-label={isNote ? "Copy displayed note" : "Copy displayed terminal output"} title={copyState || (isNote ? "Copy displayed note" : "Copy displayed output")}><Icon name={copyState === "Copied" ? "check" : "copy"} size={14} /></button>
        <button type="button" className="icon-button small danger-icon" onClick={requestDelete} aria-label={`Delete activity ${activity.id}`} title="Delete activity"><Icon name="close" size={14} /></button>
      </div>
    </div>
    {loading && <p className="output-message" role="status">{isNote ? "Loading note…" : "Loading output…"}</p>}
    {error && <div className="output-message text-amber-300" role="alert">{error} <button className="text-button" type="button" onClick={retry}>Retry</button></div>}
    {transcript.truncated && <p className="output-message">Showing the last 200,000 characters of {isNote ? "the note" : "output"}.</p>}
    {!loading && !error && !segments.length && <p className="output-message">{isNote ? "No note text available." : activity.status === "running" ? "Waiting for terminal output…" : "No output captured."}</p>}
    {segments.length > 0 && <pre className="terminal-output" style={isNote ? { whiteSpace: "pre-wrap", overflowWrap: "anywhere" } : undefined} tabIndex={0} aria-label={isNote ? "Saved note text" : "Captured terminal output"}><code>{segments.map((segment, index) => <span key={index} style={segment.style}>{segment.text}</span>)}</code></pre>}
    {Boolean(activity.truncated) && <p className="output-message">The agent marked this activity’s output as truncated.</p>}
    <span className="sr-only" role="status">{copyState}</span>
  </section>;
}
