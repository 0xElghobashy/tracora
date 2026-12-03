import { useMemo, useState } from "react";
import { useOutput } from "../hooks/useOutput.js";
import { parseAnsi } from "../lib/ansi.js";
import Icon from "./Icon.jsx";

const DISPLAY_LIMIT = 200000;

export default function OutputView({ activity, token, subscribeOutput, outputVersion }) {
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
  const segments = useMemo(() => parseAnsi(transcript.text), [transcript.text]);

  async function copyOutput() {
    try {
      await navigator.clipboard.writeText(segments.map((segment) => segment.text).join(""));
      setCopyState("Copied");
    } catch { setCopyState("Copy unavailable"); }
  }

  return <section className="output-view" aria-label={`Terminal output for activity ${activity.id}`}>
    <div className="output-toolbar">
      <span><Icon name="terminal" size={13} /> Terminal output</span>
      <div className="flex items-center gap-2">
        {activity.status === "running" && <span className="live-text"><i className="status-dot" /> Streaming</span>}
        <button type="button" className="icon-button small" onClick={copyOutput} disabled={!segments.length} aria-label="Copy displayed terminal output" title={copyState || "Copy displayed output"}><Icon name={copyState === "Copied" ? "check" : "copy"} size={14} /></button>
      </div>
    </div>
    {loading && <p className="output-message" role="status">Loading output…</p>}
    {error && <div className="output-message text-amber-300" role="alert">{error} <button className="text-button" type="button" onClick={retry}>Retry</button></div>}
    {transcript.truncated && <p className="output-message">Showing the last 200,000 characters of output.</p>}
    {!loading && !error && !segments.length && <p className="output-message">{activity.status === "running" ? "Waiting for terminal output…" : "No output captured."}</p>}
    {segments.length > 0 && <pre className="terminal-output" tabIndex={0} aria-label="Captured terminal output"><code>{segments.map((segment, index) => <span key={index} style={segment.style}>{segment.text}</span>)}</code></pre>}
    {Boolean(activity.truncated) && <p className="output-message">The agent marked this activity’s output as truncated.</p>}
    <span className="sr-only" role="status">{copyState}</span>
  </section>;
}
