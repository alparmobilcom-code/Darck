/* ==========================================================================
   DARCK NEURAL CORE — Phase 11 · ASCENSION CHAT (Vanilla JS)
   Own chat frontend: history CRUD, SSE streaming, Markdown + code copy,
   uploads + Vision, voice (Web Speech API), ORACLE, GHOST AGENT,
   SIMULATION ENGINE, Vault/Memory save, model selector, status & context.
   No external libraries. No API keys ever touch the browser.
   ========================================================================== */

(function () {
  'use strict';

  var app = document.getElementById('acApp');
  if (!app) return;

  /* ------------------------------------------------------------------------
   * Tiny DOM / format helpers
   * ---------------------------------------------------------------------- */

  function byId(id) { return document.getElementById(id); }
  function $(sel, root) { return (root || document).querySelector(sel); }
  function $all(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  var ESC_MAP = { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' };
  function esc(value) {
    return String(value === null || value === undefined ? '' : value).replace(/[&<>"']/g, function (ch) { return ESC_MAP[ch]; });
  }

  function pad2(n) { return (n < 10 ? '0' : '') + n; }

  function parseDate(iso) {
    if (!iso) return null;
    var d = new Date(iso);
    return isNaN(d.getTime()) ? null : d;
  }

  function fmtClock(iso) {
    var d = parseDate(iso);
    if (!d) return '';
    return pad2(d.getHours()) + ':' + pad2(d.getMinutes());
  }

  function fmtRel(iso) {
    var d = parseDate(iso);
    if (!d) return '';
    var diff = Date.now() - d.getTime();
    if (diff < 60000) return 'most';
    if (diff < 3600000) return Math.floor(diff / 60000) + ' perce';
    if (diff < 86400000) return Math.floor(diff / 3600000) + ' órája';
    if (diff < 7 * 86400000) return Math.floor(diff / 86400000) + ' napja';
    return d.getFullYear() + '.' + pad2(d.getMonth() + 1) + '.' + pad2(d.getDate()) + '.';
  }

  function fmtBytes(n) {
    var x = Number(n) || 0;
    if (x < 1024) return x + ' B';
    if (x < 1024 * 1024) return (x / 1024).toFixed(1) + ' KB';
    return (x / 1024 / 1024).toFixed(2) + ' MB';
  }

  function fmtNum(n, digits) {
    var x = Number(n);
    if (!isFinite(x)) return '—';
    try {
      return x.toLocaleString('hu-HU', { maximumFractionDigits: digits === undefined ? 2 : digits });
    } catch (e) { return String(Math.round(x * 100) / 100); }
  }

  function fmtMs(v) {
    var x = Number(v);
    if (!isFinite(x) || x < 0) return '';
    if (x < 1000) return Math.round(x) + ' ms';
    return (x / 1000).toFixed(2) + ' s';
  }

  function toast(message) {
    if (window.DNC && typeof window.DNC.toast === 'function') window.DNC.toast(message);
  }

  function openDrawer(eyebrow, title, body) {
    if (window.DNC && typeof window.DNC.openDrawer === 'function') {
      window.DNC.openDrawer(eyebrow, title, body);
    } else {
      toast(title + ' — ' + String(body || '').slice(0, 160));
    }
  }

  function cleanText(value, max) {
    var s = String(value === null || value === undefined ? '' : value).replace(/\s+/g, ' ').trim();
    if (max && s.length > max) s = s.slice(0, max - 1) + '…';
    return s;
  }

  /* ------------------------------------------------------------------------
   * Inline SVG icon map (kept local so the chat bundle has no dependencies)
   * ---------------------------------------------------------------------- */

  var ICON_PATHS = {
    chat: '<path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"/>',
    send: '<path d="M22 2L11 13M22 2l-7 20-4-9-9-4 20-7z"/>',
    mic: '<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4M8 22h8"/>',
    mic_off: '<path d="M9 5a3 3 0 0 1 6 0v6M9 11v0a3 3 0 0 0 5.1 2.1M5 11a7 7 0 0 0 11.5 5.4M19 11a7 7 0 0 1-.6 2.8M12 18v4M8 22h8M3 3l18 18"/>',
    copy: '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1"/>',
    trash: '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6M10 11v6M14 11v6"/>',
    pin: '<path d="M12 17v5M7 3h10l-1.5 6 3 4H5.5l3-4L7 3z"/>',
    edit: '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L8 18l-4 1 1-4 11.5-11.5z"/>',
    refresh: '<path d="M21 12a9 9 0 0 1-15.4 6.4L3 16M3 12a9 9 0 0 1 15.4-6.4L21 8M21 3v5h-5M3 21v-5h5"/>',
    volume: '<path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M15.5 8.5a5 5 0 0 1 0 7M18.5 5.5a9 9 0 0 1 0 13"/>',
    volume_off: '<path d="M11 5L6 9H2v6h4l5 4V5z"/><path d="M22 9l-6 6M16 9l6 6"/>',
    save: '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/><path d="M7 3v6h9V3M7 21v-7h10v7"/>',
    eye: '<path d="M1 12s4-8 11-8 11 8 11 8-4 8-11 8S1 12 1 12z"/><circle cx="12" cy="12" r="3"/>',
    image: '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="8.5" cy="8.5" r="1.5"/><path d="M21 15l-5-5L5 21"/>',
    file: '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"/><path d="M14 2v6h6M8 13h8M8 17h6"/>',
    check: '<path d="M20 6L9 17l-5-5"/>',
    close: '<path d="M18 6L6 18M6 6l12 12"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    oracle: '<path d="M12 2l3 7 7 3-7 3-3 7-3-7-7-3 7-3 3-7z"/><circle cx="12" cy="12" r="2"/>',
    ghost: '<path d="M5 21V10a7 7 0 0 1 14 0v11l-2.3-2-2.4 2-2.3-2-2.3 2-2.4-2L5 21z"/><circle cx="9.5" cy="10" r="1" fill="currentColor" stroke="none"/><circle cx="14.5" cy="10" r="1" fill="currentColor" stroke="none"/>',
    sim: '<path d="M3 20h18M5 16l4-8 4 5 3-6 3 9"/>',
    play: '<path d="M6 4l14 8-14 8V4z"/>',
    stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
    arrow_right: '<path d="M5 12h14M13 6l6 6-6 6"/>',
    external: '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6M15 3h6v6M10 14L21 3"/>'
  };

  function icon(name, size) {
    var s = size || 14;
    return '<svg width="' + s + '" height="' + s + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICON_PATHS[name] || ICON_PATHS.chat) + '</svg>';
  }

  /* ------------------------------------------------------------------------
   * HTTP helper — always same-origin; never sends or receives API keys
   * ---------------------------------------------------------------------- */

  function api(path, opts) {
    var o = opts || {};
    var headers = { 'Accept': 'application/json' };
    if (o.headers) {
      Object.keys(o.headers).forEach(function (k) { headers[k] = o.headers[k]; });
    }
    var init = { method: o.method || 'GET', headers: headers, credentials: 'same-origin', cache: 'no-store' };
    if (o.json !== undefined) {
      headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(o.json);
    } else if (o.body !== undefined) {
      init.body = o.body;
    }
    if (o.signal) init.signal = o.signal;
    return fetch(path, init).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        if (text) {
          try { data = JSON.parse(text); } catch (e) { data = null; }
        }
        if (!res.ok || (data && data.ok === false)) {
          var msg = (data && (data.error || data.message)) || ('HTTP ' + res.status + ' hiba');
          var err = new Error(msg);
          err.status = res.status;
          err.data = data;
          throw err;
        }
        return data || {};
      });
    });
  }

  function errMsg(err, fallback) {
    if (!err) return fallback || 'Ismeretlen hiba történt.';
    return err.message || fallback || 'Ismeretlen hiba történt.';
  }

  /* ------------------------------------------------------------------------
   * Client state
   * ---------------------------------------------------------------------- */

  var state = {
    operational: app.getAttribute('data-operational') === 'true',
    status: null,
    models: null,
    providers: [],
    config: {},
    voiceInfo: null,
    conversations: [],
    currentId: null,
    currentConv: null,
    messages: [],
    activeRun: null,
    tray: [],
    traySeq: 0,
    searchQuery: '',
    searchTimer: null,
    emptyHTML: '',
    activeTab: 'oracle',
    ghostTasks: [],
    ghostPollTimer: null,
    ghostFetching: false,
    ghostInit: false,
    finishedGhostNotified: {},
    pendingGhostReload: false,
    simulations: [],
    simVariables: [],
    oracleLast: null,
    renameTargetId: null,
    speakingId: null,
    uploadSeq: 0
  };

  // Element references resolved after DOM is ready (script is deferred)
  var els = {};

  function cacheEls() {
    [
      'acWorkspace', 'acHistoryPanel', 'acHistoryList', 'acHistoryCount', 'acHistorySearch', 'acNewChatBtn', 'acHistoryToggle',
      'acConvTitle', 'acRenameBtn', 'acConvMeta', 'acConvMetaText', 'acModelSelect', 'acIntelToggle', 'acIntelPanel',
      'acMessages', 'acJumpBottom', 'acAttachTray', 'acComposer', 'acInput', 'acUploadBtn', 'acFileInput', 'acMicBtn',
      'acSendBtn', 'acStopBtn', 'acVoiceHint', 'acComposerHint', 'acPanelBackdrop', 'acRenameModal', 'acRenameInput',
      'acRenameSave', 'acRenameCancel', 'acRenameCancelX', 'acHistoryEmpty',
      'acOracleInput', 'acOracleSave', 'acOracleAsk', 'acOracleClear', 'acOracleResult', 'acOracleEmpty',
      'acGhostGoal', 'acGhostKind', 'acGhostLaunch', 'acGhostRefresh', 'acGhostList', 'acGhostEmpty',
      'acSimScenario', 'acSimVars', 'acSimIterations', 'acSimSeed', 'acSimTarget', 'acSimPost', 'acSimAddVar', 'acSimRun', 'acSimResult',
      'acContextIntegrations', 'acContextSecurity', 'acContextStats'
    ].forEach(function (id) { els[id] = byId(id); });
  }

  function readInitialData() {
    var node = byId('acInitialData');
    if (!node) return {};
    try { return JSON.parse(node.textContent || '{}'); } catch (e) { return {}; }
  }

  /* ------------------------------------------------------------------------
   * Composer / header state
   * ---------------------------------------------------------------------- */

  function selectionKey(provider, model) { return String(provider || '') + '::' + String(model || ''); }

  function getSelection() {
    var value = els.acModelSelect ? els.acModelSelect.value : '';
    var idx = value.indexOf('::');
    if (idx < 0) return { provider: '', model: '', key: '' };
    var provider = value.slice(0, idx);
    var model = value.slice(idx + 2);
    return { provider: provider, model: model, key: value };
  }

  function selectedProviderInfo() {
    var sel = getSelection();
    for (var i = 0; i < state.providers.length; i++) {
      if (state.providers[i].id === sel.provider) return state.providers[i];
    }
    return null;
  }

  function providerLabel(providerId) {
    for (var i = 0; i < state.providers.length; i++) {
      if (state.providers[i].id === providerId) return state.providers[i].label || providerId;
    }
    return providerId || '—';
  }

  function hasUploading() {
    return state.tray.some(function (it) { return it.uploading; });
  }

  function updateComposerState() {
    if (!els.acInput) return;
    var active = Boolean(state.activeRun);
    var busy = active || Boolean(state.sending);
    var op = state.operational;
    if (els.acSendBtn) {
      els.acSendBtn.classList.toggle('hidden', active || !op);
      els.acSendBtn.disabled = !op || busy;
    }
    if (els.acStopBtn) {
      els.acStopBtn.classList.toggle('hidden', !active);
      els.acStopBtn.disabled = Boolean(active && state.activeRun && state.activeRun.cancelRequested);
      var span = els.acStopBtn.querySelector('span');
      if (span) span.textContent = (active && state.activeRun && state.activeRun.cancelRequested) ? 'Leállítás…' : 'Leállítás';
    }
    if (els.acModelSelect) els.acModelSelect.disabled = busy || !op;
    if (els.acUploadBtn) els.acUploadBtn.disabled = busy || !op;
    if (els.acNewChatBtn) els.acNewChatBtn.disabled = busy || !op;
    if (els.acInput) els.acInput.disabled = !op;
  }

  function updateHeaderMeta() {
    if (!els.acConvMetaText) return;
    var dot = els.acConvMeta ? els.acConvMeta.querySelector('.ac-live-dot') : null;
    var modeLabel = { chat: 'CHAT', oracle: 'ORACLE', ghost: 'GHOST', simulation: 'SIM' };
    if (!state.operational) {
      if (dot) dot.className = 'ac-live-dot danger';
      els.acConvMetaText.textContent = 'A modul nem aktív';
      return;
    }
    if (state.activeRun) {
      var prov = state.activeRun.provider || '';
      var mdl = state.activeRun.model || '';
      if (dot) dot.className = 'ac-live-dot warn';
      els.acConvMetaText.textContent = 'Válasz generálása…' + (prov ? ' · ' + providerLabel(prov) + ' / ' + mdl : '');
      return;
    }
    if (dot) dot.className = 'ac-live-dot';
    var sel = getSelection();
    if (state.currentConv) {
      var n = state.messages.length || state.currentConv.message_count || 0;
      var m = modeLabel[state.currentConv.mode] || String(state.currentConv.mode || 'chat').toUpperCase();
      els.acConvMetaText.textContent = n + ' üzenet · ' + m + ' · ' + providerLabel(state.currentConv.provider || sel.provider) + ' / ' + (state.currentConv.model || sel.model || '—');
    } else {
      els.acConvMetaText.textContent = 'Készen állok · ' + (sel.provider ? providerLabel(sel.provider) + ' / ' + sel.model : 'válassz modellt vagy kezdj el írni');
    }
  }

  function renderHeader() {
    if (!els.acConvTitle) return;
    var conv = state.currentConv;
    els.acConvTitle.textContent = conv ? (conv.title || 'Új beszélgetés') : 'Új beszélgetés';
    if (els.acRenameBtn) els.acRenameBtn.classList.toggle('hidden', !conv);
    updateHeaderMeta();
  }

  /* ------------------------------------------------------------------------
   * Model selector
   * ---------------------------------------------------------------------- */

  function populateModelSelect() {
    var select = els.acModelSelect;
    if (!select) return;
    if (!state.operational) {
      select.innerHTML = '<option value="">Modul offline</option>';
      select.disabled = true;
      return;
    }
    var previous = select.value;
    var saved = '';
    try { saved = localStorage.getItem('dnc_ac_model') || ''; } catch (e) {}
    var preferred = previous || saved;
    if (!preferred && state.currentConv) preferred = selectionKey(state.currentConv.provider, state.currentConv.model);
    select.innerHTML = '';
    var firstAvailable = '';
    var hasPreferred = false;
    (state.providers || []).forEach(function (p) {
      var group = document.createElement('optgroup');
      var suffix = '';
      if (!p.enabled) suffix = ' · kikapcsolva';
      else if (!p.available) suffix = p.requires_api_key ? ' · nincs API kulcs' : ' · nem elérhető';
      group.label = (p.label || p.id) + suffix;
      (p.models || []).forEach(function (modelName) {
        var value = selectionKey(p.id, modelName);
        if (!firstAvailable && p.available) firstAvailable = value;
        var opt = document.createElement('option');
        opt.value = value;
        opt.textContent = modelName + (p.available ? '' : (p.requires_api_key ? ' (nincs API kulcs)' : ' (nem elérhető)'));
        if (!p.available) opt.disabled = true;
        if (value === preferred && p.available) hasPreferred = true;
        group.appendChild(opt);
      });
      select.appendChild(group);
    });
    if (!select.options.length) {
      select.innerHTML = '<option value="">Nincs elérhető modell</option>';
      select.disabled = true;
      updateHeaderMeta();
      return;
    }
    if (!firstAvailable) {
      var placeholder = document.createElement('option');
      placeholder.value = '';
      placeholder.textContent = 'Nincs elérhető modell (API kulcs szükséges)';
      placeholder.disabled = true;
      placeholder.selected = true;
      select.insertBefore(placeholder, select.firstChild);
      select.value = '';
      select.disabled = true;
      updateHeaderMeta();
      return;
    }
    if (preferred && hasPreferred) select.value = preferred;
    else select.value = firstAvailable;
    select.disabled = Boolean(state.activeRun || state.sending);
    updateHeaderMeta();
  }

  function refreshModels() {
    return api('/api/chat/models').then(function (data) {
      state.models = data;
      state.providers = data.providers || [];
      state.defaultKey = selectionKey(data.default_provider, data.default_model);
      populateModelSelect();
      return data;
    }).catch(function (err) {
      toast('A modellek betöltése nem sikerült: ' + errMsg(err));
    });
  }

  function handleModelChange() {
    var sel = getSelection();
    if (!sel.provider || !sel.model) return;
    try { localStorage.setItem('dnc_ac_model', sel.key); } catch (e) {}
    updateHeaderMeta();
    if (state.currentId && state.currentConv) {
      api('/api/chat/conversations/' + state.currentId, { method: 'PATCH', json: { provider: sel.provider, model: sel.model } })
        .then(function (res) {
          if (res && res.conversation && state.currentId === res.conversation.conversation_id) {
            state.currentConv = Object.assign({}, state.currentConv, res.conversation);
            upsertConversationInList(res.conversation);
            renderHeader();
          }
        })
        .catch(function () { /* provider change for the next send is still handled by the send payload */ });
    }
  }

  /* ------------------------------------------------------------------------
   * Status & Context tab
   * ---------------------------------------------------------------------- */

  function refreshStatus() {
    return api('/api/chat/status').then(function (data) {
      state.status = data;
      state.config = data.config || {};
      state.voiceInfo = data.voice || null;
      if (data.providers && data.providers.length) state.providers = data.providers;
      renderContext();
      updateVoiceUi();
      return data;
    }).catch(function (err) {
      if (state.status) renderContext();
      return null;
    });
  }

  function ctxRow(title, desc, value, tone, dotOn) {
    return '<div class="ac-ctx-row">' +
      '<div class="ac-ctx-row-left"><span class="ac-ctx-dot' + (dotOn === false ? ' off' : '') + '"></span>' +
      '<div><div class="ac-ctx-row-title">' + esc(title) + '</div>' +
      (desc ? '<div class="ac-ctx-row-desc">' + esc(desc) + '</div>' : '') + '</div></div>' +
      '<span class="ac-ctx-row-val' + (tone ? ' ' + tone : '') + '">' + esc(value) + '</span></div>';
  }

  var INTEGRATION_LABELS = {
    knowledge_vault: 'Knowledge Vault',
    shadow_memory: 'Shadow Memory',
    oracle: 'ORACLE ENGINE',
    ghost_agent: 'GHOST AGENT',
    simulation: 'SIMULATION ENGINE',
    vision: 'VISION INTELLIGENCE',
    voice: 'Hangvezérlés'
  };

  function renderContext() {
    var status = state.status;
    if (!status) {
      if (els.acContextIntegrations) els.acContextIntegrations.innerHTML = '<div class="ac-pane-empty">Nincs elérhető állapotadatok.</div>';
      return;
    }
    var integrations = status.integrations || {};
    var html = '';
    Object.keys(INTEGRATION_LABELS).forEach(function (key) {
      var info = integrations[key];
      if (!info) return;
      var on = Boolean(info.enabled && info.available);
      html += ctxRow(INTEGRATION_LABELS[key], info.mode || '', on ? 'aktív' : 'inaktív', on ? 'ok' : '', on);
    });
    if (els.acContextIntegrations) els.acContextIntegrations.innerHTML = html || '<div class="ac-pane-empty">Nincs integráció.</div>';

    var cfg = status.config || state.config || {};
    var sec = status.security || {};
    var secRows = '';
    secRows += ctxRow('API kulcsok', 'Csak backendoldali környezeti változókból, kérés idején olvasva.', 'backend only', 'ok', true);
    secRows += ctxRow('Hitelesítő adatok a böngészőben', 'A kliens soha nem kap és nem tárol kulcsot.', sec.credentials_in_browser === false ? 'nincs' : 'ellenőrizd', sec.credentials_in_browser === false ? 'ok' : 'warn', sec.credentials_in_browser === false);
    secRows += ctxRow('Feltöltések végrehajtása', 'A feltöltött fájlok adatként tárolódnak, kód nem fut belőlük.', sec.uploads_executed === false ? 'tiltva' : 'ellenőrizd', sec.uploads_executed === false ? 'ok' : 'warn', sec.uploads_executed === false);
    secRows += ctxRow('Kiterjesztés allowlist', 'Ismert kép-, szöveg-, kód-, PDF- és DOCX-formátumok; tiltott kiterjesztések elutasítva.', sec.upload_extensions_allowlisted === false ? 'nincs' : 'aktív', sec.upload_extensions_allowlisted === false ? 'warn' : 'ok', sec.upload_extensions_allowlisted !== false);
    secRows += ctxRow('Feltöltési limit', 'Egy fájl maximális mérete.', fmtBytes(cfg.max_upload_bytes || 0), '', true);
    secRows += ctxRow('Melléklet / üzenet', 'Egyszerre csatolható fájlok száma.', String(cfg.max_attachments_per_message || '—'), '', true);
    secRows += ctxRow('Előzményablak', 'A modellnek átadott legutóbbi üzenetek maximális száma.', String(cfg.max_history_messages || '—'), '', true);
    secRows += ctxRow('Stream szeletelés', 'Karakter / késleltetés csomagonként.', String(cfg.stream_chunk_chars || '—') + ' kar. / ' + String(cfg.stream_delay_ms === undefined ? '—' : cfg.stream_delay_ms) + ' ms', '', true);
    secRows += ctxRow('Helyi tartalék (fallback)', 'Hálózati/provider hiba esetén a helyi szintetizátor válaszol.', cfg.allow_local_fallback ? 'engedélyezve' : 'kikapcsolva', cfg.allow_local_fallback ? 'ok' : 'warn', Boolean(cfg.allow_local_fallback));
    if (els.acContextSecurity) els.acContextSecurity.innerHTML = secRows;

    var st = status.stats || {};
    var stats = [
      ['Beszélgetések', st.conversations], ['Üzenetek', st.messages], ['Felhasználói', st.user_messages],
      ['Asszisztens', st.assistant_messages], ['Mellékletek', st.attachments], ['Futamok', st.runs],
      ['GHOST feladatok', st.ghost_tasks], ['Szimulációk', st.simulations], ['Aktív futamok', status.active_runs]
    ];
    if (els.acContextStats) {
      els.acContextStats.innerHTML = stats.map(function (pair) {
        return '<div class="ac-stat"><b>' + esc(fmtNum(pair[1] || 0, 0)) + '</b><span>' + esc(pair[0]) + '</span></div>';
      }).join('');
    }
  }

  /* ------------------------------------------------------------------------
   * XSS-safe Markdown renderer (escape first, then build a small whitelist AST)
   * ---------------------------------------------------------------------- */

  function decodeEntities(s) {
    return String(s).replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&lt;/g, '<').replace(/&gt;/g, '>');
  }

  function emphasize(s) {
    var out = s;
    out = out.replace(/\*\*([^*\n]+)\*\*/g, '<strong>$1</strong>');
    out = out.replace(/__([^_\n]+)__/g, '<strong>$1</strong>');
    out = out.replace(/~~([^~\n]+)~~/g, '<del>$1</del>');
    out = out.replace(/(^|[^*])\*([^*\n]+)\*(?!\*)/g, '$1<em>$2</em>');
    out = out.replace(/(^|[^\w_/])_([^_\n]+)_(?!\w)/g, '$1<em>$2</em>');
    return out;
  }

  function renderInline(raw) {
    var s = String(raw || '');
    var tokens = [];
    function stash(html) {
      tokens.push(html);
      return '\u0001T' + (tokens.length - 1) + '\u0001';
    }
    s = s.replace(/`([^`\n]+)`/g, function (_, code) { return stash('<code>' + code + '</code>'); });
    s = s.replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, function (match, label, url) {
      var rawUrl = decodeEntities(url);
      if (!/^(https?:\/\/|mailto:)/i.test(rawUrl) || /[\u0000-\u001f"'<>]/.test(rawUrl)) return match;
      return stash('<a href="' + esc(rawUrl) + '" target="_blank" rel="noopener noreferrer">' + emphasize(label) + '</a>');
    });
    s = emphasize(s);
    s = s.replace(/\u0001T(\d+)\u0001/g, function (_, idx) { return tokens[Number(idx)] || ''; });
    return s;
  }

  /* ------------------------------------------------------------------------
   * Lightweight XSS-safe syntax highlighting (no external library)
   * Every token is HTML-escaped before it is wrapped in a whitelisted span.
   * ---------------------------------------------------------------------- */

  var HL_KEYWORDS = {
    python: 'and as assert async await break class continue def del elif else except finally for from global if import in is lambda nonlocal not or pass raise return try while with yield True False None self',
    javascript: 'var let const function return if else for while do switch case break continue new class extends super this typeof instanceof in of try catch finally throw async await yield import export from default null undefined true false void delete static get set',
    typescript: 'var let const function return if else for while do switch case break continue new class extends super this typeof instanceof in of try catch finally throw async await yield import export from default null undefined true false void delete static get set interface type enum implements public private protected readonly as',
    json: 'true false null',
    bash: 'if then else elif fi for in do done while case esac function echo export local return exit source cd ls cat grep sed awk sudo',
    sql: 'SELECT FROM WHERE INSERT INTO UPDATE DELETE JOIN LEFT RIGHT INNER OUTER ON GROUP BY ORDER LIMIT VALUES SET CREATE TABLE DROP ALTER AND OR NOT NULL AS',
    generic: 'true false null undefined return function if else for while class import export new const let var def self None'
  };
  var HL_HASH_COMMENT = { python: 1, bash: 1, ruby: 1, yaml: 1, yml: 1, toml: 1, ini: 1, perl: 1, r: 1 };

  function hlLang(lang) {
    var l = String(lang || '').toLowerCase();
    if (l === 'js' || l === 'jsx' || l === 'node') return 'javascript';
    if (l === 'ts' || l === 'tsx') return 'typescript';
    if (l === 'py') return 'python';
    if (l === 'sh' || l === 'zsh' || l === 'shell' || l === 'console') return 'bash';
    if (l === 'xml' || l === 'svg') return 'html';
    if (l === 'yml') return 'yaml';
    return l;
  }

  function highlightCode(code, lang) {
    var source = String(code === null || code === undefined ? '' : code);
    if (!source) return '';
    if (source.length > 40000) return esc(source);
    var l = hlLang(lang);
    var markup = (l === 'html');
    var hashComment = Boolean(HL_HASH_COMMENT[l]);
    var kwSet = {};
    String(HL_KEYWORDS[l] || HL_KEYWORDS.generic).split(/\s+/).forEach(function (k) { if (k) kwSet[k] = true; });
    var out = [];
    var i = 0;
    var n = source.length;

    function push(cls, text) {
      out.push(cls ? '<span class="tok tok-' + cls + '">' + esc(text) + '</span>' : esc(text));
    }

    while (i < n) {
      var rest = source.slice(i);
      var m;
      if (/^\s/.test(rest)) {
        m = /^\s+/.exec(rest);
        push(null, m[0]);
        i += m[0].length;
        continue;
      }
      if ((m = /^\/\/[^\n]*/.exec(rest)) || (m = /^\/\*[\s\S]*?\*\//.exec(rest)) ||
          (markup && (m = /^<!--[\s\S]*?-->/.exec(rest))) ||
          (hashComment && (m = /^#[^\n]*/.exec(rest)))) {
        push('com', m[0]);
        i += m[0].length;
        continue;
      }
      if ((m = /^(?:"""[\s\S]*?"""|'''[\s\S]*?'''|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`)/.exec(rest))) {
        push('str', m[0]);
        i += m[0].length;
        continue;
      }
      if (markup && (m = /^<\/?[A-Za-z][^>\n]*>?/.exec(rest))) {
        push('tag', m[0]);
        i += m[0].length;
        continue;
      }
      if ((m = /^(?:0x[0-9a-fA-F]+|\b\d+(?:\.\d+)?(?:e[+-]?\d+)?\b)/.exec(rest))) {
        push('num', m[0]);
        i += m[0].length;
        continue;
      }
      if ((m = /^[A-Za-z_$@][\w$@-]*/.exec(rest))) {
        var word = m[0];
        if (kwSet[word]) push('kw', word);
        else if (/^\s*\(/.test(rest.slice(word.length))) push('fn', word);
        else if (l === 'css' && /^\s*:/.test(rest.slice(word.length))) push('kw', word);
        else push(null, word);
        i += word.length;
        continue;
      }
      if ((m = /^(?:==|!=|<=|>=|=>|::|&&|\|\||->|[+\-*\/%=<>!&|^~?:]+)/.exec(rest))) {
        push('op', m[0]);
        i += m[0].length;
        continue;
      }
      if (/^[{}()\[\];,.]/.test(rest)) {
        push('punc', rest.charAt(0));
        i += 1;
        continue;
      }
      push(null, rest.charAt(0));
      i += 1;
    }
    return out.join('');
  }

  function codeBlockHTML(block) {
    var lang = cleanText(block.lang || '', 24) || 'kód';
    var cls = block.lang ? ' class="language-' + esc(cleanText(block.lang, 24).replace(/[^\w+#.-]/g, '')) + '"' : '';
    return '<div class="ac-code"><div class="ac-code-head"><span class="ac-code-lang">' + esc(lang) + '</span>' +
      '<button type="button" class="ac-code-copy" data-ac-copy-code="1" title="Kód másolása a vágólapra">' + icon('copy', 12) + '<span>Másolás</span></button></div>' +
      '<pre><code' + cls + '>' + highlightCode(block.code, block.lang) + '</code></pre></div>';
  }

  function isTableSeparator(line) {
    return /^\s*\|?\s*:?-{2,}:?\s*(?:\|\s*:?-{2,}:?\s*)+\|?\s*$/.test(line || '');
  }

  function splitTableRow(line) {
    var s = String(line || '').trim();
    if (s.charAt(0) === '|') s = s.slice(1);
    if (s.charAt(s.length - 1) === '|') s = s.slice(0, -1);
    return s.split('|').map(function (c) { return c.trim(); });
  }

  function markdownTableHTML(headerLine, aligns, rows) {
    var head = splitTableRow(headerLine);
    var html = '<div class="ac-md-table-wrap"><table><thead><tr>';
    head.forEach(function (cell, i) {
      var align = aligns[i] ? ' style="text-align:' + aligns[i] + '"' : '';
      html += '<th' + align + '>' + renderInline(cell) + '</th>';
    });
    html += '</tr></thead><tbody>';
    rows.forEach(function (row) {
      var cells = splitTableRow(row);
      html += '<tr>';
      for (var i = 0; i < head.length; i++) {
        var align = aligns[i] ? ' style="text-align:' + aligns[i] + '"' : '';
        html += '<td' + align + '>' + renderInline(cells[i] || '') + '</td>';
      }
      html += '</tr>';
    });
    return html + '</tbody></table></div>';
  }

  function markdownAligns(sepLine) {
    return splitTableRow(sepLine).map(function (cell) {
      var left = cell.charAt(0) === ':';
      var right = cell.charAt(cell.length - 1) === ':';
      if (left && right) return 'center';
      if (right) return 'right';
      if (left) return 'left';
      return '';
    });
  }

  function isBlockStart(lines, idx) {
    var line = lines[idx] || '';
    if (/^\u0000CODE\d+\u0000$/.test(line)) return true;
    if (/^#{1,6}\s+/.test(line)) return true;
    if (/^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) return true;
    if (/^&gt;\s?/.test(line)) return true;
    if (/^\s*[-*+]\s+/.test(line)) return true;
    if (/^\s*\d+[.)]\s+/.test(line)) return true;
    if (line.indexOf('|') !== -1 && idx + 1 < lines.length && isTableSeparator(lines[idx + 1])) return true;
    return false;
  }

  function renderMarkdown(source) {
    var text = String(source === null || source === undefined ? '' : source).replace(/\r\n?/g, '\n').replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '');
    if (!text.trim()) return '';

    // 1) Extract fenced code blocks before any escaping/inline processing.
    var rawLines = text.split('\n');
    var bodyLines = [];
    var codeBlocks = [];
    var inFence = false, fenceLang = '', fenceLines = [];
    function closeFence() {
      codeBlocks.push({ lang: fenceLang, code: fenceLines.join('\n') });
      bodyLines.push('\u0000CODE' + (codeBlocks.length - 1) + '\u0000');
      inFence = false; fenceLang = ''; fenceLines = [];
    }
    rawLines.forEach(function (line) {
      var m = line.match(/^\s*```+\s*([\w.+#-]*)\s*$/);
      if (m) {
        if (!inFence) { inFence = true; fenceLang = m[1] || ''; fenceLines = []; }
        else closeFence();
        return;
      }
      if (inFence) fenceLines.push(line);
      else bodyLines.push(line);
    });
    if (inFence) closeFence();

    // 2) Escape everything that is not a fenced code block.
    var safe = esc(bodyLines.join('\n'));
    var lines = safe.split('\n');
    var out = [];
    var i = 0;

    while (i < lines.length) {
      var line = lines[i];

      if (!line.trim()) { i++; continue; }

      var cm = line.match(/^\u0000CODE(\d+)\u0000$/);
      if (cm) {
        out.push(codeBlockHTML(codeBlocks[Number(cm[1])] || { lang: '', code: '' }));
        i++; continue;
      }

      var hm = line.match(/^(#{1,6})\s+(.+?)\s*#*\s*$/);
      if (hm) {
        var lvl = hm[1].length;
        out.push('<h' + lvl + '>' + renderInline(hm[2]) + '</h' + lvl + '>');
        i++; continue;
      }

      if (/^\s{0,3}(?:-{3,}|\*{3,}|_{3,})\s*$/.test(line)) {
        out.push('<hr>'); i++; continue;
      }

      // Table (GFM pipe table)
      if (line.indexOf('|') !== -1 && i + 1 < lines.length && isTableSeparator(lines[i + 1])) {
        var headerLine = line;
        var aligns = markdownAligns(lines[i + 1]);
        i += 2;
        var rows = [];
        while (i < lines.length && lines[i].trim() && lines[i].indexOf('|') !== -1) {
          rows.push(lines[i]); i++;
        }
        out.push(markdownTableHTML(headerLine, aligns, rows));
        continue;
      }

      // Blockquote
      if (/^&gt;\s?/.test(line)) {
        var quote = [];
        while (i < lines.length && /^&gt;\s?/.test(lines[i])) {
          quote.push(renderInline(lines[i].replace(/^&gt;\s?/, '')));
          i++;
        }
        out.push('<blockquote>' + quote.join('<br>') + '</blockquote>');
        continue;
      }

      // Lists (flat lists; enough for chat answers)
      var ulm = line.match(/^\s*[-*+]\s+(.+)$/);
      var olm = !ulm ? line.match(/^\s*\d+[.)]\s+(.+)$/) : null;
      if (ulm || olm) {
        var ordered = Boolean(olm);
        var pattern = ordered ? /^\s*\d+[.)]\s+(.+)$/ : /^\s*[-*+]\s+(.+)$/;
        var items = [];
        while (i < lines.length) {
          var im = lines[i].match(pattern);
          if (!im) break;
          items.push('<li>' + renderInline(im[1]) + '</li>');
          i++;
        }
        out.push(ordered ? '<ol>' + items.join('') + '</ol>' : '<ul>' + items.join('') + '</ul>');
        continue;
      }

      // Paragraph
      var para = [renderInline(line)];
      i++;
      while (i < lines.length && lines[i].trim() && !isBlockStart(lines, i)) {
        para.push(renderInline(lines[i]));
        i++;
      }
      out.push('<p>' + para.join('<br>') + '</p>');
    }

    return out.join('');
  }

  function markdownToPlain(source) {
    var text = String(source || '');
    text = text.replace(/```[^\n]*\n([\s\S]*?)```/g, '$1');
    text = text.replace(/`([^`]+)`/g, '$1');
    text = text.replace(/!\[([^\]]*)\]\([^)]*\)/g, '$1');
    text = text.replace(/\[([^\]]+)\]\([^)]*\)/g, '$1');
    text = text.replace(/^#{1,6}\s+/gm, '');
    text = text.replace(/^\s*&gt;\s?/gm, '');
    text = text.replace(/^\s*[-*+]\s+/gm, '');
    text = text.replace(/^\s*\d+[.)]\s+/gm, '');
    text = text.replace(/[*_~]{1,3}/g, '');
    text = text.replace(/^\s*\|?[\s:|-]+\|?\s*$/gm, '');
    text = text.replace(/\|/g, ' ');
    text = text.replace(/^\s*-{3,}\s*$/gm, '');
    text = text.replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'");
    return text.replace(/[ \t]+/g, ' ').replace(/\n{3,}/g, '\n\n').trim();
  }

  /* ------------------------------------------------------------------------
   * Clipboard helpers
   * ---------------------------------------------------------------------- */

  function legacyCopy(text) {
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      ta.setAttribute('readonly', '');
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      ta.style.opacity = '0';
      document.body.appendChild(ta);
      ta.select();
      ta.setSelectionRange(0, ta.value.length);
      var ok = document.execCommand('copy');
      ta.remove();
      return Boolean(ok);
    } catch (e) { return false; }
  }

  function copyText(text) {
    var value = String(text === null || text === undefined ? '' : text);
    if (navigator.clipboard && typeof navigator.clipboard.writeText === 'function') {
      return navigator.clipboard.writeText(value).then(function () { return true; }).catch(function () { return legacyCopy(value); });
    }
    return Promise.resolve(legacyCopy(value));
  }

  function handleCodeCopy(btn) {
    var codeEl = btn.closest ? btn.closest('.ac-code') : null;
    var code = codeEl ? codeEl.querySelector('pre code') : null;
    if (!code) return;
    copyText(code.textContent || '').then(function (ok) {
      if (!ok) { toast('A kód másolása nem sikerült.'); return; }
      btn.classList.add('copied');
      var label = btn.querySelector('span');
      if (label) label.textContent = 'Másolva';
      window.setTimeout(function () {
        btn.classList.remove('copied');
        if (label) label.textContent = 'Másolás';
      }, 1500);
    });
  }

  /* ------------------------------------------------------------------------
   * Message rendering
   * ---------------------------------------------------------------------- */

  function typingHTML(message) {
    return '<span class="ac-typing"><span class="ac-typing-dots"><i></i><i></i><i></i></span> ' + esc(message || 'Gondolkodom…') + '</span>';
  }

  function ttsSupported() {
    return Boolean(window.speechSynthesis && window.SpeechSynthesisUtterance);
  }

  function isTerminalStatus(s) {
    return s === 'completed' || s === 'complete' || s === 'error' || s === 'aborted';
  }

  function messageMode(msg) {
    if (!msg) return 'chat';
    var meta = msg.metadata || {};
    if (msg.role === 'assistant') {
      if (meta.mode === 'ghost' || msg.provider === 'ghost_agent' || meta.source === 'ghost_agent') return 'ghost';
      if (meta.mode === 'simulation' || msg.provider === 'simulation_engine' || meta.source === 'simulation_engine') return 'sim';
      if (meta.mode === 'oracle' || meta.source === 'oracle_engine') return 'oracle';
    }
    return meta.mode || 'chat';
  }

  function messageModeBadge(mode) {
    if (mode === 'oracle') return '<span class="ac-msg-badge oracle">' + icon('oracle', 10) + ' ORACLE</span>';
    if (mode === 'ghost') return '<span class="ac-msg-badge ghost">' + icon('ghost', 10) + ' GHOST AGENT</span>';
    if (mode === 'sim') return '<span class="ac-msg-badge sim">' + icon('sim', 10) + ' SIMULATION</span>';
    return '<span class="ac-msg-badge">ASSISTANT</span>';
  }

  function attachmentsHTML(msg) {
    var atts = (msg && msg.attachments) || [];
    if (!atts.length) return '';
    return '<div class="ac-msg-atts">' + atts.map(function (a) {
      var isImage = a.kind === 'image';
      var thumb = isImage
        ? '<img class="ac-att-thumb" src="' + esc(a.content_url || '') + '" alt="' + esc(a.filename || 'kép') + '" loading="lazy">'
        : '<span class="ac-att-thumb-icon">' + icon('file', 15) + '</span>';
      return '<div class="ac-att-chip">' + thumb +
        '<div class="ac-att-info"><span class="ac-att-name" title="' + esc(a.filename || '') + '">' + esc(a.filename || 'melléklet') + '</span>' +
        '<span class="ac-att-sub">' + esc((a.kind || 'file') + ' · ' + fmtBytes(a.size_bytes)) + (a.width && a.height ? ' · ' + a.width + '×' + a.height : '') + '</span></div>' +
        '<a class="ac-att-open" href="' + esc(a.content_url || '#') + '" target="_blank" rel="noopener noreferrer" title="Megnyitás / letöltés" aria-label="Melléklet megnyitása">' + icon('eye', 13) + '</a></div>';
    }).join('') + '</div>';
  }

  function msgActionButton(action, msgId, iconName, label, title, extraClass, disabled) {
    return '<button type="button" class="ac-msg-act' + (extraClass ? ' ' + extraClass : '') + '" data-ac-msg-action="' + action + '" data-message-id="' + esc(msgId) + '" title="' + esc(title || label) + '"' + (disabled ? ' disabled' : '') + '>' +
      icon(iconName, 12) + '<span>' + esc(label) + '</span></button>';
  }

  function buildMessageElement(msg) {
    if (!msg) return document.createElement('div');
    var role = msg.role === 'user' ? 'user' : 'assistant';
    var meta = msg.metadata || {};
    var status = msg.status || 'complete';
    var mode = messageMode(msg);
    var content = msg.content || '';
    var atts = msg.attachments || [];

    var wrap = document.createElement('div');
    wrap.className = 'ac-msg ' + role + (mode === 'ghost' ? ' ghost' : mode === 'sim' ? ' sim' : '') +
      (status === 'pending' ? ' pending' : '') + (status === 'error' ? ' error' : '') + (status === 'aborted' ? ' aborted' : '');
    wrap.setAttribute('data-message-id', String(msg.message_id));
    wrap.setAttribute('data-role', role);

    var avatar = role === 'user'
      ? '<div class="ac-msg-avatar" aria-hidden="true">TE</div>'
      : '<div class="ac-msg-avatar" aria-hidden="true">' + icon(mode === 'ghost' ? 'ghost' : mode === 'sim' ? 'sim' : mode === 'oracle' ? 'oracle' : 'chat', 15) + '</div>';

    var head = '<div class="ac-msg-head"><span class="ac-msg-author">' + (role === 'user' ? 'TE' : 'DARCK') + '</span>';
    if (role === 'user') {
      head += '<span class="ac-msg-badge">USER</span>';
    } else {
      head += messageModeBadge(mode);
      if (msg.provider && msg.provider !== 'ghost_agent' && msg.provider !== 'simulation_engine') {
        head += '<span class="ac-msg-badge" title="Provider / modell">' + esc(providerLabel(msg.provider)) + ' / ' + esc(msg.model || '—') + '</span>';
      }
      if (status === 'pending') head += '<span class="ac-msg-badge warn">generálás…</span>';
      else if (status === 'aborted') head += '<span class="ac-msg-badge warn">megszakítva</span>';
      else if (status === 'error') head += '<span class="ac-msg-badge danger">hiba</span>';
    }
    head += '<span class="ac-msg-time">' + esc(fmtClock(msg.created_at)) + '</span></div>';

    var bubbleHTML = '';
    var tailHTML = '';
    if (role === 'user') {
      bubbleHTML = '<div class="ac-msg-bubble">' + esc(content || (atts.length ? 'Melléklet' : '')) + '</div>';
    } else if (status === 'pending') {
      bubbleHTML = '<div class="ac-msg-bubble">' + (content ? '<div class="ac-md">' + renderMarkdown(content) + '</div><span class="ac-caret"></span>' : typingHTML('Gondolkodom…')) + '</div>';
    } else {
      var body = content ? renderMarkdown(content) : '<p><em>(üres válasz)</em></p>';
      bubbleHTML = '<div class="ac-msg-bubble"><div class="ac-md">' + body + '</div></div>';
      if (status === 'error') {
        tailHTML += '<div class="ac-msg-error">' + esc(msg.error || 'A válasz generálása nem sikerült.') + '</div>';
        tailHTML += '<div class="ac-msg-retry-row"><button type="button" class="ac-retry-btn" data-ac-msg-action="regenerate" data-message-id="' + esc(msg.message_id) + '">' +
          icon('refresh', 12) + '<span>Újrapróbálás</span></button></div>';
      } else if (status === 'aborted') {
        tailHTML += '<div class="ac-msg-note">A válasz megszakítva. A részleges tartalom megmaradt.</div>';
      }
    }

    var metaParts = [];
    if (role === 'assistant') {
      if (status === 'pending') {
        metaParts.push('validáció / stream…');
      } else if (status === 'error') {
        if (msg.latency_ms !== null && msg.latency_ms !== undefined) metaParts.push(fmtMs(msg.latency_ms));
      } else {
        if (msg.latency_ms !== null && msg.latency_ms !== undefined) metaParts.push(fmtMs(msg.latency_ms));
        if (msg.first_token_ms !== null && msg.first_token_ms !== undefined) metaParts.push('első token ' + fmtMs(msg.first_token_ms));
        if (msg.tokens_total !== null && msg.tokens_total !== undefined) metaParts.push(fmtNum(msg.tokens_total, 0) + ' token');
      }
      if (status === 'aborted') metaParts.push('megszakítva');
      if (status !== 'pending' && msg.created_at) metaParts.push(fmtClock(msg.created_at));
      var ctx = meta.context || {};
      if (ctx.rag_used) metaParts.push('RAG: ' + (ctx.vault_hits || 0) + ' vault / ' + (ctx.memory_hits || 0) + ' memória');
      if (ctx.attachments && ctx.attachments.length) metaParts.push(ctx.attachments.length + ' melléklet');
      var saved = meta.saved_to || {};
      if (saved.vault) metaParts.push('Vault #' + (saved.vault.knowledge_id === null || saved.vault.knowledge_id === undefined ? '?' : saved.vault.knowledge_id) + (saved.vault.duplicate ? ' (már volt)' : ''));
      if (saved.memory) metaParts.push('Memória #' + (saved.memory.memory_id === null || saved.memory.memory_id === undefined ? '?' : saved.memory.memory_id) + (saved.memory.duplicate ? ' (már volt)' : saved.memory.quarantined ? ' (karantén)' : ''));
    }

    var actions = '';
    if (role === 'user') {
      if (content) actions += msgActionButton('copy', msg.message_id, 'copy', 'Másolás', 'Üzenet másolása');
    } else if (status !== 'pending') {
      if (content) actions += msgActionButton('copy', msg.message_id, 'copy', 'Másolás', 'Válasz másolása');
      if (content && ttsSupported()) {
        actions += msgActionButton('speak', msg.message_id, 'volume', 'Felolvasás', 'Válasz felolvasása (Web Speech API)', state.speakingId === msg.message_id ? 'active' : '');
      }
      if (mode !== 'ghost' && mode !== 'sim') {
        actions += msgActionButton('regenerate', msg.message_id, 'refresh', 'Újragenerálás', 'Válasz újragenerálása');
      }
      if (content) {
        var savedTo = meta.saved_to || {};
        actions += msgActionButton('save-vault', msg.message_id, 'save', 'Vault', 'Mentés a Knowledge Vaultba', savedTo.vault ? 'active' : '', Boolean(savedTo.vault));
        actions += msgActionButton('save-memory', msg.message_id, 'save', 'Memória', 'Mentés a Shadow Memoryba', savedTo.memory ? 'active' : '', Boolean(savedTo.memory));
      }
    }

    var footer = '';
    if (actions || metaParts.length) {
      footer = '<div class="ac-msg-footer">' +
        (metaParts.length ? '<span class="ac-msg-meta">' + metaParts.map(function (part) { return '<span>' + esc(part) + '</span>'; }).join('') + '</span>' : '') +
        (actions ? '<span class="ac-msg-actions">' + actions + '</span>' : '') + '</div>';
    }

    wrap.innerHTML = avatar + '<div class="ac-msg-body">' + head + bubbleHTML + attachmentsHTML(msg) + tailHTML + footer + '</div>';
    return wrap;
  }

  function ensureMessagesArea() {
    if (!els.acMessages) return;
    if (els.acMessages.querySelector('.ac-empty') && !els.acMessages.querySelector('.ac-msg')) {
      els.acMessages.innerHTML = '';
    }
  }

  function renderMessages() {
    if (!els.acMessages) return;
    els.acMessages.innerHTML = '';
    if (!state.messages.length) {
      els.acMessages.innerHTML = state.emptyHTML || '<div class="ac-empty"><div class="ac-empty-eyebrow">DARCK NEURAL CORE · PHASE 11</div><h2 class="ac-empty-title">ASCENSION CHAT</h2><p class="ac-empty-sub">Kezdj el egy új beszélgetést, vagy tölts be egy mentett beszélgetést az előzményekből.</p></div>';
      updateJumpButton();
      return;
    }
    var frag = document.createDocumentFragment();
    state.messages.forEach(function (m) { frag.appendChild(buildMessageElement(m)); });
    els.acMessages.appendChild(frag);
    updateJumpButton();
  }

  function pushMessage(msg) {
    if (!msg) return null;
    state.messages.push(msg);
    ensureMessagesArea();
    var node = buildMessageElement(msg);
    els.acMessages.appendChild(node);
    updateJumpButton();
    return node;
  }

  function findMessage(messageId) {
    var id = Number(messageId);
    for (var i = 0; i < state.messages.length; i++) {
      if (Number(state.messages[i].message_id) === id) return state.messages[i];
    }
    return null;
  }

  function replaceMessageElement(msg) {
    if (!els.acMessages || !msg) return null;
    var old = els.acMessages.querySelector('.ac-msg[data-message-id="' + String(msg.message_id) + '"]');
    var fresh = buildMessageElement(msg);
    if (old && old.parentNode === els.acMessages) {
      old.parentNode.replaceChild(fresh, old);
    } else {
      ensureMessagesArea();
      els.acMessages.appendChild(fresh);
    }
    return fresh;
  }

  function isNearBottom() {
    if (!els.acMessages) return true;
    var m = els.acMessages;
    return (m.scrollHeight - m.scrollTop - m.clientHeight) < 160;
  }

  function scrollToBottom(force) {
    if (!els.acMessages) return;
    if (force || isNearBottom()) {
      els.acMessages.scrollTop = els.acMessages.scrollHeight;
      updateJumpButton();
    }
  }

  function updateJumpButton() {
    if (!els.acJumpBottom || !els.acMessages) return;
    var show = state.messages.length > 0 && !isNearBottom();
    els.acJumpBottom.classList.toggle('hidden', !show);
  }

  /* ------------------------------------------------------------------------
   * Conversation history sidebar
   * ---------------------------------------------------------------------- */

  function convTime(conv) {
    return parseDate(conv.last_message_at || conv.updated_at || conv.created_at);
  }

  function sortConversations() {
    state.conversations.sort(function (a, b) {
      if (Boolean(a.pinned) !== Boolean(b.pinned)) return a.pinned ? -1 : 1;
      var ta = convTime(a), tb = convTime(b);
      return (tb ? tb.getTime() : 0) - (ta ? ta.getTime() : 0);
    });
  }

  function renderConversationList() {
    if (!els.acHistoryList) return;
    var items = state.conversations || [];
    if (els.acHistoryCount) {
      els.acHistoryCount.textContent = state.searchQuery
        ? items.length + ' találat'
        : items.length + ' beszélgetés';
    }
    if (!items.length) {
      els.acHistoryList.innerHTML = '<div class="ac-history-empty">' +
        (state.searchQuery
          ? 'Nincs a keresésnek megfelelő beszélgetés.<br>Próbálj más kulcsszót.'
          : 'Még nincs mentett beszélgetés.<br>Indíts egy újat, és az első üzenettől kezdve itt jelenik meg.') +
        '</div>';
      return;
    }
    var html = items.map(function (c) {
      var cid = Number(c.conversation_id);
      var active = state.currentId === cid;
      var title = c.title || 'Új beszélgetés';
      var preview = cleanText(c.preview || '', 90) || 'Még nincs üzenet';
      var count = Number(c.message_count) || 0;
      var mode = { chat: 'chat', oracle: 'oracle', ghost: 'ghost', simulation: 'sim' }[c.mode] || c.mode || 'chat';
      return '<div class="ac-conv-item' + (active ? ' active' : '') + '" role="listitem" tabindex="0" data-ac-conv-id="' + cid + '" aria-current="' + (active ? 'true' : 'false') + '">' +
        '<div class="ac-conv-item-main">' +
        '<div class="ac-conv-item-title">' + (c.pinned ? '<span class="ac-conv-pin" title="Kitűzött">' + icon('pin', 11) + '</span>' : '') + '<span>' + esc(title) + '</span></div>' +
        '<div class="ac-conv-item-preview">' + esc(preview) + '</div>' +
        '<div class="ac-conv-item-meta"><span>' + count + ' üzenet</span><span>·</span><span>' + esc(fmtRel(c.last_message_at || c.updated_at || c.created_at)) + '</span><span class="ac-mini-tag">' + esc(mode) + '</span></div>' +
        '</div>' +
        '<div class="ac-conv-item-actions">' +
        '<button type="button" class="ac-conv-act" data-ac-action="pin" title="' + (c.pinned ? 'Kitűzés levétele' : 'Kitűzés') + '" aria-label="' + (c.pinned ? 'Kitűzés levétele' : 'Kitűzés') + '">' + icon('pin', 13) + '</button>' +
        '<button type="button" class="ac-conv-act" data-ac-action="rename" title="Átnevezés" aria-label="Átnevezés">' + icon('edit', 13) + '</button>' +
        '<button type="button" class="ac-conv-act" data-ac-action="delete" title="Törlés" aria-label="Törlés">' + icon('trash', 13) + '</button>' +
        '</div></div>';
    }).join('');
    els.acHistoryList.innerHTML = html;
  }

  function loadConversations() {
    var seq = (state.convListSeq || 0) + 1;
    state.convListSeq = seq;
    var path = '/api/chat/conversations?limit=100';
    if (state.searchQuery) path += '&q=' + encodeURIComponent(state.searchQuery);
    return api(path).then(function (res) {
      if (seq !== state.convListSeq) return; // a newer request superseded this one
      state.conversations = res.items || [];
      sortConversations();
      renderConversationList();
    }).catch(function (err) {
      if (seq !== state.convListSeq) return;
      if (els.acHistoryList) els.acHistoryList.innerHTML = '<div class="ac-history-empty">Az előzmények betöltése nem sikerült.<br>' + esc(errMsg(err)) + '</div>';
    });
  }

  function conversationFromState(convId) {
    var id = Number(convId);
    for (var i = 0; i < state.conversations.length; i++) {
      if (Number(state.conversations[i].conversation_id) === id) return state.conversations[i];
    }
    return null;
  }

  function upsertConversationInList(conv) {
    if (!conv) return;
    var cid = Number(conv.conversation_id);
    var idx = -1;
    for (var i = 0; i < state.conversations.length; i++) {
      if (Number(state.conversations[i].conversation_id) === cid) { idx = i; break; }
    }
    if (state.searchQuery) {
      // While a search filter is active, only update entries already present.
      if (idx >= 0) {
        state.conversations[idx] = Object.assign({}, state.conversations[idx], conv);
        sortConversations(); renderConversationList();
      }
      return;
    }
    if (idx >= 0) state.conversations[idx] = Object.assign({}, state.conversations[idx], conv);
    else state.conversations.unshift(conv);
    sortConversations();
    renderConversationList();
  }

  function applyConversationSummary(conv) {
    if (!conv) return;
    state.currentId = Number(conv.conversation_id);
    state.currentConv = Object.assign({}, state.currentConv || {}, conv);
    try { localStorage.setItem('dnc_ac_last_conv', String(state.currentId)); } catch (e) {}
    renderHeader();
  }

  /* ------------------------------------------------------------------------
   * Tray cleanup / new chat / conversation loading
   * ---------------------------------------------------------------------- */

  function clearTray(deleteRemote) {
    var old = state.tray.slice();
    state.tray = [];
    renderTray();
    if (deleteRemote) {
      old.forEach(function (it) {
        if (it.attachment && it.attachment.attachment_id && it.attachment.message_id === null) {
          api('/api/chat/attachments/' + it.attachment.attachment_id, { method: 'DELETE' }).catch(function () {});
        }
      });
    }
  }

  function resetCurrentChat(opts) {
    opts = opts || {};
    if (state.activeRun) {
      if (!opts.silent) toast('Előbb szakítsd meg a folyamatban lévő választ.');
      return false;
    }
    stopSpeaking();
    clearTray(true);
    state.currentId = null;
    state.currentConv = null;
    state.messages = [];
    state.simulations = [];
    state.pendingGhostReload = false;
    state.oracleLast = null;
    try { localStorage.removeItem('dnc_ac_last_conv'); } catch (e) {}
    hideOracleResult();
    hideSimResult();
    renderHeader();
    renderMessages();
    updateComposerState();
    setHistoryOpen(false);
    if (!opts.silent && els.acInput) {
      autoGrow();
      window.setTimeout(function () { try { els.acInput.focus(); } catch (e) {} }, 30);
    }
    return true;
  }

  function notifyAiActivity(phase) {
    try {
      document.dispatchEvent(new CustomEvent('dnc:ai-activity', { detail: { phase: phase } }));
    } catch (e) {}
    // Share real chat activity with the central state store, so the digital eye
    // on the overview page switches to PROCESSING while an AI reply is generated.
    try {
      if (window.DNCState && typeof window.DNCState.setChatProcessing === 'function') {
        window.DNCState.setChatProcessing(phase === 'processing');
      }
    } catch (e) {}
  }

  function streamUrlForRun(runId) {
    return '/api/chat/runs/' + encodeURIComponent(runId) + '/stream';
  }

  function resumeActiveRun(run) {
    if (!run) return;
    var msg = findMessage(run.assistant_message_id);
    if (!msg) return;
    msg.status = 'pending';
    msg.provider = msg.provider || run.provider;
    msg.model = msg.model || run.model;
    var dom = els.acMessages ? els.acMessages.querySelector('.ac-msg[data-message-id="' + String(msg.message_id) + '"]') : null;
    if (!dom) dom = replaceMessageElement(msg);
    startStream(streamUrlForRun(run.run_id), run, msg, dom);
  }

  function applyConversationDetail(conv, opts) {
    opts = opts || {};
    var cid = Number(conv.conversation_id);
    state.currentId = cid;
    state.currentConv = Object.assign({}, conv);
    state.messages = (conv.messages || []).slice();
    state.pendingGhostReload = false;
    try { localStorage.setItem('dnc_ac_last_conv', String(cid)); } catch (e) {}
    renderHeader();
    renderMessages();
    updateComposerState();
    syncGhostPlaceholders();
    if (conv.active_runs && conv.active_runs.length) {
      resumeActiveRun(conv.active_runs[0]);
    }
    if (!opts.keepScroll) {
      window.requestAnimationFrame(function () { scrollToBottom(true); });
    }
    loadSimulations();
  }

  function loadConversation(convId) {
    if (!state.operational) return Promise.resolve(null);
    if (state.activeRun) {
      toast('Előbb szakítsd meg a folyamatban lévő választ.');
      setHistoryOpen(false);
      return Promise.resolve(null);
    }
    var id = Number(convId);
    if (!id) return Promise.resolve(null);
    if (state.currentId === id) {
      setHistoryOpen(false);
      return Promise.resolve(null);
    }
    stopSpeaking();
    return api('/api/chat/conversations/' + id).then(function (res) {
      if (state.activeRun) return null;
      clearTray(true);
      applyConversationDetail(res.conversation, {});
      setHistoryOpen(false);
      if (els.acInput) {
        window.setTimeout(function () { try { els.acInput.focus(); } catch (e) {} }, 30);
      }
      return res;
    }).catch(function (err) {
      if (err.status === 404) {
        toast('Ez a beszélgetés már nem létezik.');
        if (state.currentId === id) resetCurrentChat({ silent: true });
        loadConversations();
      } else {
        toast('A beszélgetés betöltése nem sikerült: ' + errMsg(err));
      }
      return null;
    });
  }

  function reloadCurrentConversation() {
    var cid = state.currentId;
    if (!cid) return Promise.resolve(null);
    return api('/api/chat/conversations/' + cid).then(function (res) {
      if (state.currentId !== cid || !res || !res.conversation) return null;
      if (state.activeRun) { state.pendingGhostReload = true; return null; }
      applyConversationDetail(res.conversation, { preserveTray: true, keepScroll: false });
      return res;
    }).catch(function () { return null; });
  }

  /* ------------------------------------------------------------------------
   * SSE streaming engine (fetch + ReadableStream, POST cancel, reconnect by reload)
   * ---------------------------------------------------------------------- */

  function paintStream(stream) {
    if (!stream || stream.finished) return;
    if (!stream.element || !stream.element.isConnected) return;
    var bubble = stream.element.querySelector('.ac-msg-bubble');
    if (!bubble) return;
    var near = isNearBottom();
    if (stream.buffer) {
      bubble.innerHTML = '<div class="ac-md">' + renderMarkdown(stream.buffer) + '</div><span class="ac-caret" aria-hidden="true"></span>';
    } else {
      bubble.innerHTML = typingHTML('Gondolkodom…');
    }
    if (near) scrollToBottom(true);
  }

  function scheduleStreamRender(stream) {
    if (!stream || stream.finished || stream.raf) return;
    stream.raf = window.requestAnimationFrame(function () {
      stream.raf = null;
      paintStream(stream);
    });
  }

  function processSSEBlock(block, stream) {
    if (!block || !block.trim() || stream.finished) return;
    var eventName = 'message';
    var dataLines = [];
    block.split(/\r?\n/).forEach(function (line) {
      if (!line || line.charAt(0) === ':') return;
      if (line.indexOf('event:') === 0) eventName = line.slice(6).trim();
      else if (line.indexOf('data:') === 0) dataLines.push(line.slice(5).trim());
    });
    if (!dataLines.length) return;
    var raw = dataLines.join('\n');
    var data;
    try { data = JSON.parse(raw); } catch (e) { data = { text: raw }; }
    handleStreamEvent(eventName, data, stream);
  }

  function handleStreamEvent(eventName, data, stream) {
    if (!stream || stream.finished) return;
    data = data || {};
    if (eventName === 'start') {
      if (data.provider) stream.provider = data.provider;
      if (data.model) stream.model = data.model;
      return;
    }
    if (eventName === 'delta') {
      var text = typeof data.text === 'string' ? data.text : (typeof data.delta === 'string' ? data.delta : '');
      if (text) {
        stream.buffer += text;
        scheduleStreamRender(stream);
      }
      return;
    }
    if (eventName === 'done' || eventName === 'aborted' || eventName === 'error') {
      finishStream(eventName, data, stream);
    }
    // 'ping' and unknown events are ignored
  }

  function setStreamMessage(msg) {
    var idx = -1;
    for (var i = 0; i < state.messages.length; i++) {
      if (Number(state.messages[i].message_id) === Number(msg.message_id)) { idx = i; break; }
    }
    if (idx >= 0) state.messages[idx] = msg;
    else state.messages.push(msg);
    return replaceMessageElement(msg);
  }

  function finishStream(eventName, data, stream) {
    if (stream.finished) return;
    stream.finished = true;
    if (stream.raf) { window.cancelAnimationFrame(stream.raf); stream.raf = null; }
    if (stream.cancelTimer) { window.clearTimeout(stream.cancelTimer); stream.cancelTimer = null; }
    data = data || {};
    var msg = data.message || null;
    if (!msg) {
      var current = findMessage(stream.messageId) || {
        message_id: stream.messageId, role: 'assistant', content: '', attachments: [],
        provider: stream.provider, model: stream.model,
        metadata: { mode: (stream.run && stream.run.mode) || 'chat' }
      };
      msg = Object.assign({}, current, {
        content: typeof data.content === 'string' ? data.content : (stream.buffer || current.content || ''),
        status: eventName === 'done' ? 'completed' : (eventName === 'aborted' ? 'aborted' : 'error'),
        error: data.error || (eventName === 'error' ? 'A válasz generálása nem sikerült.' : null)
      });
    }
    if (!msg.attachments) msg.attachments = [];
    if (!msg.metadata) msg.metadata = {};

    setStreamMessage(msg);
    if (state.activeRun === stream) state.activeRun = null;
    updateComposerState();
    updateHeaderMeta();
    scrollToBottom(false);
    updateJumpButton();

    if (eventName === 'error') {
      toast('Hiba a válasz generálása közben: ' + (msg.error || data.error || 'ismeretlen hiba'));
      notifyAiActivity('error');
    } else if (eventName === 'done') {
      notifyAiActivity('success');
    } else {
      notifyAiActivity('idle');
    }
    loadConversations();
    refreshStatus();
    if (state.pendingGhostReload) {
      state.pendingGhostReload = false;
      reloadCurrentConversation();
    }
  }

  function finalizeLocal(stream, eventName, content, errorMessage, status) {
    if (stream.finished) return;
    stream.finished = true;
    if (stream.raf) { window.cancelAnimationFrame(stream.raf); stream.raf = null; }
    if (stream.cancelTimer) { window.clearTimeout(stream.cancelTimer); stream.cancelTimer = null; }
    var current = findMessage(stream.messageId) || {
      message_id: stream.messageId, role: 'assistant', content: '', attachments: [],
      provider: stream.provider, model: stream.model,
      metadata: { mode: (stream.run && stream.run.mode) || 'chat' }
    };
    var msg = Object.assign({}, current, {
      content: content || current.content || '',
      status: status || 'error',
      error: errorMessage || null,
      attachments: current.attachments || []
    });
    msg.metadata = Object.assign({}, current.metadata || {}, { status: msg.status });

    setStreamMessage(msg);
    if (state.activeRun === stream) state.activeRun = null;
    updateComposerState();
    updateHeaderMeta();
    scrollToBottom(false);
    updateJumpButton();

    if (msg.status === 'error') {
      toast('Hiba: ' + (errorMessage || 'A válasz nem érkezett meg.'));
      notifyAiActivity('error');
    } else if (msg.status === 'aborted') {
      toast('A válasz megszakítva.');
      notifyAiActivity('idle');
    } else {
      notifyAiActivity('success');
    }
    loadConversations();
    refreshStatus();
    if (state.pendingGhostReload) {
      state.pendingGhostReload = false;
      reloadCurrentConversation();
    }
  }

  function recoverStream(stream, attempt) {
    if (!stream || stream.finished) return;
    var cid = state.currentId;
    if (!cid) {
      finalizeLocal(stream, 'error', stream.buffer, 'A válaszfolyam váratlanul lezárult.', 'error');
      return;
    }
    api('/api/chat/conversations/' + cid).then(function (res) {
      if (stream.finished) return;
      var conv = res && res.conversation;
      var msg = null;
      if (conv && conv.messages) {
        for (var i = 0; i < conv.messages.length; i++) {
          if (Number(conv.messages[i].message_id) === Number(stream.messageId)) { msg = conv.messages[i]; break; }
        }
      }
      if (msg && msg.status !== 'pending') {
        var ev = (msg.status === 'completed' || msg.status === 'complete') ? 'done' : (msg.status === 'aborted' ? 'aborted' : 'error');
        finishStream(ev, { run: stream.run, message: msg, error: msg.error }, stream);
        return;
      }
      if (attempt < 12) {
        window.setTimeout(function () { recoverStream(stream, attempt + 1); }, 450);
      } else {
        finalizeLocal(stream, 'error', stream.buffer, 'A válaszfolyam váratlanul megszakadt, és a szerver nem küldött befejező eseményt.', 'error');
      }
    }).catch(function () {
      if (attempt < 3) {
        window.setTimeout(function () { recoverStream(stream, attempt + 1); }, 550);
      } else {
        finalizeLocal(stream, 'error', stream.buffer, 'Kapcsolódási hiba a válaszfolyam olvasása közben.', 'error');
      }
    });
  }

  function handleStreamEnd(stream) {
    if (!stream || stream.finished) return;
    recoverStream(stream, 0);
  }

  function handleStreamFailure(err, stream) {
    if (!stream || stream.finished) return;
    if (err && err.name === 'AbortError') {
      if (stream.cancelRequested) {
        finalizeLocal(stream, 'aborted', stream.buffer, 'A válasz megszakítva.', 'aborted');
      } else {
        finalizeLocal(stream, 'error', stream.buffer, 'A stream kapcsolat megszakadt.', 'error');
      }
      return;
    }
    // Best-effort: ask the backend to stop the orphaned run.
    api('/api/chat/runs/' + encodeURIComponent(stream.runId) + '/cancel', { method: 'POST' }).catch(function () {});
    finalizeLocal(stream, 'error', stream.buffer, 'Kapcsolódási hiba a válaszfolyam közben: ' + errMsg(err), 'error');
  }

  function startStream(streamUrl, run, assistantMsg, existingEl) {
    if (!assistantMsg) return;
    assistantMsg.status = 'pending';
    if (!assistantMsg.attachments) assistantMsg.attachments = [];
    if (!findMessage(assistantMsg.message_id)) state.messages.push(assistantMsg);

    var dom = existingEl || (els.acMessages ? els.acMessages.querySelector('.ac-msg[data-message-id="' + String(assistantMsg.message_id) + '"]') : null);
    if (!dom) {
      ensureMessagesArea();
      dom = buildMessageElement(assistantMsg);
      els.acMessages.appendChild(dom);
    }

    var stream = {
      run: run,
      runId: run.run_id,
      messageId: assistantMsg.message_id,
      provider: (run && run.provider) || assistantMsg.provider || '',
      model: (run && run.model) || assistantMsg.model || '',
      buffer: assistantMsg.content || '',
      element: dom,
      controller: new AbortController(),
      cancelRequested: false,
      cancelTimer: null,
      finished: false,
      raf: null
    };
    state.activeRun = stream;
    notifyAiActivity('processing');
    updateComposerState();
    updateHeaderMeta();
    scrollToBottom(true);
    paintStream(stream);

    var targetUrl = streamUrl || streamUrlForRun(stream.runId);
    fetch(targetUrl, {
      method: 'GET',
      headers: { 'Accept': 'text/event-stream' },
      credentials: 'same-origin',
      cache: 'no-store',
      signal: stream.controller.signal
    }).then(function (res) {
      if (!res.ok || !res.body) {
        return res.text().then(function (txt) {
          var msg = 'HTTP ' + res.status;
          try { var d = JSON.parse(txt); if (d && d.error) msg = d.error; } catch (e) {}
          throw new Error(msg);
        });
      }
      var reader = res.body.getReader();
      var decoder = new TextDecoder('utf-8');
      var sseBuf = '';

      function pump() {
        reader.read().then(function (chunk) {
          if (stream.finished) {
            try { reader.cancel(); } catch (e) {}
            return;
          }
          if (chunk.done) {
            try { sseBuf += decoder.decode(); } catch (e) {}
            if (sseBuf.trim()) {
              sseBuf.split(/\r?\n\r?\n/).forEach(function (block) { processSSEBlock(block, stream); });
            }
            if (!stream.finished) handleStreamEnd(stream);
            return;
          }
          sseBuf += decoder.decode(chunk.value, { stream: true });
          var parts = sseBuf.split(/\r?\n\r?\n/);
          sseBuf = parts.pop();
          parts.forEach(function (block) { processSSEBlock(block, stream); });
          if (!stream.finished) pump();
        }).catch(function (err) {
          handleStreamFailure(err, stream);
        });
      }
      pump();
    }).catch(function (err) {
      if (stream.finished) return;
      handleStreamFailure(err, stream);
    });
  }

  function cancelActiveRun() {
    var stream = state.activeRun;
    if (!stream || stream.finished || stream.cancelRequested) return;
    stream.cancelRequested = true;
    updateComposerState();
    updateHeaderMeta();
    api('/api/chat/runs/' + encodeURIComponent(stream.runId) + '/cancel', { method: 'POST' }).then(function () {
      if (stream.finished) return;
      // Safety net: if the SSE stream does not deliver its terminal event, abort the read locally.
      stream.cancelTimer = window.setTimeout(function () {
        if (state.activeRun === stream && !stream.finished) {
          try { stream.controller.abort(); } catch (e) {}
        }
      }, 5000);
    }).catch(function (err) {
      if (stream.finished) return;
      stream.cancelRequested = false;
      if (stream.cancelTimer) { window.clearTimeout(stream.cancelTimer); stream.cancelTimer = null; }
      updateComposerState();
      updateHeaderMeta();
      toast('A megszakítási kérés nem jutott el a szerverhez: ' + errMsg(err));
    });
  }

  /* ------------------------------------------------------------------------
   * Sending, slash commands, regenerating, saving
   * ---------------------------------------------------------------------- */

  function ensureConversation() {
    if (state.currentId) return Promise.resolve(state.currentId);
    var sel = getSelection();
    if (!sel.provider || !sel.model) {
      return Promise.reject(new Error('Nincs elérhető AI modell. Válassz elérhető modellt, vagy ellenőrizd a provider konfigurációt.'));
    }
    return api('/api/chat/conversations', { method: 'POST', json: { provider: sel.provider, model: sel.model } }).then(function (res) {
      var conv = res.conversation;
      state.currentId = Number(conv.conversation_id);
      state.currentConv = Object.assign({}, conv);
      state.messages = [];
      state.simulations = [];
      try { localStorage.setItem('dnc_ac_last_conv', String(state.currentId)); } catch (e) {}
      renderHeader();
      renderMessages();
      updateComposerState();
      upsertConversationInList(conv);
      return state.currentId;
    });
  }

  function handleSendResult(res) {
    if (!res) return;
    if (res.conversation) applyConversationSummary(res.conversation);
    if (res.user_message) pushMessage(res.user_message);
    scrollToBottom(true);

    if (res.kind === 'run') {
      if (res.assistant_message) {
        var node = pushMessage(res.assistant_message);
        startStream(res.stream_url, res.run, res.assistant_message, node);
      }
    } else if (res.kind === 'ghost_task') {
      var task = res.task;
      if (task && task.task_id) {
        state.ghostTasks = state.ghostTasks.filter(function (t) { return Number(t.task_id) !== Number(task.task_id); });
        state.ghostTasks.unshift(task);
        renderGhostTasks();
        ensureGhostPolling();
        addGhostPlaceholder(task);
        toast('GHOST AGENT elindult a háttérben. Az eredmény elkészültkor bekerül a beszélgetésbe.');
      }
    } else if (res.kind === 'simulation') {
      if (res.assistant_message) pushMessage(res.assistant_message);
      if (res.simulation) {
        state.simulations = state.simulations.filter(function (s) { return Number(s.simulation_id) !== Number(res.simulation.simulation_id); });
        state.simulations.unshift(res.simulation);
      }
      toast('Simuláció elkészült — az eredmény a beszélgetésben látható.');
      refreshStatus();
    }
    updateComposerState();
    updateHeaderMeta();
    scrollToBottom(true);
    loadConversations();
  }

  function clearComposerAfterSend() {
    if (els.acInput) {
      els.acInput.value = '';
      autoGrow();
    }
    // Attachments are now bound to the sent message; clear the tray without deleting them.
    state.tray = [];
    renderTray();
  }

  function sendCurrentMessage() {
    if (!state.operational) { toast('Az Ascension Chat modul nem aktív.'); return Promise.resolve(false); }
    if (state.activeRun) { toast('Előbb szakítsd meg a folyamatban lévő választ.'); return Promise.resolve(false); }
    if (state.sending) return Promise.resolve(false);
    if (hasUploading()) { toast('Várakozz, amíg a feltöltés befejeződik.'); return Promise.resolve(false); }

    var raw = els.acInput ? els.acInput.value.trim() : '';
    var readyIds = state.tray.filter(function (it) { return !it.uploading && it.attachment && it.attachment.attachment_id; })
      .map(function (it) { return it.attachment.attachment_id; });
    if (!raw && !readyIds.length) {
      toast('Írj be egy üzenetet vagy csatolj fájlt.');
      if (els.acInput) els.acInput.focus();
      return Promise.resolve(false);
    }
    var sel = getSelection();
    if (!sel.provider || !sel.model) {
      toast('Nincs elérhető AI modell. Válassz modellt vagy ellenőrizd a provider beállításokat.');
      return Promise.resolve(false);
    }

    state.sending = true;
    notifyAiActivity('processing');
    updateComposerState();
    return ensureConversation().then(function (cid) {
      return api('/api/chat/conversations/' + cid + '/messages', {
        method: 'POST',
        json: { content: raw, provider: sel.provider, model: sel.model, attachment_ids: readyIds }
      });
    }).then(function (res) {
      state.sending = false;
      clearComposerAfterSend();
      handleSendResult(res);
      return true;
    }, function (err) {
      state.sending = false;
      updateComposerState();
      toast('Küldési hiba: ' + errMsg(err));
      return false;
    });
  }

  function regenerateMessage(messageId) {
    if (!state.operational) return;
    if (state.activeRun || state.sending) { toast('Előbb várd meg vagy szakítsd meg a folyamatban lévő választ.'); return; }
    var id = Number(messageId);
    if (!id) return;
    var sel = getSelection();
    state.sending = true;
    updateComposerState();
    api('/api/chat/messages/' + id + '/regenerate', {
      method: 'POST',
      json: { provider: sel.provider || undefined, model: sel.model || undefined }
    }).then(function (res) {
      state.sending = false;
      if (res.conversation) applyConversationSummary(res.conversation);
      if (res.assistant_message) {
        var msg = res.assistant_message;
        msg.status = 'pending';
        if (!msg.attachments) msg.attachments = [];
        var node = setStreamMessage(msg);
        startStream(res.stream_url, res.run, msg, node);
      } else {
        updateComposerState();
      }
      loadConversations();
    }, function (err) {
      state.sending = false;
      updateComposerState();
      toast('Az újragenerálás nem indult el: ' + errMsg(err));
    });
  }

  function saveMessageTo(messageId, target) {
    if (!state.operational) return;
    var id = Number(messageId);
    if (!id) return;
    var btn = els.acMessages ? els.acMessages.querySelector('.ac-msg-act[data-ac-msg-action="save-' + target + '"][data-message-id="' + id + '"]') : null;
    if (btn) btn.disabled = true;
    api('/api/chat/messages/' + id + '/save', { method: 'POST', json: { target: target } }).then(function (res) {
      if (res.message) setStreamMessage(res.message);
      var saved = res.saved || {};
      if (target === 'vault') {
        if (saved.duplicate) {
          toast('Ez a válasz már szerepelt a Knowledge Vaultban (ID: ' + saved.knowledge_id + ').');
        } else {
          toast('Mentve a Knowledge Vaultba (ID: ' + saved.knowledge_id + ', státusz: ' + (saved.verification_status || 'n/a') + ').');
        }
      } else {
        if (saved.duplicate) {
          toast('Ez a válasz már szerepelt a Shadow Memoryban (ID: ' + saved.memory_id + ').');
        } else if (saved.quarantined) {
          toast('Mentve a Shadow Memoryba karanténban (ID: ' + saved.memory_id + ').');
        } else {
          toast('Mentve a Shadow Memoryba (ID: ' + saved.memory_id + ').');
        }
      }
      refreshStatus();
    }, function (err) {
      toast('A mentés nem sikerült: ' + errMsg(err));
      var b = els.acMessages ? els.acMessages.querySelector('.ac-msg-act[data-ac-msg-action="save-' + target + '"][data-message-id="' + id + '"]') : null;
      if (b) b.disabled = false;
    });
  }

  function handleMessageAction(action, messageId, btn) {
    var msg = findMessage(messageId);
    if (action === 'copy') {
      if (!msg || !msg.content) return;
      copyText(msg.content).then(function (ok) {
        if (ok) toast('Válasz a vágólapra másolva.');
        else toast('A másolás nem sikerült.');
      });
    } else if (action === 'speak') {
      if (msg) speakMessage(msg);
    } else if (action === 'regenerate') {
      regenerateMessage(messageId);
    } else if (action === 'save-vault') {
      saveMessageTo(messageId, 'vault');
    } else if (action === 'save-memory') {
      saveMessageTo(messageId, 'memory');
    }
  }

  function handleMessagesClick(ev) {
    var copyBtn = ev.target.closest ? ev.target.closest('[data-ac-copy-code]') : null;
    if (copyBtn) { ev.preventDefault(); handleCodeCopy(copyBtn); return; }
    var suggest = ev.target.closest ? ev.target.closest('[data-ac-suggest]') : null;
    if (suggest && els.acInput) {
      ev.preventDefault();
      els.acInput.value = suggest.getAttribute('data-ac-suggest') || '';
      autoGrow();
      els.acInput.focus();
      return;
    }
    var act = ev.target.closest ? ev.target.closest('[data-ac-msg-action]') : null;
    if (act) {
      ev.preventDefault();
      if (act.disabled) return;
      handleMessageAction(act.getAttribute('data-ac-msg-action'), act.getAttribute('data-message-id'), act);
    }
  }

  /* ------------------------------------------------------------------------
   * Uploads, attachment tray, Vision Intelligence
   * ---------------------------------------------------------------------- */

  function findTrayIndex(tempId) {
    for (var i = 0; i < state.tray.length; i++) {
      if (state.tray[i].tempId === tempId) return i;
    }
    return -1;
  }

  function renderTray() {
    if (!els.acAttachTray) return;
    if (!state.tray.length) {
      els.acAttachTray.classList.add('hidden');
      els.acAttachTray.innerHTML = '';
      return;
    }
    els.acAttachTray.classList.remove('hidden');
    els.acAttachTray.innerHTML = state.tray.map(function (it) {
      var name = it.attachment ? (it.attachment.filename || 'melléklet') : (it.fileName || 'fájl');
      if (it.uploading) {
        return '<div class="ac-att-item uploading" data-tray-id="' + esc(it.tempId) + '">' +
          '<span class="ac-spin" aria-hidden="true"></span>' +
          '<div class="ac-att-info"><span class="ac-att-name" title="' + esc(name) + '">' + esc(name) + '</span>' +
          '<span class="ac-att-sub">Feltöltés… · ' + esc(fmtBytes(it.size)) + '</span></div></div>';
      }
      var a = it.attachment;
      var isImage = a.kind === 'image';
      var thumb = isImage
        ? '<img class="ac-att-thumb" src="' + esc(a.content_url || '') + '" alt="' + esc(name) + '">'
        : '<span class="ac-att-thumb-icon">' + icon('file', 15) + '</span>';
      var vision = a.vision || (a.metadata && a.metadata.vision) || null;
      var visionBtn = isImage
        ? '<button type="button" class="ac-att-mini-btn" data-ac-tray-action="vision" title="Vision Intelligence elemzés (helyi metaadat, vagy vision-képes modell)">' + icon('eye', 11) + '<span>Vision</span></button>'
        : '';
      return '<div class="ac-att-item" data-tray-id="' + esc(it.tempId) + '">' + thumb +
        '<div class="ac-att-info"><span class="ac-att-name" title="' + esc(name) + '">' + esc(name) + '</span>' +
        '<span class="ac-att-sub">' + esc((a.kind || 'file') + ' · ' + fmtBytes(a.size_bytes)) + (a.width && a.height ? ' · ' + a.width + '×' + a.height : '') + (vision ? ' · Vision ✓' : '') + '</span></div>' +
        visionBtn +
        '<button type="button" class="ac-att-remove" data-ac-tray-action="remove" title="Eltávolítás" aria-label="Melléklet eltávolítása">' + icon('close', 13) + '</button></div>';
    }).join('');
  }

  function handleTrayClick(ev) {
    var btn = ev.target.closest ? ev.target.closest('[data-ac-tray-action]') : null;
    if (!btn) return;
    var item = btn.closest('[data-tray-id]');
    if (!item) return;
    var tempId = item.getAttribute('data-tray-id');
    var idx = findTrayIndex(tempId);
    if (idx < 0) return;
    var entry = state.tray[idx];
    var action = btn.getAttribute('data-ac-tray-action');

    if (action === 'remove') {
      if (entry.uploading) return;
      if (entry.attachment && entry.attachment.attachment_id && entry.attachment.message_id === null) {
        api('/api/chat/attachments/' + entry.attachment.attachment_id, { method: 'DELETE' }).catch(function () {});
      }
      state.tray.splice(idx, 1);
      renderTray();
    } else if (action === 'vision') {
      if (entry.uploading || !entry.attachment) return;
      runVisionOnAttachment(entry.attachment, btn);
    }
  }

  function uploadFile(file) {
    var tempId = 't' + (++state.traySeq);
    var capturedConv = state.currentId;
    state.tray.push({ tempId: tempId, uploading: true, fileName: file.name, size: file.size, attachment: null });
    renderTray();

    var fd = new FormData();
    fd.append('file', file, file.name);
    if (capturedConv) fd.append('conversation_id', String(capturedConv));

    api('/api/chat/uploads', { method: 'POST', body: fd }).then(function (res) {
      var att = res.attachment;
      var idx = findTrayIndex(tempId);
      if (idx < 0 || state.currentId !== capturedConv) {
        // The tray was cleared or the conversation changed while uploading: discard the orphan file.
        if (att && att.attachment_id) {
          api('/api/chat/attachments/' + att.attachment_id, { method: 'DELETE' }).catch(function () {});
        }
        return;
      }
      state.tray[idx].uploading = false;
      state.tray[idx].attachment = att;
      renderTray();
    }, function (err) {
      var idx = findTrayIndex(tempId);
      if (idx >= 0) {
        state.tray.splice(idx, 1);
        renderTray();
      }
      toast('Feltöltés elutasítva: ' + errMsg(err));
    });
  }

  function handleFiles(fileList) {
    if (!state.operational) { toast('Az Ascension Chat modul nem aktív.'); return; }
    if (state.activeRun || state.sending) { toast('Előbb fejezd be a folyamatban lévő választ, utána csatolhatsz fájlt.'); return; }
    var files = Array.prototype.slice.call(fileList || []);
    if (!files.length) return;
    var maxCount = Number(state.config.max_attachments_per_message) || 5;
    var maxBytes = Number(state.config.max_upload_bytes) || (10 * 1024 * 1024);
    var slots = maxCount - state.tray.length;
    if (slots <= 0) {
      toast('Legfeljebb ' + maxCount + ' melléklet csatolható egy üzenethez.');
      return;
    }
    var accepted = 0;
    for (var i = 0; i < files.length; i++) {
      if (accepted >= slots) { toast('Legfeljebb ' + maxCount + ' melléklet csatolható egy üzenethez.'); break; }
      var file = files[i];
      if (!file) continue;
      if (file.size === 0) { toast('„' + file.name + '” üres fájl, nem tölthető fel.'); continue; }
      if (file.size > maxBytes) {
        toast('„' + file.name + '” túl nagy (' + fmtBytes(file.size) + '). A limit ' + fmtBytes(maxBytes) + '.');
        continue;
      }
      uploadFile(file);
      accepted++;
    }
  }

  function runVisionOnAttachment(attachment, btn) {
    if (state.activeRun || state.sending) { toast('Előbb fejezd be a folyamatban lévő választ.'); return; }
    if (!attachment || !attachment.attachment_id) return;
    if (btn) {
      if (btn.disabled) return;
      btn.disabled = true;
      var label = btn.querySelector('span');
      if (label) label.textContent = 'Elemzés…';
    }
    var sel = getSelection();
    api('/api/chat/attachments/' + attachment.attachment_id + '/vision', {
      method: 'POST',
      json: { provider: sel.provider || undefined, model: sel.model || undefined }
    }).then(function (res) {
      var vis = {
        mode: res.mode, description: res.description, provider: res.provider,
        model: res.model, created_at: res.created_at
      };
      attachment.vision = vis;
      attachment.metadata = attachment.metadata || {};
      attachment.metadata.vision = vis;
      state.tray.forEach(function (it) {
        if (it.attachment && Number(it.attachment.attachment_id) === Number(attachment.attachment_id)) it.attachment = attachment;
      });
      renderTray();
      var body = String(res.description || '');
      if (res.note) body += '\n\n' + String(res.note);
      if (res.local_metadata && typeof res.local_metadata === 'object' && Object.keys(res.local_metadata).length) {
        body += '\n\nHelyi metaadatok:\n' + JSON.stringify(res.local_metadata, null, 2);
      }
      body += '\n\nMód: ' + (res.mode || '—');
      if (res.provider) body += '\nProvider / modell: ' + res.provider + ' / ' + (res.model || '—');
      openDrawer('VISION INTELLIGENCE', attachment.filename || 'Kép elemzése', body);
      toast('Vision Intelligence elemzés elkészült.');
    }, function (err) {
      renderTray();
      toast('A Vision elemzés nem sikerült: ' + errMsg(err));
    });
  }

  /* ------------------------------------------------------------------------
   * Composer helpers
   * ---------------------------------------------------------------------- */

  function autoGrow() {
    if (!els.acInput) return;
    els.acInput.style.height = 'auto';
    var h = Math.min(els.acInput.scrollHeight || 24, 190);
    els.acInput.style.height = Math.max(24, h) + 'px';
  }

  /* ------------------------------------------------------------------------
   * Voice control (Web Speech API — browser-only STT/TTS) + speech commands
   * ---------------------------------------------------------------------- */

  state.voice = { rec: null, listening: false, baseText: '', skipEndApply: false };

  function getSpeechRecognitionCtor() {
    return window.SpeechRecognition || window.webkitSpeechRecognition || null;
  }

  function speechRecognitionSupported() {
    return typeof getSpeechRecognitionCtor() === 'function';
  }

  function updateVoiceUi() {
    var hint = els.acVoiceHint;
    var mic = els.acMicBtn;
    if (!hint || !mic) return;
    var supported = speechRecognitionSupported();
    var enabled = !state.voiceInfo || state.voiceInfo.enabled !== false;
    mic.disabled = !state.operational || !supported || !enabled;
    mic.classList.toggle('recording', Boolean(state.voice.listening));
    mic.setAttribute('aria-pressed', state.voice.listening ? 'true' : 'false');
    mic.setAttribute('aria-label', state.voice.listening ? 'Hangvezérlés kikapcsolása' : 'Hangvezérlés bekapcsolása');
    mic.innerHTML = icon(state.voice.listening ? 'mic_off' : 'mic', 18);

    if (!state.operational) {
      hint.className = 'ac-voice-hint';
      hint.textContent = '';
      return;
    }
    if (!enabled) {
      hint.className = 'ac-voice-hint';
      hint.textContent = 'A hangvezérlés ki van kapcsolva a konfigurációban.';
      mic.title = 'Hangvezérlés kikapcsolva';
      return;
    }
    if (!supported) {
      hint.className = 'ac-voice-hint';
      hint.textContent = 'A böngésző nem támogatja a hangbevitelt (Chrome/Edge szükséges).';
      mic.title = 'A böngésző nem támogatja a Web Speech API-t';
      return;
    }
    if (state.voice.listening) {
      hint.className = 'ac-voice-hint listening';
      hint.textContent = 'Hallgatom… Beszélj magyarul (kattints újra a leállításhoz).';
      mic.title = 'Hallgatás leállítása';
    } else {
      hint.className = 'ac-voice-hint available';
      hint.textContent = 'Hangvezérlés kész (hu-HU) · parancsok: „új beszélgetés”, „olvasd fel”, „törlés”, „küldés”';
      mic.title = 'Hangvezérlés bekapcsolása (Web Speech API, hu-HU)';
    }
  }

  function stopVoiceListening() {
    if (state.voice.rec && state.voice.listening) {
      try { state.voice.rec.stop(); } catch (e) {}
    }
  }

  function toggleVoice() {
    if (!state.operational) return;
    if (!speechRecognitionSupported()) {
      toast('A böngésző nem támogatja a hangbevitelt (Chrome/Edge szükséges).');
      return;
    }
    if (state.voiceInfo && state.voiceInfo.enabled === false) {
      toast('A hangvezérlés ki van kapcsolva a konfigurációban.');
      return;
    }
    if (state.voice.listening) {
      stopVoiceListening();
      return;
    }
    startVoice();
  }

  function startVoice() {
    var SR = getSpeechRecognitionCtor();
    if (!SR || !els.acInput) return;
    if (state.activeRun || state.sending) {
      // Voice commands can still be useful, but dictation should not collide with pending sends.
      // We allow listening; only commands that send are guarded by sendCurrentMessage().
    }
    try {
      var rec = new SR();
      state.voice.rec = rec;
      var base = els.acInput.value || '';
      state.voice.baseText = base && !/\s$/.test(base) ? base + ' ' : base;
      state.voice.skipEndApply = false;
      rec.lang = 'hu-HU';
      rec.continuous = true;
      rec.interimResults = true;
      rec.maxAlternatives = 1;
      rec.onstart = function () {
        state.voice.listening = true;
        updateVoiceUi();
      };
      rec.onresult = function (ev) { handleVoiceResult(ev); };
      rec.onerror = function (ev) {
        var code = (ev && ev.error) || 'unknown';
        state.voice.listening = false;
        updateVoiceUi();
        if (code === 'not-allowed' || code === 'service-not-allowed') {
          toast('A mikrofon használata nem engedélyezett. Engedélyezd a böngészőben az oldal számára.');
        } else if (code === 'no-speech') {
          toast('Nem érzékeltem beszédet. Próbáld újra.');
        } else if (code === 'audio-capture') {
          toast('Nem található mikrofon.');
        } else if (code === 'network') {
          toast('A böngésző beszédfelismerő szolgáltatása nem érhető el (hálózati hiba).');
        } else if (code !== 'aborted') {
          toast('Hangbemeneti hiba: ' + code);
        }
      };
      rec.onend = function () {
        if (state.voice.rec === rec) state.voice.rec = null;
        state.voice.listening = false;
        if (!state.voice.skipEndApply && els.acInput && state.operational) {
          els.acInput.value = state.voice.baseText;
          autoGrow();
        }
        state.voice.skipEndApply = false;
        updateVoiceUi();
      };
      rec.start();
      state.voice.listening = true;
      updateVoiceUi();
    } catch (e) {
      state.voice.listening = false;
      state.voice.rec = null;
      updateVoiceUi();
      toast('A hangvezérlés nem indítható el: ' + errMsg(e));
    }
  }

  function foldHungarian(s) {
    var low = String(s || '').toLowerCase();
    try { low = low.normalize('NFD').replace(/[\u0300-\u036f]/g, ''); } catch (e) {}
    return low.replace(/[.!?,;:]+$/g, '').replace(/\s+/g, ' ').trim();
  }

  function handleVoiceCommand(raw) {
    if (!raw) return false;
    var folded = foldHungarian(raw);
    if (!folded) return false;

    if (/^(uj beszelgetes|new chat)$/.test(folded)) {
      state.voice.baseText = '';
      state.voice.skipEndApply = true;
      if (els.acInput) els.acInput.value = '';
      stopVoiceListening();
      resetCurrentChat({});
      toast('Új beszélgetés indítva (hangparancs).');
      return true;
    }
    if (/^olvasd fel\b/.test(folded)) {
      speakLastAssistant();
      return true;
    }
    if (/^(torles|torold)\b/.test(folded)) {
      state.voice.baseText = '';
      if (els.acInput) { els.acInput.value = ''; autoGrow(); }
      toast('Bemenet törölve (hangparancs).');
      return true;
    }
    if (/^(kuldes|kuldd el|kuld el)\b/.test(folded) || folded === 'kuldes') {
      var text = state.voice.baseText.trim();
      state.voice.baseText = '';
      state.voice.skipEndApply = true;
      if (els.acInput) els.acInput.value = text;
      stopVoiceListening();
      sendCurrentMessage();
      return true;
    }
    return false;
  }

  function handleVoiceResult(ev) {
    if (!els.acInput) return;
    var interim = '';
    var finalText = '';
    for (var i = ev.resultIndex; i < ev.results.length; i++) {
      var res = ev.results[i];
      if (!res || !res[0]) continue;
      var txt = res[0].transcript || '';
      if (res.isFinal) finalText += txt;
      else interim += txt;
    }
    if (finalText) {
      var trimmed = finalText.trim();
      var handled = handleVoiceCommand(trimmed);
      if (!handled) state.voice.baseText += trimmed + ' ';
    }
    if (state.voice.skipEndApply) return;
    els.acInput.value = state.voice.baseText + interim;
    autoGrow();
  }

  /* ------------------------------------------------------------------------
   * Text-to-speech (speechSynthesis, hu-HU)
   * ---------------------------------------------------------------------- */

  function refreshSpeakButtons() {
    if (!els.acMessages) return;
    $all('.ac-msg-act[data-ac-msg-action="speak"]', els.acMessages).forEach(function (btn) {
      var on = state.speakingId !== null && Number(btn.getAttribute('data-message-id')) === Number(state.speakingId);
      btn.classList.toggle('active', on);
      btn.setAttribute('title', on ? 'Felolvasás leállítása' : 'Válasz felolvasása (Web Speech API)');
    });
  }

  function stopSpeaking() {
    if (!ttsSupported()) return;
    try { window.speechSynthesis.cancel(); } catch (e) {}
    if (state.speakingId !== null) {
      state.speakingId = null;
      refreshSpeakButtons();
    }
  }

  function speakMessage(msg) {
    if (!ttsSupported()) { toast('A böngésző nem támogatja a felolvasást.'); return; }
    if (!msg || !msg.content) { toast('Nincs felolvasható tartalom.'); return; }
    var id = Number(msg.message_id);
    if (state.speakingId === id) {
      stopSpeaking();
      return;
    }
    stopSpeaking();
    var plain = markdownToPlain(msg.content);
    if (!plain) { toast('Nincs felolvasható tartalom.'); return; }
    var utter = new window.SpeechSynthesisUtterance(plain.slice(0, 4000));
    utter.lang = 'hu-HU';
    utter.rate = 1;
    utter.pitch = 1;
    try {
      var voices = window.speechSynthesis.getVoices() || [];
      for (var i = 0; i < voices.length; i++) {
        if (voices[i] && /^hu([-_]|$)/i.test(voices[i].lang || '')) { utter.voice = voices[i]; break; }
      }
    } catch (e) {}
    utter.onstart = function () { state.speakingId = id; refreshSpeakButtons(); };
    utter.onend = function () {
      if (state.speakingId === id) state.speakingId = null;
      refreshSpeakButtons();
    };
    utter.onerror = function (ev) {
      if (state.speakingId === id) state.speakingId = null;
      refreshSpeakButtons();
      var code = ev && ev.error;
      if (code && code !== 'interrupted' && code !== 'canceled') toast('A felolvasás hibával leállt: ' + code);
    };
    state.speakingId = id;
    refreshSpeakButtons();
    try {
      window.speechSynthesis.speak(utter);
    } catch (e) {
      state.speakingId = null;
      refreshSpeakButtons();
      toast('A felolvasás nem indítható el.');
    }
  }

  function speakLastAssistant() {
    if (!ttsSupported()) { toast('A böngésző nem támogatja a felolvasást.'); return; }
    for (var i = state.messages.length - 1; i >= 0; i--) {
      var m = state.messages[i];
      if (m.role === 'assistant' && m.content) { speakMessage(m); return; }
    }
    toast('Nincs felolvasható asszisztens válasz.');
  }

  /* ------------------------------------------------------------------------
   * ORACLE panel
   * ---------------------------------------------------------------------- */

  function hideOracleResult() {
    if (els.acOracleResult) {
      els.acOracleResult.classList.add('hidden');
      els.acOracleResult.innerHTML = '';
    }
    if (els.acOracleEmpty) els.acOracleEmpty.classList.remove('hidden');
  }

  function renderOracleResult(oracle) {
    if (!els.acOracleResult || !oracle) return;
    var meta = '';
    meta += oracle.local_synthesis ? '<span class="ac-badge info">lokális szintézis</span>' : '<span class="ac-badge ok">AI szintézis</span>';
    if (oracle.provider) meta += '<span class="ac-badge">' + esc(providerLabel(oracle.provider)) + ' / ' + esc(oracle.model || '—') + '</span>';
    if (oracle.latency_ms !== null && oracle.latency_ms !== undefined) meta += '<span class="ac-badge">' + esc(fmtMs(oracle.latency_ms)) + '</span>';
    meta += '<span class="ac-badge">Vault: ' + esc(oracle.vault_hits || 0) + '</span>';
    meta += '<span class="ac-badge">Memória: ' + esc(oracle.memory_hits || 0) + '</span>';

    var html = '<div class="ac-result-meta">' + meta + '</div>';
    if (oracle.fallback_reason) {
      html += '<div class="ac-pane-note"><strong>HELYI TARTALÉK</strong> — ' + esc(oracle.fallback_reason) + '</div>';
    }
    html += '<div class="ac-md">' + renderMarkdown(oracle.answer || '') + '</div>';
    var evidence = oracle.evidence || [];
    if (evidence.length) {
      html += '<div class="ac-field-label">Bizonyítékok (' + evidence.length + ')</div><div class="ac-evidence-list">';
      evidence.forEach(function (e) {
        var src = e.source === 'knowledge_vault' ? 'Knowledge Vault' : (e.source === 'shadow_memory' ? 'Shadow Memory' : (e.source || 'forrás'));
        html += '<div class="ac-evidence-item"><div class="ac-evidence-head">' + icon('oracle', 11) +
          '<span>[' + esc(e.ref || '?') + '] ' + esc(src) +
          (e.verification_status ? ' · ' + esc(String(e.verification_status).toUpperCase()) : '') + '</span></div>' +
          '<div style="color:var(--text-primary);font-weight:500;">' + esc(e.title || '') + '</div>' +
          '<p>' + esc(e.snippet || '') + '</p></div>';
      });
      html += '</div>';
    } else {
      html += '<div class="ac-pane-note">Nem találtam visszakereshető bizonyítékot a Knowledge Vaultban vagy a Shadow Memoryban. Az ORACLE ezt a bizonytalanságot jelzi a válaszban.</div>';
    }
    if (oracle.citations && oracle.citations.length) {
      html += '<div class="ac-result-meta"><span>Hivatkozások: ' + oracle.citations.map(function (c) { return esc(c); }).join(', ') + '</span></div>';
    }
    els.acOracleResult.innerHTML = html;
    els.acOracleResult.classList.remove('hidden');
    if (els.acOracleEmpty) els.acOracleEmpty.classList.add('hidden');
  }

  function runOracleFromPanel() {
    if (!state.operational) { toast('Az Ascension Chat modul nem aktív.'); return; }
    if (state.activeRun || state.sending) { toast('Előbb fejezd be a folyamatban lévő választ.'); return; }
    var query = els.acOracleInput ? els.acOracleInput.value.trim() : '';
    if (!query) { toast('Írd be a kérdést az ORACLE-hez.'); if (els.acOracleInput) els.acOracleInput.focus(); return; }
    var save = Boolean(els.acOracleSave && els.acOracleSave.checked);
    var sel = getSelection();
    var btn = els.acOracleAsk;
    if (btn) { btn.disabled = true; var sp = btn.querySelector('span'); if (sp) sp.textContent = 'Konzultálok…'; }

    var chain = save ? ensureConversation() : Promise.resolve(state.currentId);
    chain.then(function (cid) {
      return api('/api/chat/oracle', {
        method: 'POST',
        json: {
          query: query, conversation_id: cid || undefined, save_to_chat: save,
          provider: sel.provider || undefined, model: sel.model || undefined
        }
      });
    }).then(function (res) {
      var oracle = res.oracle || {};
      state.oracleLast = oracle;
      renderOracleResult(oracle);
      if (save && res.conversation) {
        applyConversationSummary(res.conversation);
        reloadCurrentConversation().then(function () { loadConversations(); });
        loadConversations();
      }
      toast(save ? 'ORACLE válasz elkészült, és bekerült a beszélgetésbe.' : 'ORACLE válasz elkészült.');
    }, function (err) {
      toast('ORACLE hiba: ' + errMsg(err));
    }).then(function () {
      if (btn) { btn.disabled = false; var sp = btn.querySelector('span'); if (sp) sp.textContent = 'Konzultáció'; }
    });
  }

  function clearOraclePanel() {
    if (els.acOracleInput) els.acOracleInput.value = '';
    state.oracleLast = null;
    hideOracleResult();
    if (els.acOracleInput) els.acOracleInput.focus();
  }

  /* ------------------------------------------------------------------------
   * GHOST AGENT panel + polling
   * ---------------------------------------------------------------------- */

  var GHOST_KIND_LABELS = {
    auto: 'Auto', oracle_research: 'ORACLE kutatás', vault_search: 'Vault keresés',
    memory_recall: 'Memória felidézés', project_scan: 'Projekt scan',
    simulation: 'Szimuláció', chat_summary: 'Beszélgetés összefoglaló'
  };

  function ghostStatusMeta(status) {
    if (status === 'queued') return { label: 'Sorban', badge: 'warn', cls: 'queued' };
    if (status === 'running') return { label: 'Fut', badge: 'cyan', cls: 'running' };
    if (status === 'completed') return { label: 'Kész', badge: 'ok', cls: 'completed' };
    if (status === 'failed') return { label: 'Hiba', badge: 'danger', cls: 'failed' };
    if (status === 'cancelled') return { label: 'Megszakítva', badge: 'danger', cls: 'cancelled' };
    return { label: status || '—', badge: '', cls: '' };
  }

  function renderGhostCard(t) {
    var meta = ghostStatusMeta(t.status);
    var active = t.status === 'queued' || t.status === 'running';
    var kindLabel = GHOST_KIND_LABELS[t.kind] || t.kind || 'Auto';
    var html = '<div class="ac-ghost-item ' + esc(meta.cls) + '" data-ghost-id="' + esc(t.task_id) + '">';
    html += '<div class="ac-ghost-head"><span class="ac-ghost-id">' + icon('ghost', 12) + ' #' + esc(t.task_id) + ' · ' + esc(kindLabel) + '</span>' +
      '<span class="ac-badge ' + meta.badge + '">' + esc(meta.label) + '</span></div>';
    html += '<div class="ac-ghost-goal">' + esc(t.goal || '') + '</div>';
    if (t.current_step) html += '<div class="ac-ghost-step">' + esc(t.current_step) + '</div>';
    var steps = t.steps || [];
    if (steps.length) {
      html += '<div class="ac-ghost-steps">' + steps.slice(-8).map(function (st) {
        var cls = st.status === 'completed' ? 'done' : (st.status === 'failed' || st.status === 'cancelled' ? 'cancel' : (st.status === 'running' || st.status === 'active' ? 'active' : ''));
        var detail = st.detail ? ' — ' + cleanText(st.detail, 220) : '';
        return '<span class="' + cls + '" title="' + esc(cleanText(st.detail || '', 480)) + '">' + esc(st.step || '') + esc(detail) + '</span>';
      }).join('') + '</div>';
    }
    if (t.status === 'error' || (t.status === 'failed' && t.error)) {
      html += '<div class="ac-msg-error">' + esc(t.error || 'A GHOST AGENT feladat nem sikerült.') + '</div>';
    } else if (t.status === 'cancelled' && t.error) {
      html += '<div class="ac-msg-note">' + esc(t.error) + '</div>';
    }
    if (t.result) {
      html += '<div class="ac-ghost-result"><div class="ac-md">' + renderMarkdown(t.result) + '</div></div>';
    }
    html += '<div class="ac-ghost-actions">';
    if (active) {
      html += '<button type="button" class="btn btn-ghost btn-sm" data-ac-ghost-action="cancel" data-task-id="' + esc(t.task_id) + '">' + icon('stop', 12) + '<span>Megszakítás</span></button>';
    }
    if (t.conversation_id !== null && t.conversation_id !== undefined) {
      html += '<button type="button" class="btn btn-ghost btn-sm" data-ac-ghost-action="open" data-conversation-id="' + esc(t.conversation_id) + '">' + icon('chat', 12) + '<span>Beszélgetés</span></button>';
    }
    html += '<span class="ac-ghost-step" style="margin-left:auto;">' + esc(t.completed_at ? ('kész ' + fmtClock(t.completed_at)) : fmtRel(t.created_at)) + '</span>';
    html += '</div></div>';
    return html;
  }

  function renderGhostTasks() {
    if (!els.acGhostList) return;
    var tasks = state.ghostTasks || [];
    if (els.acGhostEmpty) els.acGhostEmpty.classList.toggle('hidden', tasks.length > 0);
    els.acGhostList.innerHTML = tasks.map(renderGhostCard).join('');
  }

  function ghostTaskInCurrentConv(t) {
    if (!t) return false;
    if (!state.currentId) return false;
    if (t.conversation_id === null || t.conversation_id === undefined) return false;
    return Number(t.conversation_id) === Number(state.currentId);
  }

  function updateGhostPlaceholderNode(node, task) {
    if (!node || !task) return;
    var bubble = node.querySelector('.ac-msg-bubble');
    if (!bubble) return;
    if (task.status === 'queued' || task.status === 'running') {
      bubble.innerHTML = typingHTML('GHOST AGENT: ' + (task.current_step || (task.status === 'queued' ? 'Sorban áll…' : 'Dolgozik…')));
    } else if (task.status === 'failed' || task.status === 'cancelled') {
      bubble.innerHTML = '<div class="ac-md"><p>' + esc(task.status === 'cancelled' ? 'A GHOST AGENT feladat megszakítva.' : 'A GHOST AGENT feladat hibával leállt: ' + (task.error || 'ismeretlen hiba')) + '</p></div>';
    }
  }

  function addGhostPlaceholder(task, silent) {
    if (!els.acMessages || !ghostTaskInCurrentConv(task)) return null;
    var existing = els.acMessages.querySelector('.ac-msg[data-ac-ghost-task="' + String(task.task_id) + '"]');
    if (existing) { updateGhostPlaceholderNode(existing, task); return existing; }
    ensureMessagesArea();
    var node = document.createElement('div');
    node.className = 'ac-msg assistant ghost pending';
    node.setAttribute('data-ac-ghost-task', String(task.task_id));
    node.innerHTML = '<div class="ac-msg-avatar" aria-hidden="true">' + icon('ghost', 15) + '</div>' +
      '<div class="ac-msg-body"><div class="ac-msg-head"><span class="ac-msg-author">DARCK</span>' +
      '<span class="ac-msg-badge ghost">' + icon('ghost', 10) + ' GHOST AGENT</span>' +
      '<span class="ac-msg-badge cyan">háttérfeladat</span>' +
      '<span class="ac-msg-time">' + esc(fmtClock(task.created_at)) + '</span></div>' +
      '<div class="ac-msg-bubble"></div></div>';
    updateGhostPlaceholderNode(node, task);
    els.acMessages.appendChild(node);
    if (!silent) scrollToBottom(true);
    updateJumpButton();
    return node;
  }

  function syncGhostPlaceholders() {
    if (!els.acMessages) return;
    var activeMap = {};
    (state.ghostTasks || []).forEach(function (t) {
      if ((t.status === 'queued' || t.status === 'running') && ghostTaskInCurrentConv(t)) {
        activeMap[Number(t.task_id)] = t;
      }
    });
    $all('.ac-msg[data-ac-ghost-task]', els.acMessages).forEach(function (node) {
      var tid = Number(node.getAttribute('data-ac-ghost-task'));
      if (!activeMap[tid]) { node.remove(); return; }
      updateGhostPlaceholderNode(node, activeMap[tid]);
    });
    Object.keys(activeMap).forEach(function (key) {
      if (!els.acMessages.querySelector('.ac-msg[data-ac-ghost-task="' + key + '"]')) {
        addGhostPlaceholder(activeMap[key], true);
      }
    });
  }

  function stopGhostPolling() {
    if (state.ghostPollTimer) {
      window.clearInterval(state.ghostPollTimer);
      state.ghostPollTimer = null;
    }
  }

  function ensureGhostPolling() {
    if (state.ghostPollTimer) return;
    state.ghostPollTimer = window.setInterval(function () { refreshGhostTasks(); }, 700);
  }

  function maybeReloadAfterGhost(task) {
    if (!task || task.conversation_id === null || task.conversation_id === undefined) return;
    if (!state.currentId || Number(task.conversation_id) !== Number(state.currentId)) return;
    if (state.activeRun) { state.pendingGhostReload = true; return; }
    reloadCurrentConversation();
  }

  function refreshGhostTasks() {
    if (!state.operational || state.ghostFetching) return Promise.resolve(null);
    state.ghostFetching = true;
    return api('/api/chat/ghost/tasks?limit=40').then(function (res) {
      state.ghostFetching = false;
      var wasInit = state.ghostInit;
      var prev = {};
      (state.ghostTasks || []).forEach(function (t) { prev[Number(t.task_id)] = t.status; });
      var items = res.items || [];
      var justFinished = [];
      items.forEach(function (t) {
        var tid = Number(t.task_id);
        var terminal = t.status === 'completed' || t.status === 'failed' || t.status === 'cancelled';
        if (terminal && !state.finishedGhostNotified[tid]) {
          var prevStatus = prev[tid];
          if (wasInit && prevStatus && prevStatus !== 'completed' && prevStatus !== 'failed' && prevStatus !== 'cancelled') {
            justFinished.push(t);
          }
          state.finishedGhostNotified[tid] = true;
        }
      });
      state.ghostInit = true;
      state.ghostTasks = items;
      renderGhostTasks();
      syncGhostPlaceholders();
      if (Number(res.active) > 0) ensureGhostPolling(); else stopGhostPolling();
      justFinished.forEach(function (t) { maybeReloadAfterGhost(t); });
      return res;
    }, function () {
      state.ghostFetching = false;
      stopGhostPolling();
      return null;
    });
  }

  function launchGhostFromPanel() {
    if (!state.operational) { toast('Az Ascension Chat modul nem aktív.'); return; }
    if (state.activeRun || state.sending) { toast('Előbb fejezd be a folyamatban lévő választ.'); return; }
    var goal = els.acGhostGoal ? els.acGhostGoal.value.trim() : '';
    if (!goal) { toast('Írd le a GHOST AGENT feladatát.'); if (els.acGhostGoal) els.acGhostGoal.focus(); return; }
    var kind = els.acGhostKind ? els.acGhostKind.value : 'auto';
    var sel = getSelection();
    var btn = els.acGhostLaunch;
    if (btn) { btn.disabled = true; var sp = btn.querySelector('span'); if (sp) sp.textContent = 'Indítás…'; }
    api('/api/chat/ghost/tasks', {
      method: 'POST',
      json: {
        goal: goal, kind: kind, conversation_id: state.currentId || undefined,
        provider: sel.provider || undefined, model: sel.model || undefined
      }
    }).then(function (res) {
      var task = res.task;
      if (task) {
        state.ghostTasks = (state.ghostTasks || []).filter(function (t) { return Number(t.task_id) !== Number(task.task_id); });
        state.ghostTasks.unshift(task);
        renderGhostTasks();
        syncGhostPlaceholders();
        ensureGhostPolling();
      }
      if (els.acGhostGoal) els.acGhostGoal.value = '';
      toast('GHOST AGENT elindítva a háttérben.');
    }, function (err) {
      toast('A GHOST AGENT nem indult el: ' + errMsg(err));
    }).then(function () {
      if (btn) { btn.disabled = false; var sp = btn.querySelector('span'); if (sp) sp.textContent = 'Indítás'; }
    });
  }

  function cancelGhostTask(taskId) {
    if (!state.operational) return;
    api('/api/chat/ghost/tasks/' + Number(taskId) + '/cancel', { method: 'POST' }).then(function (res) {
      var updated = res.task || res;
      if (updated && updated.task_id) {
        for (var i = 0; i < state.ghostTasks.length; i++) {
          if (Number(state.ghostTasks[i].task_id) === Number(updated.task_id)) state.ghostTasks[i] = updated;
        }
      }
      renderGhostTasks();
      syncGhostPlaceholders();
      toast('GHOST AGENT megszakítás kérve.');
      refreshGhostTasks();
    }).catch(function (err) {
      toast('A GHOST AGENT megszakítása nem sikerült: ' + errMsg(err));
    });
  }

  function handleGhostListClick(ev) {
    var btn = ev.target.closest ? ev.target.closest('[data-ac-ghost-action]') : null;
    if (!btn) return;
    var action = btn.getAttribute('data-ac-ghost-action');
    if (action === 'cancel') {
      btn.disabled = true;
      cancelGhostTask(btn.getAttribute('data-task-id'));
    } else if (action === 'open') {
      loadConversation(btn.getAttribute('data-conversation-id'));
    }
  }

  /* ------------------------------------------------------------------------
   * SIMULATION ENGINE panel
   * ---------------------------------------------------------------------- */

  function initSimDefaults() {
    state.simVariables = [{ name: 'Becsült érték', min: 5, likely: 10, max: 20 }];
    renderSimVars();
  }

  function renderSimVars() {
    if (!els.acSimVars) return;
    var html = '<div class="ac-sim-var-row">' +
      '<span class="ac-sim-var-head">Név</span><span class="ac-sim-var-head">Min</span>' +
      '<span class="ac-sim-var-head">Valószínű</span><span class="ac-sim-var-head">Max</span><span></span></div>';
    state.simVariables.forEach(function (v, idx) {
      html += '<div class="ac-sim-var-row" data-sim-var="' + idx + '">' +
        '<input type="text" class="input" data-sim-field="name" value="' + esc(v.name === undefined || v.name === null ? '' : v.name) + '" maxlength="60" placeholder="Változó ' + (idx + 1) + '" aria-label="Változó neve">' +
        '<input type="number" class="input" data-sim-field="min" value="' + esc(v.min === undefined || v.min === null ? '' : v.min) + '" step="any" aria-label="Minimum">' +
        '<input type="number" class="input" data-sim-field="likely" value="' + esc(v.likely === undefined || v.likely === null ? '' : v.likely) + '" step="any" aria-label="Valószínű érték">' +
        '<input type="number" class="input" data-sim-field="max" value="' + esc(v.max === undefined || v.max === null ? '' : v.max) + '" step="any" aria-label="Maximum">' +
        '<button type="button" class="ac-sim-var-del" data-ac-sim-del="' + idx + '" title="Változó törlése" aria-label="Változó törlése"' + (state.simVariables.length <= 1 ? ' disabled' : '') + '>' + icon('close', 12) + '</button>' +
        '</div>';
    });
    els.acSimVars.innerHTML = html;
  }

  function syncSimVarsFromDom() {
    if (!els.acSimVars) return;
    var rows = $all('.ac-sim-var-row[data-sim-var]', els.acSimVars);
    if (!rows.length) return;
    state.simVariables = rows.map(function (row) {
      function val(field) {
        var input = row.querySelector('[data-sim-field="' + field + '"]');
        return input ? input.value : '';
      }
      return { name: val('name'), min: val('min'), likely: val('likely'), max: val('max') };
    });
  }

  function parseLocaleNumber(value) {
    var s = String(value === null || value === undefined ? '' : value).trim().replace(/\s+/g, '').replace(',', '.');
    if (!s) return null;
    var x = Number(s);
    return isFinite(x) ? x : null;
  }

  function collectSimVars() {
    syncSimVarsFromDom();
    var rows = els.acSimVars ? $all('.ac-sim-var-row[data-sim-var]', els.acSimVars) : [];
    if (!rows.length) throw new Error('Legalább egy szimulációs változó szükséges.');
    var out = [];
    rows.forEach(function (row, idx) {
      function val(field) {
        var input = row.querySelector('[data-sim-field="' + field + '"]');
        return input ? input.value : '';
      }
      var name = cleanText(val('name'), 60) || ('Változó ' + (idx + 1));
      var min = parseLocaleNumber(val('min'));
      var likely = parseLocaleNumber(val('likely'));
      var max = parseLocaleNumber(val('max'));
      if (min === null || likely === null || max === null) {
        throw new Error('A(z) ' + (idx + 1) + '. változó mindhárom értéke (min, valószínű, max) szám legyen.');
      }
      out.push({ name: name, min: min, likely: likely, max: max });
    });
    return out;
  }

  function hideSimResult() {
    if (!els.acSimResult) return;
    els.acSimResult.classList.add('hidden');
    els.acSimResult.innerHTML = '';
  }

  function renderSimResult(sim) {
    if (!els.acSimResult || !sim) return;
    var result = sim.result || {};
    var totals = result.totals || {};
    var iterations = sim.iterations !== undefined ? sim.iterations : (result.iterations || 0);
    var seed = result.seed !== undefined ? result.seed : (sim.input ? sim.input.seed : null);
    var target = result.target !== undefined ? result.target : (sim.input ? sim.input.target : null);

    var html = '<div class="ac-result-meta">' +
      '<span class="ac-badge sim">Monte Carlo</span>' +
      '<span class="ac-badge">' + esc(fmtNum(iterations, 0)) + ' iteráció</span>' +
      (seed !== null && seed !== undefined ? '<span class="ac-badge">seed: ' + esc(seed) + '</span>' : '') +
      (target !== null && target !== undefined ? '<span class="ac-badge info">cél: ' + esc(fmtNum(target)) + '</span>' : '') +
      '<span class="ac-badge">#' + esc(sim.simulation_id || '—') + '</span></div>';

    var cards = [
      ['Átlag', totals.mean], ['Medián', totals.median], ['Szórás', totals.stdev],
      ['P05', totals.p05], ['P95', totals.p95], ['Min', totals.min], ['Max', totals.max]
    ];
    var prob = null;
    if (totals.prob_above_target !== null && totals.prob_above_target !== undefined) {
      prob = (Number(totals.prob_above_target) * 100).toFixed(1) + '%';
      cards.push(['P(≥cél)', prob]);
    }
    html += '<div class="ac-sim-totals">' + cards.map(function (c) {
      var value = c[0] === 'P(≥cél)' ? c[1] : fmtNum(c[1]);
      return '<div class="ac-sim-total"><b>' + esc(value) + '</b><span>' + esc(c[0]) + '</span></div>';
    }).join('') + '</div>';

    var hist = result.histogram || [];
    if (hist.length) {
      var maxCount = 0;
      hist.forEach(function (h) { if ((Number(h.count) || 0) > maxCount) maxCount = Number(h.count) || 0; });
      if (maxCount <= 0) maxCount = 1;
      html += '<div class="ac-field-label">Eloszlás (hisztogram)</div><div class="ac-sim-hist">';
      hist.forEach(function (h) {
        var pct = Math.max(2, Math.round(((Number(h.count) || 0) / maxCount) * 100));
        html += '<div class="ac-sim-bar-row">' +
          '<span title="' + esc(fmtNum(h.from) + ' – ' + fmtNum(h.to)) + '">' + esc(fmtNum(h.from, 1)) + '–' + esc(fmtNum(h.to, 1)) + '</span>' +
          '<div class="ac-sim-bar-track" title="' + esc((h.count || 0) + ' találat · ' + fmtNum(h.pct, 1) + '%') + '"><div class="ac-sim-bar-fill" style="width:' + pct + '%"></div></div>' +
          '<span>' + esc(fmtNum(h.pct, 1)) + '%</span></div>';
      });
      html += '</div>';
    }

    var summary = sim.summary || result.summary || '';
    if (summary) {
      html += '<div class="ac-field-label">Összefoglaló</div><div class="ac-md">' + renderMarkdown(summary) + '</div>';
    }

    var others = (state.simulations || []).filter(function (s) { return Number(s.simulation_id) !== Number(sim.simulation_id); }).slice(0, 6);
    if (others.length) {
      html += '<div class="ac-field-label">Korábbi szimulációk ebben a beszélgetésben</div><div class="ac-ghost-actions">' +
        others.map(function (s) {
          return '<button type="button" class="ac-cmd-chip" data-ac-sim-show="' + esc(s.simulation_id) + '" title="' + esc(s.scenario || '') + '">#' + esc(s.simulation_id) + ' · ' + esc(cleanText(s.scenario || 'Szimuláció', 28)) + '</button>';
        }).join('') + '</div>';
    }

    els.acSimResult.innerHTML = html;
    els.acSimResult.classList.remove('hidden');
  }

  function loadSimulations() {
    if (!state.operational) return Promise.resolve(null);
    var cid = state.currentId;
    if (!cid) { state.simulations = []; hideSimResult(); return Promise.resolve(null); }
    return api('/api/chat/simulations?conversation_id=' + cid + '&limit=30').then(function (res) {
      if (state.currentId !== cid) return null;
      state.simulations = res.items || [];
      if (!state.simulations.length) hideSimResult();
      else if (els.acSimResult && els.acSimResult.classList.contains('hidden')) renderSimResult(state.simulations[0]);
      return res;
    }).catch(function () { return null; });
  }

  function runSimulationFromPanel() {
    if (!state.operational) { toast('Az Ascension Chat modul nem aktív.'); return; }
    if (state.activeRun || state.sending) { toast('Előbb fejezd be a folyamatban lévő választ.'); return; }
    var variables;
    try { variables = collectSimVars(); } catch (err) { toast(errMsg(err)); return; }
    var scenario = cleanText(els.acSimScenario ? els.acSimScenario.value : '', 160) || 'Névtelen forgatókönyv';
    var iterations = parseLocaleNumber(els.acSimIterations ? els.acSimIterations.value : '');
    if (iterations === null || Math.floor(iterations) !== iterations || iterations < 50 || iterations > 50000) {
      toast('Az iterációk száma egész szám legyen 50 és 50000 között.');
      return;
    }
    var target = null;
    var targetRaw = els.acSimTarget ? els.acSimTarget.value.trim() : '';
    if (targetRaw !== '') {
      target = parseLocaleNumber(targetRaw);
      if (target === null) { toast('A cél érték szám legyen.'); return; }
    }
    var seed = null;
    var seedRaw = els.acSimSeed ? els.acSimSeed.value.trim() : '';
    if (seedRaw !== '') {
      seed = parseLocaleNumber(seedRaw);
      if (seed === null || Math.floor(seed) !== seed) { toast('A seed egész szám legyen.'); return; }
    }
    var post = Boolean(els.acSimPost && els.acSimPost.checked);
    var sel = getSelection();
    var btn = els.acSimRun;
    if (btn) { btn.disabled = true; var sp = btn.querySelector('span'); if (sp) sp.textContent = 'Futtatás…'; }

    var chain = post ? ensureConversation() : Promise.resolve(state.currentId);
    chain.then(function (cid) {
      return api('/api/chat/simulations', {
        method: 'POST',
        json: {
          scenario: scenario, variables: variables, iterations: iterations, target: target, seed: seed,
          conversation_id: cid || undefined, post_to_chat: post
        }
      });
    }).then(function (res) {
      var sim = res.simulation;
      state.simulations = (state.simulations || []).filter(function (s) { return Number(s.simulation_id) !== Number(sim.simulation_id); });
      state.simulations.unshift(sim);
      renderSimResult(sim);
      if (post && res.conversation) {
        applyConversationSummary(res.conversation);
        reloadCurrentConversation().then(function () { loadConversations(); });
        loadConversations();
      }
      refreshStatus();
      toast(post ? 'Szimuláció elkészült, és bekerült a beszélgetésbe.' : 'Szimuláció elkészült.');
    }, function (err) {
      toast('Szimulációs hiba: ' + errMsg(err));
    }).then(function () {
      if (btn) { btn.disabled = false; var sp = btn.querySelector('span'); if (sp) sp.textContent = 'Simuláció futtatása'; }
    });
  }

  function handleSimResultClick(ev) {
    var btn = ev.target.closest ? ev.target.closest('[data-ac-sim-show]') : null;
    if (!btn) return;
    var id = Number(btn.getAttribute('data-ac-sim-show'));
    for (var i = 0; i < state.simulations.length; i++) {
      if (Number(state.simulations[i].simulation_id) === id) { renderSimResult(state.simulations[i]); return; }
    }
  }

  /* ------------------------------------------------------------------------
   * Overlays, tabs, modals
   * ---------------------------------------------------------------------- */

  function syncOverlayClass() {
    if (!els.acWorkspace) return;
    var open = els.acWorkspace.classList.contains('intel-open') || els.acWorkspace.classList.contains('history-open');
    els.acWorkspace.classList.toggle('overlay-open', open);
  }

  function setIntelOpen(open) {
    if (!els.acWorkspace) return;
    els.acWorkspace.classList.toggle('intel-open', Boolean(open));
    if (els.acIntelToggle) els.acIntelToggle.setAttribute('aria-expanded', open ? 'true' : 'false');
    syncOverlayClass();
    if (open) {
      if (state.activeTab === 'context') renderContext();
      else if (state.activeTab === 'ghost') { renderGhostTasks(); refreshGhostTasks(); }
      else if (state.activeTab === 'sim') loadSimulations();
    }
  }

  function setHistoryOpen(open) {
    if (!els.acWorkspace) return;
    els.acWorkspace.classList.toggle('history-open', Boolean(open));
    syncOverlayClass();
  }

  function activateTab(tab) {
    if (!tab) return;
    var panes = { oracle: 'acTabOracle', ghost: 'acTabGhost', sim: 'acTabSim', context: 'acTabContext' };
    if (!panes[tab]) return;
    state.activeTab = tab;
    $all('.ac-intel-tab[data-ac-tab]').forEach(function (btn) {
      var on = btn.getAttribute('data-ac-tab') === tab;
      btn.classList.toggle('active', on);
      btn.setAttribute('aria-selected', on ? 'true' : 'false');
    });
    Object.keys(panes).forEach(function (key) {
      var pane = byId(panes[key]);
      if (pane) pane.classList.toggle('active', key === tab);
    });
    if (tab === 'context') renderContext();
    else if (tab === 'ghost') { renderGhostTasks(); refreshGhostTasks(); }
    else if (tab === 'sim') loadSimulations();
  }

  function openRenameModal(conv) {
    if (!conv) return;
    state.renameTargetId = Number(conv.conversation_id);
    if (els.acRenameInput) els.acRenameInput.value = conv.title || '';
    if (els.acRenameModal) els.acRenameModal.classList.add('open');
    window.setTimeout(function () {
      if (els.acRenameInput) { els.acRenameInput.focus(); els.acRenameInput.select(); }
    }, 40);
  }

  function closeRenameModal() {
    if (els.acRenameModal) els.acRenameModal.classList.remove('open');
    state.renameTargetId = null;
  }

  function saveRename() {
    var id = state.renameTargetId;
    if (!id) { closeRenameModal(); return; }
    var title = els.acRenameInput ? els.acRenameInput.value.trim() : '';
    if (!title) {
      toast('A beszélgetés címe nem lehet üres.');
      if (els.acRenameInput) els.acRenameInput.focus();
      return;
    }
    var btn = els.acRenameSave;
    if (btn) btn.disabled = true;
    api('/api/chat/conversations/' + Number(id), { method: 'PATCH', json: { title: title } }).then(function (res) {
      var conv = res.conversation;
      if (conv) {
        if (state.currentId === Number(conv.conversation_id)) {
          state.currentConv = Object.assign({}, state.currentConv || {}, conv);
          renderHeader();
        }
        upsertConversationInList(conv);
      }
      closeRenameModal();
      toast('Beszélgetés átnevezve.');
      if (state.searchQuery) loadConversations();
    }, function (err) {
      toast('Az átnevezés nem sikerült: ' + errMsg(err));
    }).then(function () {
      if (btn) btn.disabled = false;
    });
  }

  function togglePin(convId) {
    var conv = conversationFromState(convId);
    if (!conv) return;
    var target = !conv.pinned;
    api('/api/chat/conversations/' + Number(convId), { method: 'PATCH', json: { pinned: target } }).then(function (res) {
      var updated = res.conversation;
      if (updated) {
        if (state.currentId === Number(updated.conversation_id) && state.currentConv) {
          state.currentConv.pinned = updated.pinned;
        }
        upsertConversationInList(updated);
      }
      toast(target ? 'Beszélgetés kitűzve.' : 'Kitűzés levéve.');
    }, function (err) {
      toast('A kitűzés módosítása nem sikerült: ' + errMsg(err));
    });
  }

  function deleteConversation(convId) {
    if (state.activeRun || state.sending) {
      toast('Előbb fejezd be a folyamatban lévő választ.');
      return;
    }
    var id = Number(convId);
    var conv = conversationFromState(id);
    if (!conv && state.currentConv && Number(state.currentConv.conversation_id) === id) conv = state.currentConv;
    var title = conv ? (conv.title || 'Új beszélgetés') : ('#' + id);
    if (!window.confirm('Biztosan törlöd a(z) „' + title + '” beszélgetést? Ez a művelet nem visszavonható.')) return;
    api('/api/chat/conversations/' + id, { method: 'DELETE' }).then(function () {
      state.conversations = state.conversations.filter(function (c) { return Number(c.conversation_id) !== id; });
      renderConversationList();
      if (state.currentId === id) resetCurrentChat({ silent: true });
      toast('Beszélgetés törölve.');
      loadConversations();
    }, function (err) {
      toast('A törlés nem sikerült: ' + errMsg(err));
    });
  }

  function handleHistoryClick(ev) {
    var act = ev.target.closest ? ev.target.closest('.ac-conv-act') : null;
    if (act) {
      ev.preventDefault();
      ev.stopPropagation();
      var row = act.closest('.ac-conv-item');
      if (!row) return;
      var id = Number(row.getAttribute('data-ac-conv-id'));
      var action = act.getAttribute('data-ac-action');
      if (action === 'pin') togglePin(id);
      else if (action === 'rename') {
        var conv = conversationFromState(id) || (state.currentConv && Number(state.currentConv.conversation_id) === id ? state.currentConv : { conversation_id: id, title: '' });
        openRenameModal(conv);
      } else if (action === 'delete') deleteConversation(id);
      return;
    }
    var item = ev.target.closest ? ev.target.closest('.ac-conv-item') : null;
    if (item) loadConversation(item.getAttribute('data-ac-conv-id'));
  }

  function handleHistoryKeydown(ev) {
    if (ev.key !== 'Enter' && ev.key !== ' ') return;
    var target = ev.target;
    if (target && target.classList && target.classList.contains('ac-conv-item')) {
      ev.preventDefault();
      loadConversation(target.getAttribute('data-ac-conv-id'));
    }
  }

  /* ------------------------------------------------------------------------
   * Event wiring
   * ---------------------------------------------------------------------- */

  function bindEvents() {
    if (els.acNewChatBtn) els.acNewChatBtn.addEventListener('click', function () { resetCurrentChat({}); });
    if (els.acHistoryToggle) els.acHistoryToggle.addEventListener('click', function () {
      setHistoryOpen(!els.acWorkspace.classList.contains('history-open'));
    });
    if (els.acIntelToggle) els.acIntelToggle.addEventListener('click', function () {
      setIntelOpen(!els.acWorkspace.classList.contains('intel-open'));
    });
    $all('[data-ac-close]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        if (btn.getAttribute('data-ac-close') === 'history') setHistoryOpen(false);
        else if (btn.getAttribute('data-ac-close') === 'intel') setIntelOpen(false);
      });
    });
    if (els.acPanelBackdrop) {
      els.acPanelBackdrop.addEventListener('click', function () {
        if (els.acWorkspace.classList.contains('history-open')) setHistoryOpen(false);
        else if (els.acWorkspace.classList.contains('intel-open')) setIntelOpen(false);
      });
    }
    $all('.ac-intel-tab[data-ac-tab]').forEach(function (btn) {
      btn.addEventListener('click', function () { activateTab(btn.getAttribute('data-ac-tab')); });
    });

    if (els.acHistoryList) {
      els.acHistoryList.addEventListener('click', handleHistoryClick);
      els.acHistoryList.addEventListener('keydown', handleHistoryKeydown);
    }
    if (els.acHistorySearch) {
      els.acHistorySearch.addEventListener('input', function () {
        state.searchQuery = els.acHistorySearch.value.trim();
        if (state.searchTimer) window.clearTimeout(state.searchTimer);
        state.searchTimer = window.setTimeout(function () { state.searchTimer = null; loadConversations(); }, 250);
      });
      els.acHistorySearch.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') {
          ev.preventDefault();
          if (state.searchTimer) { window.clearTimeout(state.searchTimer); state.searchTimer = null; }
          state.searchQuery = els.acHistorySearch.value.trim();
          loadConversations();
        } else if (ev.key === 'Escape') {
          els.acHistorySearch.value = '';
          state.searchQuery = '';
          loadConversations();
        }
      });
    }

    if (els.acRenameSave) els.acRenameSave.addEventListener('click', saveRename);
    if (els.acRenameCancel) els.acRenameCancel.addEventListener('click', closeRenameModal);
    if (els.acRenameCancelX) els.acRenameCancelX.addEventListener('click', closeRenameModal);
    if (els.acRenameModal) {
      els.acRenameModal.addEventListener('click', function (ev) {
        if (ev.target === els.acRenameModal) closeRenameModal();
      });
    }
    if (els.acRenameInput) {
      els.acRenameInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') { ev.preventDefault(); saveRename(); }
        else if (ev.key === 'Escape') { ev.preventDefault(); closeRenameModal(); }
      });
    }

    if (els.acModelSelect) els.acModelSelect.addEventListener('change', handleModelChange);
    if (els.acMessages) {
      els.acMessages.addEventListener('click', handleMessagesClick);
      els.acMessages.addEventListener('scroll', updateJumpButton, { passive: true });
    }
    if (els.acJumpBottom) els.acJumpBottom.addEventListener('click', function () { scrollToBottom(true); });

    if (els.acInput) {
      els.acInput.addEventListener('input', autoGrow);
      els.acInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' && !ev.shiftKey && !ev.isComposing && ev.keyCode !== 229) {
          ev.preventDefault();
          sendCurrentMessage();
        }
      });
    }
    if (els.acSendBtn) els.acSendBtn.addEventListener('click', function () { sendCurrentMessage(); });
    if (els.acStopBtn) els.acStopBtn.addEventListener('click', cancelActiveRun);
    if (els.acUploadBtn && els.acFileInput) {
      els.acUploadBtn.addEventListener('click', function () {
        if (!els.acUploadBtn.disabled) els.acFileInput.click();
      });
      els.acFileInput.addEventListener('change', function () {
        var files = els.acFileInput.files;
        if (files && files.length) handleFiles(files);
        els.acFileInput.value = '';
      });
    }
    if (els.acComposer) {
      els.acComposer.addEventListener('dragover', function (ev) { ev.preventDefault(); });
      els.acComposer.addEventListener('drop', function (ev) {
        if (ev.dataTransfer && ev.dataTransfer.files && ev.dataTransfer.files.length) {
          ev.preventDefault();
          handleFiles(ev.dataTransfer.files);
        }
      });
    }
    if (els.acAttachTray) els.acAttachTray.addEventListener('click', handleTrayClick);
    if (els.acMicBtn) els.acMicBtn.addEventListener('click', toggleVoice);

    if (els.acOracleAsk) els.acOracleAsk.addEventListener('click', runOracleFromPanel);
    if (els.acOracleClear) els.acOracleClear.addEventListener('click', clearOraclePanel);
    if (els.acOracleInput) {
      els.acOracleInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); runOracleFromPanel(); }
      });
    }

    if (els.acGhostLaunch) els.acGhostLaunch.addEventListener('click', launchGhostFromPanel);
    if (els.acGhostRefresh) els.acGhostRefresh.addEventListener('click', function () { refreshGhostTasks(); });
    if (els.acGhostList) els.acGhostList.addEventListener('click', handleGhostListClick);
    if (els.acGhostGoal) {
      els.acGhostGoal.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter' && (ev.ctrlKey || ev.metaKey)) { ev.preventDefault(); launchGhostFromPanel(); }
      });
    }

    if (els.acSimAddVar) {
      els.acSimAddVar.addEventListener('click', function () {
        syncSimVarsFromDom();
        if (state.simVariables.length >= 8) { toast('Legfeljebb 8 változó támogatott.'); return; }
        state.simVariables.push({ name: 'Becsült érték ' + (state.simVariables.length + 1), min: 5, likely: 10, max: 20 });
        renderSimVars();
      });
    }
    if (els.acSimVars) {
      els.acSimVars.addEventListener('click', function (ev) {
        var del = ev.target.closest ? ev.target.closest('[data-ac-sim-del]') : null;
        if (!del) return;
        syncSimVarsFromDom();
        if (state.simVariables.length <= 1) { toast('Legalább egy változó szükséges.'); return; }
        var idx = Number(del.getAttribute('data-ac-sim-del'));
        if (isFinite(idx) && idx >= 0 && idx < state.simVariables.length) {
          state.simVariables.splice(idx, 1);
          renderSimVars();
        }
      });
      els.acSimVars.addEventListener('input', syncSimVarsFromDom);
    }
    if (els.acSimRun) els.acSimRun.addEventListener('click', runSimulationFromPanel);
    if (els.acSimResult) els.acSimResult.addEventListener('click', handleSimResultClick);

    document.addEventListener('keydown', function (ev) {
      if (ev.key !== 'Escape') return;
      if (els.acRenameModal && els.acRenameModal.classList.contains('open')) { closeRenameModal(); return; }
      if (els.acWorkspace.classList.contains('history-open')) { setHistoryOpen(false); return; }
      if (els.acWorkspace.classList.contains('intel-open')) { setIntelOpen(false); }
    });
    window.addEventListener('resize', function () {
      if (window.innerWidth > 980 && els.acWorkspace.classList.contains('history-open')) setHistoryOpen(false);
    });
  }

  /* ------------------------------------------------------------------------
   * Boot
   * ---------------------------------------------------------------------- */

  function configureOffline() {
    if (els.acModelSelect) {
      els.acModelSelect.innerHTML = '<option value="">Modul offline</option>';
      els.acModelSelect.disabled = true;
    }
    ['acNewChatBtn', 'acInput', 'acUploadBtn', 'acMicBtn', 'acSendBtn', 'acIntelToggle', 'acHistoryToggle'].forEach(function (id) {
      if (els[id]) els[id].disabled = true;
    });
    if (els.acConvMetaText) els.acConvMetaText.textContent = 'A modul nem aktív';
    if (els.acConvTitle) els.acConvTitle.textContent = 'ASCENSION CHAT OFFLINE';
    updateHeaderMeta();
  }

  function boot() {
    cacheEls();
    var initial = readInitialData();
    state.status = initial.status || null;
    var emptyEl = byId('acEmptyState');
    if (emptyEl) state.emptyHTML = emptyEl.outerHTML;

    bindEvents();
    initSimDefaults();

    if (!state.operational) {
      configureOffline();
      return;
    }

    if (state.status) {
      state.config = state.status.config || {};
      state.voiceInfo = state.status.voice || null;
      if (state.status.providers && state.status.providers.length) state.providers = state.status.providers;
      state.defaultKey = selectionKey(state.status.default_provider, state.status.default_model);
      renderContext();
    }
    updateVoiceUi();
    updateComposerState();
    autoGrow();

    // Parallel, non-blocking refreshes: live status + GHOST task polling + model list.
    refreshStatus();
    refreshGhostTasks();
    refreshModels().then(function () {
      return loadConversations();
    }).then(function () {
      var last = '';
      try { last = localStorage.getItem('dnc_ac_last_conv') || ''; } catch (e) {}
      if (last && Number(last)) {
        loadConversation(Number(last)).then(function () {
          if (!state.currentId && els.acInput) {
            window.setTimeout(function () { try { els.acInput.focus(); } catch (e) {} }, 40);
          }
        });
      } else if (els.acInput) {
        window.setTimeout(function () { try { els.acInput.focus(); } catch (e) {} }, 60);
      }
    });
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', boot);
  else boot();
})();
