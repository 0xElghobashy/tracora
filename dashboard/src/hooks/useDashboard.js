import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import { apiRequest, dashboardSocketUrl, errorMessage } from "../lib/api.js";
import { PHASES, newestFirst } from "../lib/format.js";

const initialState = {
  sessions: [], activities: [], settings: null, loading: true,
  connection: "connecting", error: "", pending: {}, outputVersion: 0,
};

function upsert(rows, row) {
  if (!row || row.id == null) return rows;
  const exists = rows.some((item) => item.id === row.id);
  return (exists ? rows.map((item) => item.id === row.id ? { ...item, ...row } : item) : [row, ...rows]).sort(newestFirst);
}

function applyEvent(state, event) {
  if (event.type === "session.updated") return { ...state, sessions: upsert(state.sessions, event.payload) };
  if (event.type === "activity.deleted") {
    const id = String(event.payload?.id ?? event.id);
    return { ...state, activities: state.activities.filter((item) => String(item.id) !== id) };
  }
  if (["activity.created", "activity.updated", "activity.phase_changed"].includes(event.type)) {
    return { ...state, activities: upsert(state.activities, event.payload) };
  }
  return state;
}

function reducer(state, action) {
  switch (action.type) {
    case "loading": return { ...state, loading: true, error: "" };
    case "snapshot": {
      const next = { ...state, ...action.data, loading: false, error: action.error };
      return action.events.reduce(applyEvent, next);
    }
    case "event": return applyEvent(state, action.event);
    case "connection": return { ...state, connection: action.value };
    case "error": return { ...state, error: action.value };
    case "pending": return { ...state, pending: { ...state.pending, [action.activityId]: action.phase } };
    case "settled": {
      const pending = { ...state.pending };
      delete pending[action.activityId];
      return { ...state, pending };
    }
    case "refresh-output": return { ...state, outputVersion: state.outputVersion + 1 };
    case "settings": {
      const value = action.value && typeof action.value === "object"
        ? action.value
        : { ...state.settings, redaction_patterns: action.value };
      return { ...state, settings: value, outputVersion: state.outputVersion + 1 };
    }
    default: return state;
  }
}

