/* ==========================================================================
   DARK CODEX: BLACK GENESIS — compact AI chat panel (overview)
   - Uses the real Ascension Chat backend APIs (/api/chat/*).
   - No mock replies. Errors are shown as real error bubbles.
   - Text is always inserted with textContent (no raw HTML).
   ========================================================================== */

(function () {
  'use strict';

  var panel = document.getElementById('bgChatPanel');
  if (!panel) return;

  var els = {
    log: document.getElementById('bgChatLog'),
    empty: document.getElementById('bgChatEmpty'),
    form: document.getElementById('bgChatForm'),
    input: document.getElementById('bgChatInput'),
    send: document.getElementById('bgChatSend'),
    model: document.getElementById('bgChatModel'),
    state: document.getElementById('bgChatState')
  };
  if (!els.log || !els.form || !els.input) return;

  var cfg = {
    provider: null,
    model: null,
    conversationId: null,
    sending: false,
    started: false
  };

  /* ---------------------------------------------------------------------
   * Helpers
   * ------------------------------------------------------------------- */

  function api(path, options) {
    var opts = options || {};
    var init = { method: opts.method || 'GET', cache: 'no-store', headers: {} };
    if (opts.json !== undefined) {
      init.headers['Content-Type'] = 'application/json';
      init.body = JSON.stringify(opts.json);
    }
    return fetch(path, init).then(function (res) {
      return res.text().then(function (text) {
        var data = null;
        try { data = text ? JSON.parse(text) : null; } catch (e) { data = null; }
        if (!res.ok) {
          var msg = (data && (data.error || data.message)) || ('HTTP ' + res.status);
          throw new Error(msg);
        }
        return data;
      });
    });
  }

  function setChatState(kind, text) {
    if (!els.state) return;
    els.state.setAttribute('data-state', kind);
    els.state.textContent = text;
  }

  function notifyEye(phase) {
    document.dispatchEvent(new CustomEvent('dnc:ai-activity', { detail: { phase: phase } }));
    if (window.DNCState && typeof window.DNCState.setChatProcessing === 'function') {
      window.DNCState.setChatProcessing(phase === 'processing');
    }
  }

  function toast(message) {
    if (window.DNC && typeof window.DNC.toast === 'function') window.DNC.toast(message);
  }

  function scrollBottom() {
    els.log.scrollTop = els.log.scrollHeight;
  }

  function removeEmpty() {
    if (els.empty && els.empty.parentNode) els.empty.parentNode.removeChild(els.empty);
    els.empty = null;
  }

  function appendMsg(role, text) {
    removeEmpty();
    var wrap = document.createElement('div');
    wrap.className = 'bg-chat-msg ' + role;
    var bubble = document.createElement('div');
    bubble.className = 'bg-chat-bubble';
    bubble.textContent = text || '';
    wrap.appendChild(bubble);
    var acts = document.createElement('div');
    acts.className = 'bg-chat-acts';
    wrap.appendChild(acts);
    els.log.appendChild(wrap);
    scrollBottom();
    return { wrap: wrap, bubble: bubble, acts: acts };
  }

  function addAction(msg, label, title, handler) {
    var btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'bg-chat-act';
    btn.textContent = label;
    btn.title = title;
    btn.addEventListener('click', handler);
    msg.acts.appendChild(btn);
    return btn;
  }

  function attachCommonActions(msg) {
    addAction(msg, '⧉', 'Válasz másolása', function () {
      var text = msg.bubble.textContent || '';
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(text).then(function () { toast('Válasz a vágólapra másolva.'); },
          function () { toast('A másolás nem sikerült.'); });
      } else {
        toast('A böngésző nem támogatja a vágólapot.');
      }
    });
  }

  function attachSaveAction(msg, messageId) {
    if (!messageId) return;
    addAction(msg, '♥', 'Mentés az Árnyékmemóriába', function (ev) {
      var btn = ev.currentTarget;
      btn.disabled = true;
      api('/api/chat/messages/' + encodeURIComponent(messageId) + '/save', {
        method: 'POST', json: { target: 'memory' }
      }).then(function (res) {
        var saved = (res && res.saved) || {};
        toast(saved.duplicate
          ? 'Ez a válasz már szerepelt az Árnyékmemóriában (ID: ' + saved.memory_id + ').'
          : 'Válasz mentve az Árnyékmemóriába (ID: ' + saved.memory_id + ').');
      }).catch(function (err) {
        btn.disabled = false;
        toast('Mentési hiba: ' + err.message);
      });
    });
  }

  function markError(msg, text) {
    msg.wrap.classList.add('error');
    msg.bubble.textContent = text;
    scrollBottom();
  }

  /* ---------------------------------------------------------------------
   * Model + provider setup
   * ------------------------------------------------------------------- */

  function loadModelInfo() {
    return api('/api/chat/status').then(function (status) {
      var operational = Boolean(status && (status.operational || status.ok));
      if (status && status.state) operational = String(status.state).toLowerCase() !== 'inactive';
      return api('/api/chat/model-availability').then(function (avail) {
        cfg.provider = (avail && avail.default_provider) || null;
        cfg.model = (avail && avail.default_model) || null;
        var providers = (avail && avail.providers) || [];
        var usable = providers.filter(function (p) { return p && p.available; });
        if (!cfg.provider || !cfg.model) {
          if (usable.length && usable[0].models && usable[0].models.length) {
            cfg.provider = usable[0].id;
            cfg.model = usable[0].default_model || usable[0].models[0];
          }
        }
        if (els.model) {
          els.model.textContent = cfg.provider && cfg.model
            ? 'Modell: ' + cfg.provider + ' · ' + cfg.model
            : 'Modell: N/A';
        }
        if (!cfg.provider || !cfg.model) {
          setChatState('offline', 'NINCS MODELL');
        } else if (!operational) {
          setChatState('degraded', 'NEM AKTÍV');
        } else {
          setChatState('online', 'ONLINE');
        }
      });
    }).catch(function () {
      if (els.model) els.model.textContent = 'Modell: N/A';
      setChatState('offline', 'OFFLINE');
    });
  }

  /* ---------------------------------------------------------------------
   * Send + stream
   * ------------------------------------------------------------------- */

  function ensureConversation() {
    if (cfg.conversationId) return Promise.resolve(cfg.conversationId);
    return api('/api/chat/conversations', {
      method: 'POST',
      json: { provider: cfg.provider, model: cfg.model }
    }).then(function (res) {
      var conv = (res && res.conversation) || {};
      cfg.conversationId = Number(conv.conversation_id) || null;
      if (!cfg.conversationId) throw new Error('A beszélgetés létrehozása nem sikerült.');
      return cfg.conversationId;
    });
  }

  function updateComposer() {
    if (els.send) els.send.disabled = cfg.sending;
    if (els.input) els.input.disabled = cfg.sending;
  }

  function streamRun(streamUrl, msg) {
    var controller = (typeof AbortController !== 'undefined') ? new AbortController() : null;
    var buffer = '';
    var finished = false;
    var renderQueued = false;

    function render() {
      renderQueued = false;
      msg.bubble.textContent = buffer;
      scrollBottom();
    }

    function scheduleRender() {
      if (renderQueued) return;
      renderQueued = true;
      window.requestAnimationFrame(render);
    }

    return fetch(streamUrl, {
      cache: 'no-store',
      signal: controller ? controller.signal : undefined
    }).then(function (res) {
      if (!res.ok || !res.body) throw new Error('HTTP ' + res.status);
      var reader = res.body.getReader();
      var decoder = new TextDecoder('utf-8');
      var sseBuf = '';

      function handleEvent(name, data) {
        if (finished) return;
        if (name === 'delta') {
          var text = typeof data.text === 'string' ? data.text
            : (typeof data.delta === 'string' ? data.delta : '');
          if (text) {
            buffer += text;
            scheduleRender();
          }
          return;
        }
        if (name === 'done' || name === 'aborted' || name === 'error') {
          finished = true;
          if (name === 'error') {
            markError(msg, data.message || buffer || 'A válaszfutam hibával zárult.');
          } else if (!buffer.trim()) {
            msg.bubble.textContent = data.message || '(üres válasz)';
          }
          try { reader.cancel(); } catch (e) {}
        }
      }

      function parseBlock(block) {
        if (!block || !block.trim()) return;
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
        handleEvent(eventName, data || {});
      }

      function pump() {
        return reader.read().then(function (chunk) {
          if (finished) {
            try { reader.cancel(); } catch (e) {}
            return null;
          }
          if (chunk.done) {
            try { sseBuf += decoder.decode(); } catch (e) {}
            if (sseBuf.trim()) sseBuf.split(/\r?\n\r?\n/).forEach(parseBlock);
            finished = true;
            return null;
          }
          sseBuf += decoder.decode(chunk.value, { stream: true });
          var parts = sseBuf.split(/\r?\n\r?\n/);
          sseBuf = parts.pop();
          parts.forEach(parseBlock);
          if (finished) return null;
          return pump();
        });
      }

      return pump();
    }).then(function () {
      if (!msg.bubble.textContent) msg.bubble.textContent = '(üres válasz)';
    });
  }

  function refreshMessageId(msg) {
    if (!cfg.conversationId) return Promise.resolve(null);
    return api('/api/chat/conversations/' + cfg.conversationId).then(function (res) {
      var conv = (res && res.conversation) || {};
      var messages = conv.messages || [];
      for (var i = messages.length - 1; i >= 0; i--) {
        if (messages[i] && messages[i].role === 'assistant') {
          if (messages[i].content) msg.bubble.textContent = messages[i].content;
          return messages[i].message_id || null;
        }
      }
      return null;
    }).catch(function () { return null; });
  }

  function send() {
    var text = String(els.input.value || '').trim();
    if (!text || cfg.sending) return;
    if (!cfg.provider || !cfg.model) {
      toast('Nincs elérhető AI modell. Ellenőrizd a chat beállításokat.');
      return;
    }
    if (text.length > 4000) text = text.slice(0, 4000);

    cfg.sending = true;
    updateComposer();
    setChatState('busy', 'FELDOLGOZÁS');
    notifyEye('processing');

    appendMsg('user', text);
    els.input.value = '';
    var reply = appendMsg('assistant', '');
    reply.wrap.classList.add('is-streaming');

    ensureConversation().then(function (cid) {
      return api('/api/chat/conversations/' + cid + '/messages', {
        method: 'POST',
        json: { content: text, provider: cfg.provider, model: cfg.model }
      });
    }).then(function (res) {
      if (res && res.kind === 'run' && res.stream_url) {
        return streamRun(res.stream_url, reply).then(function () {
          return refreshMessageId(reply);
        });
      }
      var assistant = (res && res.assistant_message) || null;
      reply.bubble.textContent = (assistant && assistant.content) ? assistant.content : '(üres válasz)';
      return (assistant && assistant.message_id) || null;
    }).then(function (messageId) {
      reply.wrap.classList.remove('is-streaming');
      attachCommonActions(reply);
      attachSaveAction(reply, messageId);
      cfg.sending = false;
      updateComposer();
      setChatState('online', 'ONLINE');
      notifyEye('success');
    }).catch(function (err) {
      reply.wrap.classList.remove('is-streaming');
      markError(reply, 'Hiba: ' + (err && err.message ? err.message : 'ismeretlen hiba'));
      attachCommonActions(reply);
      cfg.sending = false;
      updateComposer();
      setChatState('degraded', 'HIBA');
      notifyEye('error');
    });
  }

  /* ---------------------------------------------------------------------
   * Init
   * ------------------------------------------------------------------- */

  function init() {
    if (cfg.started) return;
    cfg.started = true;

    els.form.addEventListener('submit', function (ev) {
      ev.preventDefault();
      send();
    });
    els.input.addEventListener('keydown', function (ev) {
      if (ev.key === 'Enter' && !ev.shiftKey) {
        ev.preventDefault();
        send();
      }
    });
    loadModelInfo();
  }

  init();
})();
