import { useEffect, useState } from "react";
import { apiRequest, errorMessage } from "../lib/api.js";

export function useOutput({ activityId, token, subscribeOutput, outputVersion, status }) {
  const [state, setState] = useState({ chunks: [], loading: true, error: "" });
  const [retry, setRetry] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    const live = new Map();
    let timer;
    let chunks = new Map();
    let loaded = false;
    let failed = false;

    setState({ chunks: [], loading: true, error: "" });
    function publish() {
      timer = undefined;
      if (!controller.signal.aborted) {
        setState({ chunks: [...chunks.values()].sort((a, b) => a.seq - b.seq), loading: !loaded, error: failed ? "Output could not be loaded. Retry to recover the full transcript." : "" });
      }
    }
    // Subscribe before fetching; sequence IDs reconcile live chunks with the snapshot.
    const unsubscribe = subscribeOutput((chunk) => {
      if (chunk.activity_id !== activityId || typeof chunk.data !== "string" || !Number.isInteger(chunk.seq)) return;
      live.set(chunk.seq, chunk);
      chunks.set(chunk.seq, chunk);
      if (loaded && !timer) timer = window.setTimeout(publish, 100);
    });

    apiRequest(`/api/activities/${encodeURIComponent(activityId)}/output`, token, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        if (!Array.isArray(result)) throw new Error("The backend returned an invalid output response.");
        chunks = new Map(result.filter((chunk) => typeof chunk.data === "string" && Number.isInteger(chunk.seq)).map((chunk) => [chunk.seq, chunk]));
        for (const [seq, chunk] of live) chunks.set(seq, chunk);
        loaded = true;
        publish();
      })
      .catch((error) => {
        if (controller.signal.aborted) return;
        loaded = true;
        failed = true;
        setState({ chunks: [...chunks.values()].sort((a, b) => a.seq - b.seq), loading: false, error: errorMessage(error) });
      });

    return () => {
      controller.abort();
      unsubscribe();
      clearTimeout(timer);
    };
  }, [activityId, token, subscribeOutput, outputVersion, status, retry]);

  return { ...state, retry: () => setRetry((value) => value + 1) };
}