export function useDashboard(token) {
  const [state, dispatch] = useReducer(reducer, initialState);
  const [attempt, setAttempt] = useState(0);
  const socketRef = useRef(null);
  const syncRef = useRef(() => {});
  const pendingRef = useRef(new Map());
  const subscribersRef = useRef(new Set());
  const settingsVersion = useRef(0);

  useEffect(() => {
    if (!token) {
      dispatch({ type: "connection", value: "unauthenticated" });
      dispatch({ type: "snapshot", data: {}, events: [], error: "" });
      return;
    }
    let disposed = false;
    let retryTimer;
    let connectTimer;
    let retries = 0;
    let controller;
    let buffered = [];
    let synchronizing = false;

    function settle(id) {
      const request = pendingRef.current.get(id);
      if (!request) return;
      clearTimeout(request.timer);
      pendingRef.current.delete(id);
      dispatch({ type: "settled", activityId: request.activityId });
    }

    async function synchronize() {
      controller?.abort();
      const current = new AbortController();
      controller = current;
      synchronizing = true;
      const currentSettingsVersion = settingsVersion.current;
      dispatch({ type: "loading" });
      const resources = [
        ["sessions", "/api/sessions?limit=500"],
        ["activities", "/api/activities?limit=1000"],
        ["settings", "/api/settings"],
      ];
      const results = await Promise.allSettled(resources.map(async ([key, path]) => {
        const value = await apiRequest(path, token, { signal: current.signal });
        if (key === "settings" ? !value || typeof value.redaction_patterns !== "string" : !Array.isArray(value)) {
          throw new Error(`The backend returned an invalid ${key} response.`);
        }
        return value;
      }));
      if (disposed || current.signal.aborted) return;
      const data = {};
      const errors = [];
      results.forEach((result, index) => {
        const key = resources[index][0];
        if (result.status === "fulfilled") {
          if (key !== "settings" || currentSettingsVersion === settingsVersion.current) data[key] = result.value;
        } else errors.push(`${key}: ${errorMessage(result.reason)}`);
      });
      dispatch({ type: "snapshot", data, events: buffered, error: errors.join(" ") });
      buffered = [];
      synchronizing = false;
      dispatch({ type: "refresh-output" });
    }
    syncRef.current = synchronize;

    function scheduleReconnect() {
      if (disposed) return;
      dispatch({ type: "connection", value: "reconnecting" });
      const delay = Math.min(30000, 1000 * 2 ** Math.min(retries++, 5)) + Math.random() * 500;
      retryTimer = window.setTimeout(connect, delay);
    }

    function connect() {
      if (disposed) return;
      dispatch({ type: "connection", value: retries ? "reconnecting" : "connecting" });
      let socket;
      try {
        socket = new WebSocket(dashboardSocketUrl(token));
      } catch {
        scheduleReconnect();
        return;
      }
      socketRef.current = socket;
      // A connection attempt must eventually leave CONNECTING, even on a silent network.
      connectTimer = window.setTimeout(() => socket.close(), 10000);
      socket.onopen = () => {
        if (disposed) return;
        clearTimeout(connectTimer);
        retries = 0;
        dispatch({ type: "connection", value: "connected" });
        // Resnapshot after reconnect to recover events missed while disconnected.
        synchronize();
      };
      socket.onmessage = ({ data }) => {
        if (disposed) return;
        let event;
        try { event = JSON.parse(data); } catch { return; }
        if (!event || event.v !== 1 || typeof event.type !== "string" || !event.payload || typeof event.payload !== "object") return;
        if (event.type === "error") {
          settle(event.id);
          dispatch({ type: "error", value: typeof event.payload.detail === "string" ? event.payload.detail : "The server rejected the request." });
          return;
        }
        if (event.type === "activity.phase_changed") settle(event.id);
        if (event.type === "workspace.refresh") {
          syncRef.current();
          return;
        }
        if (event.type === "output.chunk") {
          for (const listener of subscribersRef.current) listener(event.payload);
          return;
        }
        if (synchronizing) buffered.push(event);
        dispatch({ type: "event", event });
      };
      socket.onerror = () => socket.close();
      socket.onclose = ({ code }) => {
        clearTimeout(connectTimer);
        if (disposed) return;
        socketRef.current = null;
        const hadPending = pendingRef.current.size > 0;
        for (const id of pendingRef.current.keys()) settle(id);
        if (hadPending) dispatch({ type: "error", value: "Connection lost before the phase change was confirmed. Reconnecting will refresh activities." });
        if (code === 4401 || code === 4403 || code === 1008) {
          dispatch({ type: "connection", value: "rejected" });
          dispatch({ type: "error", value: "Connection rejected. Use a valid dashboard token and open Tracora on localhost or 127.0.0.1." });
          return;
        }
        scheduleReconnect();
      };
    }

    synchronize();
    connect();
    return () => {
      disposed = true;
      controller?.abort();
      clearTimeout(retryTimer);
      clearTimeout(connectTimer);
      syncRef.current = () => {};
      const socket = socketRef.current;
      socketRef.current = null;
      if (socket) {
        socket.onopen = socket.onmessage = socket.onerror = socket.onclose = null;
        socket.close();
      }
      for (const id of pendingRef.current.keys()) settle(id);
    };
  }, [token, attempt]);

  const reassignPhase = useCallback((activityId, phase) => {
    const socket = socketRef.current;
    if (!PHASES.some((item) => item.id === phase)) return;
    if (!socket || socket.readyState !== WebSocket.OPEN) {
      dispatch({ type: "error", value: "Reconnect to the live feed before changing a phase." });
      return;
    }
    if ([...pendingRef.current.values()].some((request) => request.activityId === activityId)) return;
    const id = window.crypto?.randomUUID?.() || `phase-${Date.now()}-${Math.random().toString(36).slice(2)}`;
    try {
      socket.send(JSON.stringify({ v: 1, type: "activity.reassign_phase", id, ts: new Date().toISOString(), payload: { activity_id: activityId, phase } }));
      const timer = window.setTimeout(() => {
        pendingRef.current.delete(id);
        dispatch({ type: "settled", activityId });
        dispatch({ type: "error", value: "Phase change was not confirmed. Refreshing activities to check its status." });
        syncRef.current();
      }, 10000);
      pendingRef.current.set(id, { activityId, timer });
      dispatch({ type: "pending", activityId, phase });
    } catch {
      dispatch({ type: "error", value: "Could not send the phase change. Please reconnect and try again." });
    }
  }, []);

  const subscribeOutput = useCallback((listener) => {
    subscribersRef.current.add(listener);
    return () => subscribersRef.current.delete(listener);
  }, []);
  const refresh = useCallback(() => syncRef.current(), []);
  const reconnect = useCallback(() => setAttempt((value) => value + 1), []);
  const dismissError = useCallback(() => dispatch({ type: "error", value: "" }), []);
  const settingsSaved = useCallback((value) => {
    settingsVersion.current += 1;
    dispatch({ type: "settings", value });
  }, []);
  const createActivity = useCallback(async (payload) => {
    const activity = await apiRequest("/api/activities", token, {
      method: "POST", body: JSON.stringify(payload),
    });
    if (!activity || !Number.isInteger(activity.id)) throw new Error("The backend returned an invalid activity.");
    // The create response and activity.created event may arrive in either order.
    // Reducer upsert by database ID makes both deliveries idempotent.
    dispatch({ type: "event", event: { type: "activity.created", payload: activity } });
    return activity;
  }, [token]);

  const deleteActivity = useCallback(async (activity) => {
    dispatch({ type: "event", event: { type: "activity.deleted", payload: { id: activity.id } } });
    try {
      await apiRequest(`/api/activities/${encodeURIComponent(activity.id)}`, token, { method: "DELETE" });
    } catch (failure) {
      // Another open dashboard may have deleted it first; that is already the
      // desired state, so only restore on errors that do not mean "not found".
      if (failure.status !== 404) {
        dispatch({ type: "event", event: { type: "activity.created", payload: activity } });
        dispatch({ type: "error", value: errorMessage(failure) });
      }
    }
  }, [token]);

  return { ...state, reassignPhase, subscribeOutput, refresh, reconnect, dismissError, settingsSaved, createActivity, deleteActivity };
}
