/* ==========================================================================
   DARCK NEURAL CORE — Auto Learn Live Dashboard (Phase 07)
   Real public-source learning activity, approval gating, pause/resume & limits.
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', function () {
    if (!document.getElementById('alTopicsBody')) return;

    var initialEl = document.getElementById('alInitialData');
    var initial = {};
    try { initial = JSON.parse(initialEl ? initialEl.textContent : '{}'); } catch (e) { initial = {}; }

    var state = {
      status: initial.status || {},
      topics: initial.topics || [],
      history: initial.history || { runs: [], items: [], daily_usage: [] }
    };

    function esc(v) {
      return String(v == null ? '' : v)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function toast(msg) {
      if (window.DNC && window.DNC.toast) window.DNC.toast(msg);
    }

    async function api(url, opts) {
      var resp = await fetch(url, Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {}));
      var data = await resp.json().catch(function () { return { ok: false, error: 'Invalid JSON response' }; });
      if (!resp.ok && data.ok === undefined) data.ok = false;
      return data;
    }

    function openDrawerHtml(eyebrow, title, html) {
      var drawer = document.getElementById('detailDrawer');
      if (!drawer) return;
      document.getElementById('drawerEyebrow').textContent = eyebrow;
      document.getElementById('drawerTitle').textContent = title;
      document.getElementById('drawerBody').innerHTML = html;
      drawer.classList.add('open');
    }

    function renderTopics() {
      var body = document.getElementById('alTopicsBody');
      if (!body) return;
      body.innerHTML = state.topics.map(function (t) {
        var approved = t.approved && t.enabled;
        return '<tr data-al-topic="' + esc(t.topic_id) + '">' +
          '<td class="mono" style="color:var(--accent-300);">T-' + esc(t.topic_id) + '</td>' +
          '<td class="cell-primary">' + esc(t.query) + '</td>' +
          '<td><span class="tag ' + (approved ? 'tag-ok' : 'tag-warn') + '">' + (t.approved ? 'APPROVED' : 'UNAPPROVED') + (t.enabled ? '' : ' · OFF') + '</span>' +
          (t.approved_by ? '<div class="panel-meta">by ' + esc(t.approved_by) + '</div>' : '') + '</td>' +
          '<td class="mono">' + esc(t.interval_minutes) + ' min</td>' +
          '<td class="mono">' + esc(t.max_results) + '</td>' +
          '<td class="mono">' + esc(t.run_count) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + esc(String(t.last_run_at || 'never').slice(0, 19)) + '</td>' +
          '<td><div style="display:flex;gap:0.25rem;flex-wrap:wrap;">' +
          (t.approved ? '' : '<button type="button" class="btn btn-sm al-approve" data-id="' + esc(t.topic_id) + '">Approve</button>') +
          '<button type="button" class="btn btn-sm btn-ghost al-run-topic" data-id="' + esc(t.topic_id) + '">Run</button>' +
          '<button type="button" class="btn btn-sm btn-ghost al-delete-topic" data-id="' + esc(t.topic_id) + '">Delete</button>' +
          '</div></td></tr>';
      }).join('');
      var empty = document.getElementById('alTopicsEmpty');
      if (empty) empty.classList.toggle('hidden', state.topics.length > 0);
    }

    function renderRuns() {
      var body = document.getElementById('alRunsBody');
      if (!body) return;
      var runs = state.history.runs || [];
      body.innerHTML = runs.map(function (r) {
        var cls = r.status === 'completed' ? 'tag-ok' : (['interrupted', 'limited', 'blocked', 'skipped'].indexOf(r.status) >= 0 ? 'tag-warn' : 'tag-demo');
        return '<tr data-al-run="' + esc(r.run_id) + '">' +
          '<td class="mono" style="color:var(--accent-300);">#' + esc(r.run_id) + '</td>' +
          '<td><span class="tag ' + cls + '">' + esc(String(r.status || '').toUpperCase()) + '</span></td>' +
          '<td class="cell-primary">' + esc(r.query) + '</td>' +
          '<td class="mono">' + esc(r.discovered) + '</td>' +
          '<td class="mono">' + esc(r.processed) + '</td>' +
          '<td class="mono">' + esc(r.duplicates) + '</td>' +
          '<td class="mono">' + esc((r.blocked || 0) + (r.quality_rejected || 0)) + '</td>' +
          '<td class="mono">' + esc(r.vault_items) + '</td>' +
          '<td class="mono" style="font-size:0.66rem;">' + esc(r.requests_made) + ' req · ' + Math.round((r.bytes_downloaded || 0) / 1024) + ' KB</td>' +
          '<td style="font-size:0.72rem;color:var(--text-secondary);">' + esc(r.message || r.error || '—') + '</td></tr>';
      }).join('');
      var empty = document.getElementById('alRunsEmpty');
      if (empty) empty.classList.toggle('hidden', runs.length > 0);
    }

    function renderItems() {
      var body = document.getElementById('alItemsBody');
      if (!body) return;
      var items = state.history.items || [];
      body.innerHTML = items.map(function (i) {
        return '<tr data-al-item="' + esc(i.item_id) + '">' +
          '<td class="mono" style="color:var(--accent-300);">L-' + esc(i.item_id) + '</td>' +
          '<td class="cell-primary">' + esc(i.title || i.canonical_url) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + esc(i.domain) + '</td>' +
          '<td><span class="tag ' + (i.quality_grade === 'high' ? 'tag-ok' : 'tag-info') + '">' + esc(String(i.quality_grade || '').toUpperCase()) + ' ' + Number(i.quality_score || 0).toFixed(2) + '</span></td>' +
          '<td class="mono">#' + esc(i.doc_id || '—') + '</td>' +
          '<td class="mono">' + esc(i.vault_items_created) + '</td>' +
          '<td><button type="button" class="btn btn-sm btn-ghost al-inspect" data-id="' + esc(i.item_id) + '">Inspect</button></td></tr>';
      }).join('');
      var empty = document.getElementById('alItemsEmpty');
      if (empty) empty.classList.toggle('hidden', items.length > 0);
    }

    function renderStatus() {
      var st = state.status || {};
      var pauseBtn = document.getElementById('alPauseBtn');
      if (pauseBtn) pauseBtn.textContent = st.paused ? 'Resume' : 'Pause';
      var hoursChip = document.getElementById('alHoursChip');
      if (hoursChip) {
        hoursChip.textContent = st.in_operating_hours ? 'IN OPERATING HOURS' : 'OUTSIDE HOURS';
        hoursChip.className = 'tag ' + (st.in_operating_hours ? 'tag-ok' : 'tag-warn');
      }
      var admissionChip = document.getElementById('alAdmissionChip');
      if (admissionChip) admissionChip.textContent = st.admission_reason || 'READY';
    }

    async function refresh() {
      var st = await api('/api/auto-learn/status');
      if (st.ok !== false && st.stats) {
        state.status = st;
        renderStatus();
      }
      var topics = await api('/api/auto-learn/topics');
      if (Array.isArray(topics.items)) {
        state.topics = topics.items;
        renderTopics();
      }
      var hist = await api('/api/auto-learn/history?limit=50');
      if (hist.runs) {
        state.history = hist;
        renderRuns();
        renderItems();
      }
    }

    function runAction(btn, fn) {
      if (!btn) return;
      btn.addEventListener('click', async function () {
        var original = btn.disabled;
        btn.disabled = true;
        try { await fn(btn); } finally { btn.disabled = original; }
      });
    }

    runAction(document.getElementById('alRunBtn'), async function () {
      var res = await api('/api/auto-learn/run', { method: 'POST', body: '{}' });
      toast(res.run ? 'Cycle #' + res.run.run_id + ': ' + res.status + ' · ' + res.run.processed + ' processed' : (res.error || res.message || 'Cycle finished'));
      await refresh();
    });

    runAction(document.getElementById('alRefreshBtn'), async function () {
      await refresh();
      toast('Auto Learn state refreshed');
    });

    runAction(document.getElementById('alPauseBtn'), async function () {
      var paused = state.status && state.status.paused;
      var res = await api(paused ? '/api/auto-learn/resume' : '/api/auto-learn/pause', {
        method: 'POST', body: JSON.stringify(paused ? {} : { reason: 'Paused from dashboard' })
      });
      toast(res.ok ? (paused ? 'Auto Learn resumed' : 'Auto Learn paused') : (res.error || 'Control failed'));
      await refresh();
    });

    var topicModal = document.getElementById('alTopicModal');
    function closeTopicModal() { if (topicModal) topicModal.classList.remove('open'); }
    runAction(document.getElementById('alNewTopicBtn'), function () { if (topicModal) topicModal.classList.add('open'); });
    runAction(document.getElementById('alTopicCloseBtn'), closeTopicModal);
    runAction(document.getElementById('alTopicCancelBtn'), closeTopicModal);

    var topicForm = document.getElementById('alTopicForm');
    if (topicForm) {
      topicForm.addEventListener('submit', async function (e) {
        e.preventDefault();
        var fd = new FormData(topicForm);
        var payload = {
          query: String(fd.get('query') || '').trim(),
          category: String(fd.get('category') || 'research').trim(),
          interval_minutes: Number(fd.get('interval_minutes') || 120),
          max_results: Number(fd.get('max_results') || 5),
          approved_by: String(fd.get('approved_by') || '').trim()
        };
        if (payload.approved_by) payload.approved = true;
        var res = await api('/api/auto-learn/topics', { method: 'POST', body: JSON.stringify(payload) });
        if (res.ok) {
          toast('Research topic added' + (res.topic.approved ? ' (approved)' : ' (awaiting approval)'));
          topicForm.reset();
          closeTopicModal();
          await refresh();
        } else {
          toast(res.error || 'Could not add topic');
        }
      });
    }

    var configForm = document.getElementById('alConfigForm');
    if (configForm) {
      configForm.addEventListener('submit', async function (e) {
        e.preventDefault();
        var fd = new FormData(configForm);
        var payload = {
          scheduling_enabled: configForm.querySelector('[name="scheduling_enabled"]').checked,
          operating_hours_enabled: configForm.querySelector('[name="operating_hours_enabled"]').checked,
          require_topic_approval: configForm.querySelector('[name="require_topic_approval"]').checked,
          interval_minutes: Number(fd.get('interval_minutes')),
          max_topics_per_cycle: Number(fd.get('max_topics_per_cycle')),
          start_hour: Number(fd.get('start_hour')),
          end_hour: Number(fd.get('end_hour')),
          max_runs_per_day: Number(fd.get('max_runs_per_day')),
          max_docs_per_day: Number(fd.get('max_docs_per_day')),
          max_requests_per_day: Number(fd.get('max_requests_per_day')),
          max_bytes_per_day: Number(fd.get('max_bytes_per_day')),
          max_vault_items_per_day: Number(fd.get('max_vault_items_per_day')),
          max_requests_per_run: Number(fd.get('max_requests_per_run')),
          min_quality_score: Number(fd.get('min_quality_score'))
        };
        var res = await api('/api/auto-learn/config', { method: 'POST', body: JSON.stringify(payload) });
        toast(res.ok ? 'Operating policy saved' : (res.error || 'Could not save policy'));
        await refresh();
      });
    }

    document.addEventListener('click', async function (e) {
      var btn = e.target.closest('button');
      if (!btn) return;
      if (btn.classList.contains('al-approve')) {
        var id = btn.getAttribute('data-id');
        var who = window.prompt('Approve this research topic — enter your user identity:', 'operator');
        if (!who) return;
        var appr = await api('/api/auto-learn/topics/' + encodeURIComponent(id) + '/approve', {
          method: 'POST', body: JSON.stringify({ approved_by: who.trim() })
        });
        toast(appr.ok ? 'Topic approved' : (appr.error || 'Approval failed'));
        await refresh();
      } else if (btn.classList.contains('al-run-topic')) {
        var tid = Number(btn.getAttribute('data-id'));
        var res = await api('/api/auto-learn/run', { method: 'POST', body: JSON.stringify({ topic_id: tid }) });
        toast(res.run ? 'Topic run ' + res.status + ' · ' + res.run.processed + ' processed' : (res.error || res.message || 'Run finished'));
        await refresh();
      } else if (btn.classList.contains('al-delete-topic')) {
        if (!window.confirm('Delete this research topic? Learning history is preserved.')) return;
        var did = btn.getAttribute('data-id');
        var del = await api('/api/auto-learn/topics/' + encodeURIComponent(did), { method: 'DELETE' });
        toast(del.ok ? 'Topic deleted' : 'Could not delete topic');
        await refresh();
      } else if (btn.classList.contains('al-inspect')) {
        var iid = Number(btn.getAttribute('data-id'));
        var item = null;
        for (var k = 0; k < (state.history.items || []).length; k++) {
          if (state.history.items[k].item_id === iid) { item = state.history.items[k]; break; }
        }
        if (!item) return;
        openDrawerHtml(
          'Auto Learn · Learned Document L-' + item.item_id,
          item.title || item.canonical_url,
          '<div class="kv-warning" style="margin-bottom:0.9rem;">UNVERIFIED public information · review or confirm it in Knowledge Vault before treating it as fact. No downloaded code is executed.</div>' +
          '<div class="kv-detail-meta">' +
          '<div><span class="mono">DOMAIN</span> ' + esc(item.domain) + '</div>' +
          '<div><span class="mono">QUALITY</span> ' + esc(item.quality_grade) + ' (' + Number(item.quality_score || 0).toFixed(2) + ')</div>' +
          '<div><span class="mono">READER DOC</span> #' + esc(item.doc_id || '—') + '</div>' +
          '<div><span class="mono">VAULT ITEMS</span> ' + esc(item.vault_items_created) + '</div>' +
          '<div><span class="mono">SHA-256</span> <span style="font-size:0.62rem;">' + esc(String(item.content_hash || '').slice(0, 24)) + '…</span></div>' +
          '<div><span class="mono">COLLECTED</span> ' + esc(String(item.created_at || '').slice(0, 19)) + '</div>' +
          '</div>' +
          '<p class="kv-hint" style="margin-top:0.9rem;word-break:break-all;"><strong>Source URL:</strong> ' + esc(item.canonical_url) + '</p>' +
          (item.summary ? '<p style="white-space:pre-wrap;">' + esc(item.summary) + '</p>' : '')
        );
      }
    });

    var closeDrawerBtn = document.getElementById('closeDrawerBtn');
    if (closeDrawerBtn && window.DNC && window.DNC.closeDrawer) {
      closeDrawerBtn.addEventListener('click', function () { window.DNC.closeDrawer(); });
    }

    renderStatus();
    renderTopics();
    renderRuns();
    renderItems();
    setInterval(function () {
      if (document.hidden) return;
      refresh();
    }, 8000);
  });
})();
