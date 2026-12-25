/* ==========================================================================
   DARCK NEURAL CORE — Shadow Memory Live Dashboard (Phase 06)
   User-approved memories, privacy screening, expiration & DARCKCHAT GPT recall.
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', function () {
    var root = document.getElementById('smCards');
    if (!root) return;

    var initialEl = document.getElementById('smInitialData');
    var initial = {};
    try { initial = JSON.parse(initialEl ? initialEl.textContent : '{}'); } catch (e) { initial = {}; }

    var state = {
      items: initial.items || [],
      scope: 'all',
      category: 'all',
      project: 'all',
      onlyRetrievable: false,
      minImportance: 0,
      query: '',
      editingId: null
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
      if (!resp.ok && data.ok !== false) data.ok = false;
      return data;
    }

    function approved(m) { return m.approved && !m.quarantined; }

    function flagText(m) {
      var flags = [];
      if (!approved(m)) flags.push('NOT APPROVED · excluded from retrieval');
      if (m.is_expired) flags.push('EXPIRED');
      if (m.privacy && m.privacy.sensitive_pii_detected) {
        flags.push('SENSITIVE PII (' + (m.privacy.pii_explicitly_allowed ? 'explicitly acknowledged' : 'NOT ALLOWED') + ')');
      }
      if (m.privacy && m.privacy.secrets_detected) flags.push('SECRET FLAGGED · blocked');
      return flags.join(' · ');
    }

    function tagChips(tags) {
      return (tags || []).slice(0, 4).map(function (t) {
        return '<span class="tag tag-demo">#' + esc(t) + '</span>';
      }).join('');
    }

    function cardHtml(m) {
      var pct = Math.round((m.effective_importance || 0) * 100);
      var flags = flagText(m);
      return '<div class="memory-slot sm-card' + (m.pinned ? ' pinned' : '') + '" data-sm-id="' + esc(m.id) + '" data-score="' + pct + '">' +
        '<div class="stat-head"><span class="mono" style="font-size:0.68rem;color:var(--accent-300);">SM-' + esc(m.id) + ' · r' + esc(m.revision) + '</span>' +
        '<span class="tag ' + (approved(m) ? 'tag-ok' : 'tag-warn') + '">' + (approved(m) ? 'APPROVED' : 'QUARANTINED') + '</span></div>' +
        '<div class="cell-primary" style="font-size:0.83rem;">' + esc(m.title) + '</div>' +
        '<p style="margin:0;font-size:0.76rem;color:var(--text-secondary);flex:1;">' + esc(String(m.content || '').slice(0, 170) + (String(m.content || '').length > 170 ? '…' : '')) + '</p>' +
        '<div style="display:flex;flex-wrap:wrap;gap:0.25rem;"><span class="tag tag-info">' + esc(m.scope) + '</span><span class="tag tag-demo">' + esc(m.category) + '</span>' +
        (m.project ? '<span class="tag tag-demo">@' + esc(m.project) + '</span>' : '') + tagChips(m.tags) + '</div>' +
        (flags ? '<div class="kv-warning">' + esc(flags) + '</div>' : '') +
        '<div class="panel-meta">Importance ' + Number(m.effective_importance || 0).toFixed(2) + ' · ' + esc(m.importance_label) + ' · ' + (m.pinned ? 'Pinned' : 'Normal') + '</div>' +
        '<div class="progress-track"><div class="progress-fill' + ((m.effective_importance || 0) < 0.45 ? ' warn' : '') + '" style="width:' + pct + '%"></div></div>' +
        '<div style="display:flex;justify-content:space-between;font-family:var(--font-mono);font-size:0.62rem;color:var(--text-muted);">' +
        '<span>' + (m.expires_at ? 'Expires ' + esc(String(m.expires_at).slice(0, 10)) : 'No expiry') + '</span>' +
        '<span style="color:var(--accent-200);">Inspect →</span></div></div>';
    }

    function rowHtml(m) {
      return '<tr data-sm-id="' + esc(m.id) + '">' +
        '<td class="mono" style="color:var(--accent-300);">SM-' + esc(m.id) + '</td>' +
        '<td class="cell-primary">' + esc(m.title) + '</td>' +
        '<td>' + esc(m.scope) + '</td>' +
        '<td><span class="tag tag-info">' + esc(m.category) + '</span></td>' +
        '<td class="mono">' + Number(m.effective_importance || 0).toFixed(2) + ' <span style="color:var(--text-muted);">' + esc(m.importance_label) + '</span></td>' +
        '<td><span class="tag ' + (approved(m) ? 'tag-ok' : 'tag-warn') + '">' + (approved(m) ? 'APPROVED' : 'QUARANTINED') + '</span></td>' +
        '<td class="mono" style="font-size:0.68rem;">' + (m.expires_at ? esc(String(m.expires_at).slice(0, 10)) : 'never') + '</td>' +
        '<td><button type="button" class="btn btn-sm btn-ghost sm-inspect" data-sm-id="' + esc(m.id) + '">Inspect</button></td></tr>';
    }

    function render(items) {
      state.items = items || [];
      root.innerHTML = state.items.map(cardHtml).join('');
      var tbody = document.getElementById('smTableBody');
      if (tbody) tbody.innerHTML = state.items.map(rowHtml).join('');
      var empty = document.getElementById('smEmptyState');
      if (empty) empty.classList.toggle('hidden', state.items.length > 0);
    }

    function updateStats(stats) {
      if (!stats) return;
      var values = document.querySelectorAll('#mainContent .stat-value');
      if (values.length >= 4) {
        values[0].textContent = String(stats.total_items || 0);
        values[1].textContent = String(stats.retrievable_items || 0);
        values[2].textContent = String(stats.quarantined_items || 0);
        values[3].textContent = (stats.by_scope && stats.by_scope.project || 0) + ' / ' + (stats.relationships_count || 0);
      }
      var policy = document.querySelector('.kv-policy-note .tag');
      if (policy) {
        policy.textContent = (stats.fts_enabled ? 'FTS5 INDEX ON' : 'LIKE FALLBACK') + ' · SCHEMA v' + (stats.schema_version || 0);
      }
    }

    var timer = null;
    function scheduleRefresh() {
      if (timer) window.clearTimeout(timer);
      timer = window.setTimeout(refresh, 220);
    }

    async function refresh() {
      var params = new URLSearchParams({ limit: '120', include_expired: '1' });
      if (state.scope !== 'all') params.set('scope', state.scope);
      if (state.category !== 'all') params.set('category', state.category);
      if (state.project !== 'all') params.set('project', state.project);
      if (state.onlyRetrievable) params.set('only_retrievable', '1');
      if (state.minImportance > 0) params.set('min_importance', (state.minImportance / 100).toFixed(2));
      if (state.query) params.set('q', state.query);
      try {
        var data = await api('/api/memory?' + params.toString());
        if (data.ok) {
          render(data.items);
          updateStats(data.stats);
        } else {
          toast(data.error || 'Failed to load memories.');
        }
      } catch (err) {
        toast('Shadow Memory API unavailable.');
      }
    }

    /* ---------- Filters & layout ---------- */
    var scopeBar = document.getElementById('smScopeFilter');
    if (scopeBar) scopeBar.addEventListener('click', function (ev) {
      var chip = ev.target.closest('[data-scope]');
      if (!chip) return;
      scopeBar.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
      chip.classList.add('active');
      state.scope = chip.getAttribute('data-scope');
      refresh();
    });
    var catFilter = document.getElementById('smCategoryFilter');
    if (catFilter) catFilter.addEventListener('change', function () { state.category = catFilter.value; refresh(); });
    var projFilter = document.getElementById('smProjectFilter');
    if (projFilter) projFilter.addEventListener('change', function () { state.project = projFilter.value; refresh(); });
    var onlyRet = document.getElementById('smOnlyRetrievable');
    if (onlyRet) onlyRet.addEventListener('change', function () { state.onlyRetrievable = onlyRet.checked; refresh(); });
    var minImp = document.getElementById('smMinImportance');
    var minImpVal = document.getElementById('smMinImportanceVal');
    if (minImp) minImp.addEventListener('input', function () {
      state.minImportance = parseInt(minImp.value, 10);
      if (minImpVal) minImpVal.textContent = (state.minImportance / 100).toFixed(2);
      scheduleRefresh();
    });
    var search = document.getElementById('smSearch');
    if (search) search.addEventListener('input', function () { state.query = search.value.trim(); scheduleRefresh(); });
    document.querySelectorAll('[data-sm-view]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        document.querySelectorAll('[data-sm-view]').forEach(function (b) { b.classList.remove('active'); });
        btn.classList.add('active');
        var isGrid = btn.getAttribute('data-sm-view') === 'grid';
        document.getElementById('smGridView').classList.toggle('hidden', !isGrid);
        document.getElementById('smTableView').classList.toggle('hidden', isGrid);
      });
    });

    /* ---------- Detail drawer ---------- */
    function openDrawerHtml(eyebrow, title, html) {
      var drawer = document.getElementById('detailDrawer');
      if (!drawer) return;
      document.getElementById('drawerEyebrow').textContent = eyebrow;
      document.getElementById('drawerTitle').textContent = title;
      document.getElementById('drawerBody').innerHTML = html;
      drawer.classList.add('open');
    }

    function detailHtml(m) {
      var a = m.approval || {};
      var p = m.privacy || {};
      var flags = flagText(m);
      var rels = (m.relationships || []).map(function (r) {
        return '<li><span class="tag tag-info">' + esc(r.direction) + '</span> <strong>' + esc(r.relation_type) + '</strong> → #' +
          esc(r.source_id === m.id ? r.target_id : r.source_id) + ' ' + esc(r.related_title || '') +
          ' <button type="button" class="btn btn-sm btn-ghost" data-sm-action="del-rel" data-rel-id="' + esc(r.relationship_id) + '">✕</button></li>';
      }).join('');
      var hist = (m.history || []).slice(0, 12).map(function (h) {
        return '<li><span class="mono">' + esc(h.changed_at) + '</span> · <strong>' + esc(h.action) + '</strong> r' +
          esc(h.revision) + ' · ' + esc(h.actor) + (h.message ? ' — ' + esc(h.message) : '') + '</li>';
      }).join('');

      return (flags ? '<div class="kv-warning" style="margin-bottom:0.9rem;">' + esc(flags) + '</div>'
                    : '<div class="kv-confirmed" style="margin-bottom:0.9rem;">APPROVED BY ' + esc(a.approved_by || 'user') + ' · EXCLUDED ITEMS: NONE</div>') +
        '<div class="kv-detail-meta">' +
        '<div><span class="mono">ID</span> SM-' + esc(m.id) + '</div>' +
        '<div><span class="mono">SCOPE</span> ' + esc(m.scope) + (m.project ? ' / ' + esc(m.project) : '') + '</div>' +
        '<div><span class="mono">CATEGORY</span> ' + esc(m.category) + '</div>' +
        '<div><span class="mono">IMPORTANCE</span> ' + Number(m.importance).toFixed(2) + ' → ' + Number(m.effective_importance).toFixed(2) + ' (' + esc(m.importance_label) + ')</div>' +
        '<div><span class="mono">RETENTION</span> ' + esc(m.retention_policy) + (m.ttl_days ? ' / ' + esc(m.ttl_days) + 'd' : '') + '</div>' +
        '<div><span class="mono">EXPIRES</span> ' + (m.expires_at ? esc(m.expires_at) : 'never') + '</div>' +
        '<div><span class="mono">RECALL</span> ' + esc(m.access_count) + ' times</div>' +
        '<div><span class="mono">REVISION</span> ' + esc(m.revision) + '</div>' +
        '</div>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Memory Content</h3>' +
        '<div class="kv-detail-body">' + esc(m.content) + '</div>' +
        '<div style="display:flex;flex-wrap:wrap;gap:0.3rem;margin-top:0.6rem;">' + tagChips(m.tags) + '</div>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Approval &amp; Privacy Screening</h3>' +
        '<ul class="kv-detail-list">' +
        '<li><strong>Approved:</strong> ' + (a.approved ? 'YES' : 'NO') + ' by ' + esc(a.approved_by || '—') + ' @ ' + esc(a.approved_at || '—') + (a.note ? ' — ' + esc(a.note) : '') + '</li>' +
        '<li><strong>Secrets detected:</strong> ' + (p.secrets_detected ? 'YES (BLOCKED)' : 'NO') +
        ' · <strong>Sensitive PII:</strong> ' + (p.sensitive_pii_detected ? (p.pii_explicitly_allowed ? 'YES (explicitly acknowledged)' : 'YES (NOT ALLOWED)') : 'NO') + '</li>' +
        (p.screening_note ? '<li><strong>Screening note:</strong> ' + esc(p.screening_note) + '</li>' : '') +
        '</ul>' +
        (!approved(m) ?
          '<form class="kv-inline-form" data-sm-action="approve">' +
          '<input class="input" name="approved_by" placeholder="Approve as (user)" required>' +
          '<input class="input" name="note" placeholder="Approval note">' +
          '<button type="submit" class="btn btn-sm">Explicitly Approve</button></form>' : '') +
        '<h3 class="panel-title" style="margin-top:1rem;">Retention &amp; Importance Settings</h3>' +
        '<form class="kv-inline-form" data-sm-action="expiration">' +
        '<select class="select" name="retention_policy">' +
        ['ttl', 'session', 'permanent'].map(function (v) { return '<option value="' + v + '"' + (v === m.retention_policy ? ' selected' : '') + '>' + v + '</option>'; }).join('') +
        '</select>' +
        '<input class="input" name="ttl_days" type="number" min="0" max="3650" placeholder="TTL days" value="' + (m.ttl_days == null ? '' : m.ttl_days) + '">' +
        '<button type="submit" class="btn btn-sm btn-ghost">Apply Expiration</button>' +
        '<button type="button" class="btn btn-sm btn-ghost" data-sm-action="pin">' + (m.pinned ? 'Unpin' : 'Pin Anchor') + '</button>' +
        '</form>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Related Memory Connections</h3>' +
        '<ul class="kv-detail-list">' + (rels || '<li>No explicit links yet.</li>') + '</ul>' +
        '<form class="kv-inline-form" data-sm-action="add-rel">' +
        '<input class="input" name="target_id" type="number" min="1" placeholder="Target SM-ID" required>' +
        '<select class="select" name="relation_type">' +
        ['relates_to', 'supports', 'supersedes', 'part_of', 'derived_from'].map(function (t) { return '<option value="' + t + '">' + t + '</option>'; }).join('') +
        '</select>' +
        '<input class="input" name="note" placeholder="Note (optional)">' +
        '<button type="submit" class="btn btn-sm btn-ghost">Link</button></form>' +
        '<h3 class="panel-title" style="margin-top:1rem;">History</h3>' +
        '<ul class="kv-detail-list">' + (hist || '<li>No history entries.</li>') + '</ul>' +
        '<div style="display:flex;gap:0.5rem;margin-top:1.2rem;">' +
        '<button type="button" class="btn btn-sm" data-sm-action="edit">Edit Memory</button>' +
        '<button type="button" class="btn btn-sm btn-ghost" data-sm-action="delete">Delete Memory</button>' +
        '</div>';
    }

    async function openDetail(id) {
      var data = await api('/api/memory/' + encodeURIComponent(id));
      if (!data.ok || !data.memory) { toast(data.error || 'Could not load memory.'); return; }
      var m = data.memory;
      openDrawerHtml('Shadow Memory · SM-' + m.id + ' (r' + m.revision + ')', m.title, detailHtml(m));
      document.getElementById('drawerBody').setAttribute('data-sm-id', m.id);
    }

    root.addEventListener('click', function (ev) {
      var card = ev.target.closest('[data-sm-id]');
      if (card) openDetail(card.getAttribute('data-sm-id'));
    });
    var tbody = document.getElementById('smTableBody');
    if (tbody) tbody.addEventListener('click', function (ev) {
      var btn = ev.target.closest('[data-sm-id]');
      if (btn) openDetail(btn.getAttribute('data-sm-id'));
    });

    var drawerBody = document.getElementById('drawerBody');
    if (drawerBody) {
      drawerBody.addEventListener('click', async function (ev) {
        var btn = ev.target.closest('[data-sm-action]');
        if (!btn || btn.tagName === 'FORM') return;
        var action = btn.getAttribute('data-sm-action');
        if (action === 'approve' || action === 'expiration' || action === 'add-rel') return;
        var id = drawerBody.getAttribute('data-sm-id');
        if (action === 'edit') {
          var res = await api('/api/memory/' + id);
          if (res.ok) openEditor(res.memory);
          return;
        }
        if (action === 'delete') {
          if (!window.confirm('Delete memory SM-' + id + '? History snapshots are preserved.')) return;
          var del = await api('/api/memory/' + id, { method: 'DELETE' });
          toast(del.ok ? 'Memory deleted (history retained).' : (del.error || 'Delete failed.'));
          if (window.DNC && window.DNC.closeDrawer) window.DNC.closeDrawer();
          refresh();
          return;
        }
        if (action === 'pin') {
          var cur = (state.items.find(function (x) { return String(x.id) === String(id); }) || {}).pinned;
          var pin = await api('/api/memory/' + id + '/pin', { method: 'POST', body: JSON.stringify({ pinned: !cur }) });
          toast(pin.ok ? (pin.memory.pinned ? 'Pinned anchor.' : 'Unpinned.') : 'Pin failed.');
          openDetail(id); refresh();
          return;
        }
        if (action === 'del-rel') {
          var dr = await api('/api/memory/' + id + '/relationships/' + btn.getAttribute('data-rel-id'), { method: 'DELETE' });
          toast(dr.ok ? 'Relationship removed.' : 'Remove failed.');
          openDetail(id); refresh();
        }
      });

      drawerBody.addEventListener('submit', async function (ev) {
        var form = ev.target.closest('form[data-sm-action]');
        if (!form) return;
        ev.preventDefault();
        var id = drawerBody.getAttribute('data-sm-id');
        var action = form.getAttribute('data-sm-action');
        var fd = new FormData(form);
        var payload = {};
        fd.forEach(function (v, k) { payload[k] = String(v).trim(); });
        var data;
        if (action === 'approve') {
          data = await api('/api/memory/' + id + '/approve', { method: 'POST', body: JSON.stringify(payload) });
        } else if (action === 'expiration') {
          if (payload.ttl_days) payload.ttl_days = parseInt(payload.ttl_days, 10);
          else payload.ttl_days = null;
          data = await api('/api/memory/' + id + '/expiration', { method: 'POST', body: JSON.stringify(payload) });
        } else if (action === 'add-rel') {
          payload.target_id = parseInt(payload.target_id, 10);
          data = await api('/api/memory/' + id + '/relationships', { method: 'POST', body: JSON.stringify(payload) });
        }
        if (data && data.ok) {
          toast('Saved.');
          openDetail(id);
          refresh();
        } else {
          toast((data && data.error) || 'Action failed.');
        }
      });
    }

    /* ---------- Create / Edit editor ---------- */
    var modal = document.getElementById('smEditorModal');
    var form = document.getElementById('smEditorForm');

    function openEditor(itemOrNull, preset) {
      state.editingId = itemOrNull ? itemOrNull.id : null;
      document.getElementById('smEditorTitle').textContent = itemOrNull
        ? 'Edit ' + (preset === 'summary' ? 'Conversation Summary' : 'Memory') + ' SM-' + itemOrNull.id
        : (preset === 'summary' ? 'New Conversation Summary' : 'New Memory');
      document.getElementById('smEditorSubmitBtn').textContent = itemOrNull ? 'Save Changes' : 'Approve & Save';
      form.reset();
      if (itemOrNull) {
        var a = itemOrNull.approval || {};
        var vals = {
          title: itemOrNull.title, scope: itemOrNull.scope, category: itemOrNull.category,
          project: itemOrNull.project || '', session_id: itemOrNull.session_id || '',
          tags: (itemOrNull.tags || []).join(', '), importance: Number(itemOrNull.importance).toFixed(2),
          retention_policy: itemOrNull.retention_policy, ttl_days: itemOrNull.ttl_days == null ? '' : itemOrNull.ttl_days,
          content: itemOrNull.content, approved_by: a.approved_by || '', note: a.note || '',
          allow_sensitive_pii: Boolean(itemOrNull.privacy && itemOrNull.privacy.pii_explicitly_allowed)
        };
        Object.keys(vals).forEach(function (k) {
          if (form.elements[k]) {
            if (form.elements[k].type === 'checkbox') form.elements[k].checked = vals[k];
            else form.elements[k].value = vals[k] == null ? '' : vals[k];
          }
        });
      } else if (preset === 'summary') {
        form.elements.scope.value = 'conversation';
        form.elements.category.value = 'conversation_summary';
        form.elements.title.value = 'Conversation summary · ' + new Date().toISOString().slice(0, 16).replace('T', ' ');
      }
      modal.classList.add('open');
    }

    function closeEditor() { modal.classList.remove('open'); }
    document.getElementById('smNewBtn').addEventListener('click', function () { openEditor(null); });
    document.getElementById('smSummaryBtn').addEventListener('click', function () { openEditor(null, 'summary'); });
    document.getElementById('smEditorCloseBtn').addEventListener('click', closeEditor);
    document.getElementById('smEditorCancelBtn').addEventListener('click', closeEditor);
    modal.addEventListener('click', function (ev) { if (ev.target === modal) closeEditor(); });

    form.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var fd = new FormData(form);
      var payload = { approval: {} };
      fd.forEach(function (v, k) { payload[k] = typeof v === 'string' ? v.trim() : v; });
      payload.tags = payload.tags ? payload.tags.split(',').map(function (x) { return x.trim(); }).filter(Boolean) : [];
      payload.importance = parseFloat(payload.importance || '0.5');
      payload.ttl_days = payload.ttl_days === '' ? null : parseInt(payload.ttl_days, 10);
      payload.allow_sensitive_pii = form.elements.allow_sensitive_pii.checked;
      payload.approval = {
        approved_by: payload.approved_by,
        approved: true,
        note: payload.note || ''
      };
      delete payload.approved_by;
      delete payload.note;
      if (!payload.project) payload.project = null;
      if (!payload.session_id) payload.session_id = null;

      var data = state.editingId
        ? await api('/api/memory/' + state.editingId, { method: 'PATCH', body: JSON.stringify(payload) })
        : await api('/api/memory', { method: 'POST', body: JSON.stringify(payload) });
      if (data.ok) {
        toast(data.duplicate ? 'Exact duplicate found; existing memory returned.' : 'Memory approved and saved.');
        closeEditor();
        refresh();
      } else {
        toast(data.error || 'Could not save memory.');
      }
    });

    /* ---------- Privacy audit ---------- */
    var auditBtn = document.getElementById('smAuditBtn');
    if (auditBtn) auditBtn.addEventListener('click', async function () {
      var data = await api('/api/memory/privacy-audit');
      if (!data.ok) { toast('Privacy audit unavailable.'); return; }
      var rows = (data.flagged || []).map(function (f) {
        return '<li><strong>SM-' + esc(f.memory_id) + '</strong> · ' + esc(f.title) +
          ' · approved=' + (f.approved ? 'YES' : 'NO') + ' · quarantined=' + (f.quarantined ? 'YES' : 'NO') +
          ' · retrievable=' + (f.retrievable ? 'YES' : 'NO') +
          (f.screening.secret_categories.length ? ' · SECRET:' + esc(f.screening.secret_categories.join(',')) : '') +
          (f.screening.pii_categories.length ? ' · PII:' + esc(f.screening.pii_categories.join(',')) : '') + '</li>';
      }).join('');
      openDrawerHtml('Shadow Memory · Privacy Audit', 'Privacy & Approval Inspection',
        '<div class="kv-detail-meta">' +
        '<div><span class="mono">SCANNED</span> ' + esc(data.scanned) + '</div>' +
        '<div><span class="mono">SECRETS</span> ' + esc(data.records_with_secrets) + '</div>' +
        '<div><span class="mono">PII</span> ' + esc(data.records_with_pii) + '</div>' +
        '<div><span class="mono">UNAPPROVED</span> ' + esc(data.unapproved_or_quarantined) + '</div></div>' +
        '<p class="kv-hint">' + esc(data.policy) + '</p>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Flagged / Quarantined Records</h3>' +
        '<ul class="kv-detail-list">' + (rows || '<li>None — all stored memories are approved and privacy-clean.</li>') + '</ul>');
    });

    /* ---------- Export & backup ---------- */
    var exportBtn = document.getElementById('smExportBtn');
    if (exportBtn) exportBtn.addEventListener('click', function () {
      var menu = document.getElementById('smExportMenu');
      if (menu) { menu.remove(); return; }
      var el = document.createElement('div');
      el.id = 'smExportMenu';
      el.style.cssText = 'position:absolute;right:0;top:100%;z-index:30;display:flex;flex-direction:column;gap:0.2rem;padding:0.4rem;background:var(--bg-surface);border:1px solid rgba(138,125,175,0.28);border-radius:8px;';
      el.innerHTML =
        '<a class="btn btn-sm btn-ghost" href="/api/memory/export?format=json&download=1">JSON export</a>' +
        '<a class="btn btn-sm btn-ghost" href="/api/memory/export?format=markdown&download=1">Markdown export</a>' +
        '<a class="btn btn-sm btn-ghost" href="/api/memory/export?format=backup&download=1">SQLite backup</a>';
      exportBtn.parentElement.style.position = 'relative';
      exportBtn.parentElement.appendChild(el);
      window.setTimeout(function () {
        document.addEventListener('click', function once(ev) {
          if (!exportBtn.contains(ev.target) && !el.contains(ev.target)) {
            if (el.parentNode) el.remove();
            document.removeEventListener('click', once);
          }
        });
      }, 0);
    });

    var backupBtn = document.getElementById('smBackupBtn');
    if (backupBtn) backupBtn.addEventListener('click', async function () {
      var res = await api('/api/memory/backup', { method: 'POST' });
      toast(res.ok ? 'SQLite backup created.' : (res.error || 'Backup failed.'));
      refresh();
    });

    render(state.items);
  });
})();
