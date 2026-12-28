/* ==========================================================================
   DARK CODEX: BLACK GENESIS — Central Frontend State Store
   - One source of truth for: backend connection, AI core state, module
     states, active processing, errors and performance data.
   - Reads real backend data from /api/system-status (read-only endpoint).
   - No random or fake values. Missing values stay null and render as N/A.
   - Auto-reconnect with backoff, OFFLINE state on connection loss,
     pauses polling when the tab is hidden (4 GB RAM friendly).
   ========================================================================== */

(function () {
  'use strict';

  var POLL_MS = 4000;
  var RECONNECT_MIN_MS = 2000;
  var RECONNECT_MAX_MS = 10000;
  var ENDPOINT = '/api/system-status';

  var store = {
    connection: 'connecting',   // 'connecting' | 'online' | 'offline'
    backendConnected: false,
    aiCore: null,               // { state, raw_state, running, uptime_s, ... }
    modules: [],                // [{ id, name, state, ... }]
    moduleStates: {},           // { codex_id: 'OPERATIONAL' | ... }
    processing: null,           // { active, active_tasks, active_count, ... }
    errors: null,               // { last_error, engine_last_error, module_errors, total_failed }
    performance: null,          // { cpu_percent, memory_used_percent, uptime_s, ... }
    eyeState: 'UNKNOWN',
    snapshot: null,             // last full raw payload (legacy-compatible shape)
    lastUpdated: null,          // ISO timestamp from the last real snapshot
    lastAttemptAt: null,
    lastError: null,
    reconnectDelay: RECONNECT_MIN_MS,
    pollTimer: null,
    started: false,
    listeners: []
  };

  /* ---------------------------------------------------------------------
   * State selectors
   * ------------------------------------------------------------------- */

  // Cross-page chat activity flag (localStorage), set by ascension-chat.js while an AI reply runs.
  function readChatProcessing() {
    try {
      var raw = window.localStorage ? window.localStorage.getItem('dnc_chat_processing') : null;
      if (!raw) return false;
      var flag = JSON.parse(raw);
      return Boolean(flag && flag.active && flag.until && Date.now() < Number(flag.until));
    } catch (e) {
      return false;
    }
  }

  function writeChatProcessing(active) {
    try {
      if (!window.localStorage) return;
      if (active) {
        window.localStorage.setItem('dnc_chat_processing', JSON.stringify({
          active: true,
          until: Date.now() + 45000
        }));
      } else {
        window.localStorage.removeItem('dnc_chat_processing');
      }
    } catch (e) {}
  }

  function computeEyeState(snap) {
    if (!snap || store.connection !== 'online') return 'OFFLINE';
    var ai = snap.ai_core || {};
    var raw = ai.raw_state || (snap.engine && snap.engine.state) || 'unknown';
    if (raw === 'failed' || raw === 'degraded') return 'ERROR';
    if (raw === 'stopped' || raw === 'shutting_down') return 'UNKNOWN';
    if (raw !== 'operational') return 'UNKNOWN';

    if (snap.processing && snap.processing.active) return 'PROCESSING';
    if (readChatProcessing()) return 'PROCESSING';

    var learningIds = ['neural_evolution', 'deep_void', 'forbidden_vault'];
    var modules = snap.modules || [];
    for (var i = 0; i < modules.length; i++) {
      if (learningIds.indexOf(modules[i].id) !== -1 && modules[i].state === 'PROCESSING') {
        return 'LEARNING';
      }
    }
    for (var j = 0; j < modules.length; j++) {
      if (modules[j].state === 'ERROR') return 'ERROR';
    }
    return 'IDLE';
  }

  function emit() {
    var snapshotCopy = store.snapshot;
    for (var i = 0; i < store.listeners.length; i++) {
      try {
        store.listeners[i](snapshotCopy, getState());
      } catch (e) {
        /* listener errors must not break the store loop */
      }
    }
  }

  function applyOnline(payload) {
    store.connection = 'online';
    store.backendConnected = true;
    store.snapshot = payload;
    store.aiCore = payload.ai_core || null;
    store.modules = Array.isArray(payload.modules) ? payload.modules : [];
    store.moduleStates = payload.module_states || {};
    store.processing = payload.processing || null;
    store.errors = payload.errors || null;
    store.performance = payload.performance || null;
    store.lastUpdated = payload.timestamp || null;
    store.lastError = null;
    store.reconnectDelay = RECONNECT_MIN_MS;
    store.eyeState = computeEyeState(payload);
    emit();
  }

  function setChatProcessing(active) {
    writeChatProcessing(Boolean(active));
    store.chatProcessing = Boolean(active);
    if (store.snapshot && store.connection === 'online') {
      store.eyeState = computeEyeState(store.snapshot);
    }
    emit();
  }

  function applyOffline(reason) {
    store.connection = 'offline';
    store.backendConnected = false;
    store.lastError = reason || 'Backend unreachable.';
    // Keep last known module list for honest OFFLINE/UNKNOWN rendering in UI.
    store.eyeState = 'OFFLINE';
    emit();
  }

  function schedule(delay) {
    window.clearTimeout(store.pollTimer);
    store.pollTimer = window.setTimeout(poll, delay);
  }

  function poll() {
    if (document.hidden) {
      // Do not poll in a hidden tab. visibilitychange resumes polling.
      store.pollTimer = null;
      return Promise.resolve();
    }
    store.lastAttemptAt = new Date().toISOString();
    if (!window.fetch) {
      applyOffline('Fetch API unavailable.');
      schedule(store.reconnectDelay);
      return Promise.resolve();
    }
    return fetch(ENDPOINT, { cache: 'no-store' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (data) {
        if (!data || data.ok !== true) throw new Error('Invalid status payload');
        applyOnline(data);
        schedule(POLL_MS);
      })
      .catch(function (err) {
        var wasOnline = store.connection === 'online';
        applyOffline(err && err.message ? err.message : 'Backend unreachable.');
        var delay = store.reconnectDelay;
        if (wasOnline || store.reconnectDelay === RECONNECT_MIN_MS) {
          store.reconnectDelay = Math.min(RECONNECT_MAX_MS, Math.round(store.reconnectDelay * 1.6));
        }
        schedule(delay);
      });
  }

  /* ---------------------------------------------------------------------
   * Public API
   * ------------------------------------------------------------------- */

  function getState() {
    return {
      connection: store.connection,
      backendConnected: store.backendConnected,
      aiCore: store.aiCore,
      modules: store.modules,
      moduleStates: store.moduleStates,
      processing: store.processing,
      errors: store.errors,
      performance: store.performance,
      eyeState: store.eyeState,
      lastUpdated: store.lastUpdated,
      lastAttemptAt: store.lastAttemptAt,
      lastError: store.lastError,
      data: store.snapshot
    };
  }

  function subscribe(listener) {
    if (typeof listener !== 'function') return function () {};
    store.listeners.push(listener);
    // Immediate first call so UI renders the current state without waiting.
    try { listener(store.snapshot, getState()); } catch (e) {}
    return function () {
      var idx = store.listeners.indexOf(listener);
      if (idx !== -1) store.listeners.splice(idx, 1);
    };
  }

  function refresh() {
    window.clearTimeout(store.pollTimer);
    return poll();
  }

  function start() {
    if (store.started) return;
    store.started = true;
    document.addEventListener('visibilitychange', function () {
      if (document.hidden) {
        window.clearTimeout(store.pollTimer);
        store.pollTimer = null;
      } else if (store.started) {
        refresh();
      }
    });
    // Keep the eye in sync when chat activity changes in another tab.
    window.addEventListener('storage', function (ev) {
      if (ev && ev.key === 'dnc_chat_processing' && store.snapshot && store.connection === 'online') {
        store.eyeState = computeEyeState(store.snapshot);
        emit();
      }
    });
    poll();
  }

  window.DNCState = {
    endpoint: ENDPOINT,
    getState: getState,
    subscribe: subscribe,
    refresh: refresh,
    start: start,
    setChatProcessing: setChatProcessing,
    isChatProcessing: readChatProcessing,
    isOnline: function () { return store.connection === 'online'; }
  };

  // Auto-start when the DOM is ready. black-genesis.js subscribes after defer load.
  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', start);
  } else {
    start();
  }
})();
