/* ==========================================================================
   DARCK NEURAL CORE — Live Engine Telemetry & Controls (Phase 02)
   Connects real Flask /api/engine/* endpoints to the existing dashboard UI.
   Gentle 5s polling that pauses automatically when tab is hidden (4 GB RAM safe).
   ========================================================================== */

(function () {
  'use strict';

  var POLL_INTERVAL_MS = 5000;
  var pollTimer = null;

  function stateTagClass(state) {
    if (state === 'operational') return 'tag-ok';
    if (state === 'degraded' || state === 'starting' || state === 'stopping') return 'tag-warn';
    if (state === 'failed') return 'tag-danger';
    if (state === 'unavailable') return 'tag-demo';
    return 'tag-info';
  }

  function formatUptime(sec) {
    var s = Math.max(0, Math.floor(sec || 0));
    var h = Math.floor(s / 3600);
    var m = Math.floor((s % 3600) / 60);
    var r = s % 60;
    if (h > 0) return h + 'h ' + m + 'm';
    if (m > 0) return m + 'm ' + r + 's';
    return r + 's';
  }

  function updateTopbar(status) {
    var chip = document.getElementById('liveEngineChip');
    var label = document.getElementById('liveEngineChipText');
    var dot = document.getElementById('liveEngineDot');
    if (!chip || !label || !status || !status.engine) return;

    var st = status.engine.state;
    label.textContent = 'ENGINE: ' + st.toUpperCase();
    chip.title = 'Live Phase 02 engine status · Uptime ' + formatUptime(status.health && status.health.uptime_s);
    if (dot) {
      dot.className = 'status-dot pulse ' + (st === 'operational' ? 'ok' : (st === 'degraded' || st === 'failed' ? 'warn' : ''));
    }
  }

  function updateOverviewCards(status) {
    var elState = document.getElementById('liveEngineState');
    var elUptime = document.getElementById('liveEngineUptime');
    var elRam = document.getElementById('liveRamValue');
    var elRamUnit = document.getElementById('liveRamUnit');
    var elRamFoot = document.getElementById('liveRamFoot');
    var elRamBar = document.getElementById('liveRamBar');
    var elModOp = document.getElementById('liveModOperational');
    var elModFoot = document.getElementById('liveModFoot');
    var elTasks = document.getElementById('liveTaskCount');
    var elTasksFoot = document.getElementById('liveTaskFoot');

    if (elState && status.engine) {
      elState.textContent = status.engine.state.toUpperCase();
    }
    if (elUptime && status.health) {
      elUptime.textContent = 'Uptime ' + formatUptime(status.health.uptime_s) + ' · ' + status.health.thread_count + ' threads';
    }
    if (elRam && status.health) {
      if (status.health.memory_used_percent !== null && status.health.memory_used_percent !== undefined) {
        elRam.textContent = status.health.memory_used_percent.toFixed(1);
        if (elRamUnit) elRamUnit.textContent = '%';
        if (elRamBar) elRamBar.style.width = Math.min(100, Math.round(status.health.memory_used_percent)) + '%';
        var avail = status.health.memory_available_mb !== null ? Math.round(status.health.memory_available_mb) + ' MB free' : '';
        var rss = status.health.process_rss_mb !== null ? ' · App ' + status.health.process_rss_mb.toFixed(1) + ' MB' : '';
        if (elRamFoot) elRamFoot.textContent = avail + rss;
      } else {
        elRam.textContent = 'N/A';
        if (elRamFoot) elRamFoot.textContent = 'OS RAM metric unavailable';
      }
    }
    if (elModOp && status.modules && status.modules.summary) {
      var mc = status.modules.summary;
      elModOp.textContent = String(mc.operational);
      if (elModFoot) {
        elModFoot.textContent = mc.inactive + ' inactive · ' + mc.unavailable + ' unavailable';
      }
    }
    if (elTasks && status.scheduler) {
      elTasks.textContent = String(status.scheduler.active_count);
      if (elTasksFoot) {
        elTasksFoot.textContent = status.scheduler.total_executed + ' runs · ' + status.scheduler.total_failed + ' errors';
      }
    }

    // Overview module status table
    var overviewTable = document.getElementById('liveModuleSummaryBody');
    if (overviewTable && status.modules && Array.isArray(status.modules.items)) {
      overviewTable.innerHTML = '';
      status.modules.items.forEach(function (mod) {
        var tr = document.createElement('tr');
        var msg = mod.last_error || mod.disabled_reason || (mod.health && mod.health.message) || '—';
        tr.innerHTML =
          '<td class="cell-primary">' + escapeHtml(mod.display_name) + '</td>' +
          '<td class="mono">' + escapeHtml(mod.category) + '</td>' +
          '<td class="mono">Phase ' + escapeHtml(mod.phase) + '</td>' +
          '<td><span class="tag ' + stateTagClass(mod.state) + '">' + escapeHtml(mod.state.toUpperCase()) + '</span></td>' +
          '<td style="font-size:0.75rem; color:var(--text-muted);">' + escapeHtml(msg) + '</td>';
        overviewTable.appendChild(tr);
      });
    }
  }

  function updateMccReadouts(readouts) {
    var ramTotal = document.getElementById('mccRamTotal');
    var ramUsed = document.getElementById('mccRamUsed');
    var ramAvail = document.getElementById('mccRamAvail');
    var ramWarn = document.getElementById('mccRamWarning');
    var modelText = document.getElementById('mccModelText');
    var modelVision = document.getElementById('mccModelVision');
    var modelPolicy = document.getElementById('mccModelPolicy');

    if (!readouts) return;

    var ram = readouts.ram || {};
    var models = readouts.models || {};

    if (ramTotal) {
      ramTotal.textContent = ram.total_mb !== null && ram.total_mb !== undefined
        ? Math.round(ram.total_mb).toLocaleString()
        : 'N/A';
    }
    if (ramUsed) {
      ramUsed.textContent = ram.used_percent !== null && ram.used_percent !== undefined
        ? ram.used_percent.toFixed(1) + '% used · '
        : '— used · ';
    }
    if (ramAvail) {
      ramAvail.textContent = ram.available_mb !== null && ram.available_mb !== undefined
        ? Math.round(ram.available_mb).toLocaleString() + ' MB available'
        : '— available';
    }
    if (ramWarn) {
      ramWarn.style.display = ram.low_memory_warning === true ? 'inline' : 'none';
    }

    if (modelText) {
      modelText.textContent = models.default_text_model || '—';
    }
    if (modelVision) {
      modelVision.textContent = 'Vision: ' + (models.default_vision_model || '—');
    }
    if (modelPolicy) {
      modelPolicy.textContent = models.free_only_default ? 'Free-only policy' : 'Paid models allowed';
    }
  }

  function updateNeuralCorePage(status) {
    var modBody = document.getElementById('ncModulesBody');
    if (modBody && status.modules && Array.isArray(status.modules.items)) {
      modBody.innerHTML = '';
      status.modules.items.forEach(function (mod) {
        var tr = document.createElement('tr');
        var actionsHtml = '';
        if (!mod.implemented) {
          actionsHtml = '<span class="panel-meta">Not Implemented</span>';
        } else {
          if (mod.state === 'operational') {
            actionsHtml =
              '<button type="button" class="btn btn-sm btn-ghost js-mod-action" data-action="restart" data-module="' + escapeHtml(mod.name) + '">Restart</button> ' +
              '<button type="button" class="btn btn-sm btn-ghost js-mod-action" data-action="stop" data-module="' + escapeHtml(mod.name) + '">Stop</button>';
          } else {
            actionsHtml =
              '<button type="button" class="btn btn-sm js-mod-action" data-action="start" data-module="' + escapeHtml(mod.name) + '">Start</button>';
          }
        }
        var note = mod.last_error || mod.disabled_reason || (mod.health && mod.health.message) || mod.description;
        tr.innerHTML =
          '<td class="cell-primary">' + escapeHtml(mod.display_name) + '<div class="panel-meta">' + escapeHtml(mod.name) + '</div></td>' +
          '<td><span class="tag ' + stateTagClass(mod.state) + '">' + escapeHtml(mod.state.toUpperCase()) + '</span></td>' +
          '<td class="mono">' + (mod.implemented ? 'REAL' : 'PLANNED') + ' · P' + escapeHtml(mod.phase) + '</td>' +
          '<td class="mono">' + mod.error_count + ' / rec ' + mod.recovery_attempts + '</td>' +
          '<td style="font-size:0.75rem; color:var(--text-secondary);">' + escapeHtml(note) + '</td>' +
          '<td style="white-space:nowrap;">' + actionsHtml + '</td>';
        modBody.appendChild(tr);
      });
    }

    var ncEngineBinding = document.getElementById('ncEngineBindingVal');
    var ncEngineBindingFoot = document.getElementById('ncEngineBindingFoot');
    var ncEngineBindingTag = document.getElementById('ncEngineBindingTag');
    if (ncEngineBinding && status.engine) {
      ncEngineBinding.textContent = status.engine.state.toUpperCase();
      if (ncEngineBindingFoot && status.health) {
        ncEngineBindingFoot.textContent = 'PID ' + status.health.process_id + ' · Up ' + formatUptime(status.health.uptime_s);
      }
      if (ncEngineBindingTag) {
        ncEngineBindingTag.className = 'tag ' + stateTagClass(status.engine.state);
        ncEngineBindingTag.textContent = 'LIVE';
      }
    }
  }

  function fetchTasksAndEvents() {
    var tasksEl = document.getElementById('ncTasksBody');
    if (tasksEl) {
      fetch('/api/engine/tasks')
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var rows = (data.active_tasks || []).concat(data.recent_history || []).slice(0, 10);
          tasksEl.innerHTML = '';
          if (!rows.length) {
            tasksEl.innerHTML = '<tr><td colspan="5" class="empty-state">No tasks recorded yet.</td></tr>';
            return;
          }
          rows.forEach(function (t) {
            var tr = document.createElement('tr');
            tr.innerHTML =
              '<td class="cell-primary mono">' + escapeHtml(t.name) + '</td>' +
              '<td class="mono">' + escapeHtml(t.kind) + '</td>' +
              '<td><span class="tag ' + (t.state === 'failed' ? 'tag-danger' : (t.state === 'completed' || t.state === 'pending' ? 'tag-ok' : 'tag-info')) + '">' + escapeHtml(t.state.toUpperCase()) + '</span></td>' +
              '<td class="mono">' + t.run_count + '</td>' +
              '<td class="mono">' + (t.last_duration_ms !== null ? t.last_duration_ms + ' ms' : '—') + '</td>';
            tasksEl.appendChild(tr);
          });
        })
        .catch(function () {});
    }

    var eventsEl = document.getElementById('ncEventsBody');
    if (eventsEl) {
      fetch('/api/engine/events?limit=15')
        .then(function (r) { return r.json(); })
        .then(function (data) {
          var items = data.items || [];
          eventsEl.innerHTML = '';
          if (!items.length) {
            eventsEl.innerHTML = '<div class="empty-state">No internal events published yet.</div>';
            return;
          }
          items.forEach(function (ev) {
            var row = document.createElement('div');
            row.className = 'timeline-item';
            var timeStr = (ev.timestamp || '').slice(11, 19) || '';
            row.innerHTML =
              '<span class="timeline-dot info"></span>' +
              '<div><div class="timeline-title mono">' + escapeHtml(ev.topic) + '</div>' +
              '<div class="timeline-sub">source: ' + escapeHtml(ev.source) + ' · ' + escapeHtml(JSON.stringify(ev.payload)) + '</div></div>' +
              '<span class="timeline-time">' + escapeHtml(timeStr) + '</span>';
            eventsEl.appendChild(row);
          });
        })
        .catch(function () {});
    }
  }

  function fetchLiveLogs() {
    var listEl = document.getElementById('liveLogList');
    if (!listEl) return;
    var levelChip = document.querySelector('#liveLogLevelFilter .chip.active');
    var level = levelChip ? levelChip.getAttribute('data-level') : 'all';
    var qInput = document.getElementById('liveLogSearch');
    var q = qInput ? qInput.value.trim() : '';

    var params = new URLSearchParams();
    params.set('limit', '80');
    if (level && level !== 'all') params.set('level', level);
    if (q) params.set('q', q);

    fetch('/api/engine/logs?' + params.toString())
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var items = data.items || [];
        var emptyEl = document.getElementById('liveLogEmptyState');
        listEl.innerHTML = '';
        if (!items.length) {
          if (emptyEl) emptyEl.classList.remove('hidden');
          return;
        }
        if (emptyEl) emptyEl.classList.add('hidden');
        items.forEach(function (entry) {
          var row = document.createElement('div');
          row.className = 'log-row';
          var lvl = entry.level || 'INFO';
          var tagCls = lvl === 'ERROR' || lvl === 'CRITICAL' ? 'tag-danger' : (lvl === 'WARNING' ? 'tag-warn' : (lvl === 'DEBUG' ? 'tag-info' : 'tag-ok'));
          var timeStr = (entry.timestamp || '').slice(11, 19) || '';
          var extra = entry.error_message ? ' [' + entry.error_message + ']' : '';
          row.innerHTML =
            '<span class="log-time">' + escapeHtml(timeStr) + '</span>' +
            '<span><span class="tag ' + tagCls + '">' + escapeHtml(lvl) + '</span></span>' +
            '<span class="log-src">' + escapeHtml(entry.source || '') + '</span>' +
            '<span class="log-msg">' + escapeHtml((entry.message || '') + extra) + '</span>';
          listEl.appendChild(row);
        });
      })
      .catch(function () {});
  }

  function escapeHtml(str) {
    return String(str === null || str === undefined ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function pollOnce() {
    if (document.hidden) return;
    fetch('/api/engine/status')
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (status) {
        updateTopbar(status);
        updateOverviewCards(status);
        updateNeuralCorePage(status);
      })
      .catch(function () {
        var label = document.getElementById('liveEngineChipText');
        if (label) label.textContent = 'ENGINE: UNREACHABLE';
      });
    fetch('/api/engine/mcc-readouts')
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (readouts) {
        updateMccReadouts(readouts);
      })
      .catch(function () {});
    fetchTasksAndEvents();
    if (document.getElementById('liveLogList')) fetchLiveLogs();
  }

  document.addEventListener('DOMContentLoaded', function () {
    // Module lifecycle action buttons (Neural Core page)
    document.addEventListener('click', function (ev) {
      var btn = ev.target.closest('.js-mod-action');
      if (!btn) return;
      var mod = btn.getAttribute('data-module');
      var action = btn.getAttribute('data-action');
      btn.disabled = true;
      fetch('/api/engine/modules/' + encodeURIComponent(mod) + '/' + encodeURIComponent(action), {
        method: 'POST'
      })
        .then(function (r) { return r.json().then(function (body) { return { ok: r.ok, body: body }; }); })
        .then(function (res) {
          if (window.DNC) {
            window.DNC.toast(res.ok
              ? (mod + ' → ' + action + ' (' + (res.body.state || 'ok') + ')')
              : (mod + ' error: ' + (res.body.error || 'failed')));
          }
          pollOnce();
        })
        .catch(function () {
          if (window.DNC) window.DNC.toast('Failed to reach engine API.');
        })
        .finally(function () {
          btn.disabled = false;
        });
    });

    // Module enable/disable toggle buttons (Phase 12)
    document.addEventListener('click', function (ev) {
      var btn = ev.target.closest('.js-mod-toggle');
      if (!btn) return;
      var mod = btn.getAttribute('data-module');
      var action = btn.getAttribute('data-action');
      btn.disabled = true;
      fetch('/api/engine/modules/' + encodeURIComponent(mod) + '/' + encodeURIComponent(action), {
        method: 'POST'
      })
        .then(function (r) { return r.json().then(function (body) { return { ok: r.ok, body: body }; }); })
        .then(function (res) {
          if (window.DNC) {
            window.DNC.toast(res.ok
              ? (mod + ' ' + (res.body.enabled ? 'enabled' : 'disabled') + ' (' + (res.body.state || 'ok') + ')')
              : (mod + ' toggle error: ' + (res.body.error || 'failed')));
          }
          pollOnce();
        })
        .catch(function () {
          if (window.DNC) window.DNC.toast('Failed to reach engine API.');
        })
        .finally(function () {
          btn.disabled = false;
        });
    });

    // Manual health check trigger button
    var hcBtn = document.getElementById('runHealthCheckBtn');
    if (hcBtn) {
      hcBtn.addEventListener('click', function () {
        hcBtn.disabled = true;
        fetch('/api/engine/health-check', { method: 'POST' })
          .then(function (r) { return r.json(); })
          .then(function (status) {
            updateTopbar(status);
            updateOverviewCards(status);
            updateNeuralCorePage(status);
            if (window.DNC) window.DNC.toast('Live health check complete (' + status.engine.state + ').');
          })
          .finally(function () { hcBtn.disabled = false; });
      });
    }

    // System Logs source tabs (Live Engine vs Phase 01 Sample)
    var liveTab = document.getElementById('logsLivePanel');
    var demoTab = document.getElementById('logsSamplePanel');
    document.querySelectorAll('[data-log-source]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        document.querySelectorAll('[data-log-source]').forEach(function (b) { b.classList.remove('active'); });
        btn.classList.add('active');
        var isLive = btn.getAttribute('data-log-source') === 'live';
        if (liveTab) liveTab.classList.toggle('hidden', !isLive);
        if (demoTab) demoTab.classList.toggle('hidden', isLive);
        if (isLive) fetchLiveLogs();
      });
    });

    var liveLevelFilter = document.getElementById('liveLogLevelFilter');
    if (liveLevelFilter) {
      liveLevelFilter.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          liveLevelFilter.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
          chip.classList.add('active');
          fetchLiveLogs();
        });
      });
    }
    var liveLogSearch = document.getElementById('liveLogSearch');
    if (liveLogSearch) liveLogSearch.addEventListener('input', fetchLiveLogs);

    var refreshLogsBtn = document.getElementById('refreshLiveLogsBtn');
    if (refreshLogsBtn) refreshLogsBtn.addEventListener('click', fetchLiveLogs);

    pollOnce();
    pollTimer = window.setInterval(pollOnce, POLL_INTERVAL_MS);
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) pollOnce();
    });
    window.addEventListener('beforeunload', function () {
      if (pollTimer) window.clearInterval(pollTimer);
    });
  });
})();
