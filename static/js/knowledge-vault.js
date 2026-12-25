/* ==========================================================================
   DARCK NEURAL CORE — Knowledge Vault Live Dashboard (Phase 05)
   Binds the dashboard to real SQLite/FTS5 data via /api/vault/* endpoints.
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', function () {
    var root = document.getElementById('kvCards');
    if (!root) return;

    var initialEl = document.getElementById('kvInitialData');
    var initial = {};
    try { initial = JSON.parse(initialEl ? initialEl.textContent : '{}'); } catch (e) { initial = {}; }

    var state = {
      items: initial.items || [],
      category: 'all',
      status: 'all',
      onlyConfirmed: false,
      query: '',
      view: 'grid',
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
      var options = Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {});
      var resp = await fetch(url, options);
      var data = await resp.json().catch(function () { return { ok: false, error: 'Invalid JSON response' }; });
      if (!resp.ok && data.ok !== false) data.ok = false;
      return data;
    }

    function statusClass(item) {
      if (item.is_confirmed_fact) return 'tag-ok';
      return (item.verification_status === 'retracted' || item.verification_status === 'contradicted') ? 'tag-danger' : 'tag-warn';
    }

    function tagChips(tags) {
      return (tags || []).slice(0, 4).map(function (t) {
        return '<span class="tag tag-demo">#' + esc(t) + '</span>';
      }).join('');
    }

    function cardHtml(item) {
      var snippet = item.summary || ((item.content || '').slice(0, 160) + ((item.content || '').length > 160 ? '…' : ''));
      return '<article class="vault-card kv-card" data-kv-id="' + esc(item.id) + '" data-category="' + esc(item.category) + '">' +
        '<div class="stat-head"><span class="mono" style="font-size:0.68rem;color:var(--accent-300);">KV-' + esc(item.id) + ' · r' + esc(item.revision) + '</span>' +
        '<span class="tag ' + statusClass(item) + '">' + esc(String(item.verification_status).toUpperCase()) + '</span></div>' +
        '<div class="cell-primary" style="font-size:0.9rem;">' + esc(item.title) + '</div>' +
        '<p style="margin:0;font-size:0.78rem;color:var(--text-secondary);flex:1;">' + esc(snippet) + '</p>' +
        '<div style="display:flex;flex-wrap:wrap;gap:0.25rem;"><span class="tag tag-info">' + esc(item.category) + '</span>' + tagChips(item.tags) + '</div>' +
        (item.verification_warning ? '<div class="kv-warning">' + esc(item.verification_warning) + '</div>' : '') +
        '<div style="display:flex;justify-content:space-between;font-family:var(--font-mono);font-size:0.64rem;color:var(--text-muted);padding-top:0.35rem;border-top:1px solid rgba(138,125,175,0.1);">' +
        '<span>' + esc(item.provenance.origin_type) + ' · ' + esc(String(item.provenance.origin_ref).slice(0, 34)) + '</span>' +
        '<span style="color:var(--accent-200);">Inspect →</span></div></article>';
    }

    function rowHtml(item) {
      return '<tr data-kv-id="' + esc(item.id) + '" data-category="' + esc(item.category) + '">' +
        '<td class="mono" style="color:var(--accent-300);">KV-' + esc(item.id) + '</td>' +
        '<td class="cell-primary">' + esc(item.title) + '</td>' +
        '<td><span class="tag tag-info">' + esc(item.category) + '</span></td>' +
        '<td><span class="tag ' + statusClass(item) + '">' + esc(String(item.verification_status).toUpperCase()) + '</span></td>' +
        '<td class="mono">' + Number(item.confidence).toFixed(2) + ' <span style="color:var(--text-muted);">' + esc(item.confidence_label) + '</span></td>' +
        '<td class="mono" style="font-size:0.68rem;">' + esc(item.provenance.origin_type) + ':' + esc(String(item.provenance.origin_ref).slice(0, 28)) + '</td>' +
        '<td><button type="button" class="btn btn-sm btn-ghost kv-inspect" data-kv-id="' + esc(item.id) + '">Inspect</button></td></tr>';
    }

    function render(items) {
      state.items = items || [];
      root.innerHTML = state.items.map(cardHtml).join('');
      var tbody = document.getElementById('kvTableBody');
      if (tbody) tbody.innerHTML = state.items.map(rowHtml).join('');
      var empty = document.getElementById('kvEmptyState');
      if (empty) empty.classList.toggle('hidden', state.items.length > 0);
    }

    function updateStats(stats) {
      if (!stats) return;
      var values = document.querySelectorAll('#mainContent .stat-value');
      if (values.length >= 4) {
        values[0].textContent = String(stats.total_items || 0);
        values[1].textContent = String(stats.confirmed_facts || 0);
        values[2].textContent = String(stats.unverified_items || 0);
        values[3].textContent = (stats.categories_count || 0) + ' / ' + (stats.sources_count || 0);
      }
      var policy = document.querySelector('.kv-policy-note .tag');
      if (policy) {
        policy.textContent = (stats.fts_enabled ? 'FTS5 INDEX ON' : 'LIKE FALLBACK') + ' · SCHEMA v' + (stats.schema_version || 0);
      }
    }

    var refreshTimer = null;
    function scheduleRefresh() {
      if (refreshTimer) window.clearTimeout(refreshTimer);
      refreshTimer = window.setTimeout(refresh, 220);
    }

    async function refresh() {
      var params = new URLSearchParams({ limit: '120' });
      if (state.category !== 'all') params.set('category', state.category);
      if (state.status !== 'all') params.set('status', state.status);
      if (state.onlyConfirmed) params.set('only_confirmed', '1');
      if (state.query) params.set('q', state.query);
      try {
        var data = await api('/api/vault/knowledge?' + params.toString());
        if (data.ok) {
          render(data.items);
          updateStats(data.stats);
        } else {
          toast(data.error || 'Failed to load knowledge records.');
        }
      } catch (err) {
        toast('Vault API unavailable.');
      }
    }

    /* ---------- Filters & view toggle ---------- */
    var catBar = document.getElementById('kvCategoryFilter');
    if (catBar) {
      catBar.addEventListener('click', function (ev) {
        var chip = ev.target.closest('[data-category]');
        if (!chip) return;
        catBar.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
        chip.classList.add('active');
        state.category = chip.getAttribute('data-category');
        refresh();
      });
    }
    var statusFilter = document.getElementById('kvStatusFilter');
    if (statusFilter) statusFilter.addEventListener('change', function () {
      state.status = statusFilter.value; refresh();
    });
    var onlyConfirmed = document.getElementById('kvOnlyConfirmed');
    if (onlyConfirmed) onlyConfirmed.addEventListener('change', function () {
      state.onlyConfirmed = onlyConfirmed.checked; refresh();
    });
    var search = document.getElementById('kvSearch');
    if (search) search.addEventListener('input', function () {
      state.query = search.value.trim(); scheduleRefresh();
    });
    document.querySelectorAll('[data-kv-view]').forEach(function (btn) {
      btn.addEventListener('click', function () {
        document.querySelectorAll('[data-kv-view]').forEach(function (b) { b.classList.remove('active'); });
        btn.classList.add('active');
        state.view = btn.getAttribute('data-kv-view');
        var isGrid = state.view === 'grid';
        document.getElementById('kvGridView').classList.toggle('hidden', !isGrid);
        document.getElementById('kvTableView').classList.toggle('hidden', isGrid);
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

    function detailHtml(item) {
      var p = item.provenance || {};
      var warning = item.verification_warning
        ? '<div class="kv-warning" style="margin-bottom:0.9rem;">' + esc(item.verification_warning) + '</div>'
        : '<div class="kv-confirmed" style="margin-bottom:0.9rem;">CONFIRMED FACT · verified by ' + esc(item.verified_by || 'unknown') + '</div>';
      var sources = (item.sources || []).map(function (s) {
        return '<li><strong>' + esc(s.title || s.citation || 'Source') + '</strong>' +
          (s.url ? ' — <a href="' + esc(s.url) + '" target="_blank" rel="noopener noreferrer">' + esc(s.url) + '</a>' : '') +
          (s.locator ? ' <span class="mono">[' + esc(s.locator) + ']</span>' : '') +
          ' <button type="button" class="btn btn-sm btn-ghost" data-kv-action="del-source" data-source-id="' + esc(s.source_id) + '">✕</button></li>';
      }).join('');
      var rels = (item.relationships || []).map(function (r) {
        return '<li><span class="tag tag-info">' + esc(r.direction) + '</span> <strong>' + esc(r.relation_type) + '</strong> → ' +
          '#' + esc(r.source_id === item.id ? r.target_id : r.source_id) + ' ' + esc(r.related_title || '') +
          ' <button type="button" class="btn btn-sm btn-ghost" data-kv-action="del-rel" data-rel-id="' + esc(r.relationship_id) + '">✕</button></li>';
      }).join('');
      var history = (item.history || []).slice(0, 12).map(function (h) {
        return '<li><span class="mono">' + esc(h.changed_at) + '</span> · <strong>' + esc(h.action) + '</strong> r' +
          esc(h.revision) + ' · ' + esc(h.actor) + (h.message ? ' — ' + esc(h.message) : '') + '</li>';
      }).join('');

      return warning +
        '<div class="kv-detail-meta">' +
        '<div><span class="mono">ID</span> KV-' + esc(item.id) + '</div>' +
        '<div><span class="mono">CATEGORY</span> ' + esc(item.category) + '</div>' +
        '<div><span class="mono">CONFIDENCE</span> ' + Number(item.confidence).toFixed(2) + ' (' + esc(item.confidence_label) + ')</div>' +
        '<div><span class="mono">STATUS</span> ' + esc(item.verification_status) + '</div>' +
        '<div><span class="mono">REVISION</span> ' + esc(item.revision) + '</div>' +
        '<div><span class="mono">UPDATED</span> ' + esc(item.updated_at) + '</div>' +
        '</div>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Content</h3>' +
        '<div class="kv-detail-body">' + esc(item.content) + '</div>' +
        '<div style="display:flex;flex-wrap:wrap;gap:0.3rem;margin-top:0.6rem;">' + tagChips(item.tags) + '</div>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Provenance (mandatory)</h3>' +
        '<ul class="kv-detail-list">' +
        '<li><strong>Origin:</strong> ' + esc(p.origin_type) + ' / <span class="mono">' + esc(p.origin_ref) + '</span></li>' +
        '<li><strong>Author:</strong> ' + esc(p.author || '—') + ' · <strong>Method:</strong> ' + esc(p.method || '—') + '</li>' +
        '<li><strong>Collected:</strong> ' + esc(p.collected_at || '—') + (p.source_url ? ' · <a href="' + esc(p.source_url) + '" target="_blank" rel="noopener noreferrer">' + esc(p.source_url) + '</a>' : '') + '</li>' +
        (item.verification_note ? '<li><strong>Verification note:</strong> ' + esc(item.verification_note) + '</li>' : '') +
        '</ul>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Source References</h3>' +
        '<ul class="kv-detail-list">' + (sources || '<li>No explicit source references.</li>') + '</ul>' +
        '<form class="kv-inline-form" data-kv-action="add-source">' +
        '<input class="input" name="title" placeholder="Source title" required>' +
        '<input class="input" name="url" placeholder="URL (optional)">' +
        '<input class="input" name="citation" placeholder="Citation / locator">' +
        '<button type="submit" class="btn btn-sm btn-ghost">Add source</button></form>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Relationships</h3>' +
        '<ul class="kv-detail-list">' + (rels || '<li>No relationships yet.</li>') + '</ul>' +
        '<form class="kv-inline-form" data-kv-action="add-rel">' +
        '<input class="input" name="target_id" type="number" min="1" placeholder="Target KV-ID" required>' +
        '<select class="select" name="relation_type">' +
        ['relates_to', 'supports', 'contradicts', 'derived_from', 'supersedes', 'part_of'].map(function (t) {
          return '<option value="' + t + '">' + t + '</option>';
        }).join('') + '</select>' +
        '<input class="input" name="note" placeholder="Note (optional)">' +
        '<button type="submit" class="btn btn-sm btn-ghost">Link</button></form>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Verification</h3>' +
        '<form class="kv-inline-form" data-kv-action="verify">' +
        '<select class="select" name="status">' +
        ['unverified', 'reviewed', 'verified', 'contradicted', 'retracted'].map(function (s) {
          return '<option value="' + s + '"' + (s === item.verification_status ? ' selected' : '') + '>' + s + '</option>';
        }).join('') + '</select>' +
        '<input class="input" name="confidence" type="number" min="0" max="1" step="0.05" value="' + Number(item.confidence).toFixed(2) + '">' +
        '<input class="input" name="verified_by" placeholder="Verified by" value="' + esc(item.verified_by || '') + '">' +
        '<input class="input" name="note" placeholder="Evidence / note">' +
        '<button type="submit" class="btn btn-sm">Apply</button></form>' +
        '<h3 class="panel-title" style="margin-top:1rem;">Knowledge History</h3>' +
        '<ul class="kv-detail-list">' + (history || '<li>No history entries.</li>') + '</ul>' +
        '<div style="display:flex;gap:0.5rem;margin-top:1.2rem;">' +
        '<button type="button" class="btn btn-sm" data-kv-action="edit">Edit Entry</button>' +
        '<button type="button" class="btn btn-sm btn-ghost" data-kv-action="delete">Delete Entry</button>' +
        '</div>';
    }

    async function openDetail(id) {
      var data = await api('/api/vault/knowledge/' + encodeURIComponent(id));
      if (!data.ok || !data.item) { toast(data.error || 'Could not load entry.'); return; }
      var item = data.item;
      openDrawerHtml('Knowledge Vault · KV-' + item.id + ' (r' + item.revision + ')', item.title, detailHtml(item));
      var body = document.getElementById('drawerBody');
      body.setAttribute('data-kv-id', item.id);
    }

    root.addEventListener('click', function (ev) {
      var card = ev.target.closest('[data-kv-id]');
      if (card) openDetail(card.getAttribute('data-kv-id'));
    });
    var tbody = document.getElementById('kvTableBody');
    if (tbody) tbody.addEventListener('click', function (ev) {
      var btn = ev.target.closest('[data-kv-id]');
      if (btn) openDetail(btn.getAttribute('data-kv-id'));
    });

    var drawerBody = document.getElementById('drawerBody');
    if (drawerBody) {
      drawerBody.addEventListener('click', async function (ev) {
        var btn = ev.target.closest('[data-kv-action]');
        if (!btn || btn.tagName === 'FORM') return;
        var action = btn.getAttribute('data-kv-action');
        if (action === 'verify' || action === 'add-source' || action === 'add-rel') return;
        var id = drawerBody.getAttribute('data-kv-id');
        if (action === 'edit') { openEditor(id); return; }
        if (action === 'delete') {
          if (!window.confirm('Delete knowledge item KV-' + id + '? History snapshots are preserved.')) return;
          var del = await api('/api/vault/knowledge/' + id, { method: 'DELETE' });
          toast(del.ok ? 'Entry deleted (history retained).' : (del.error || 'Delete failed.'));
          if (window.DNC && window.DNC.closeDrawer) window.DNC.closeDrawer();
          refresh();
          return;
        }
        if (action === 'del-source') {
          var ds = await api('/api/vault/knowledge/' + id + '/sources/' + btn.getAttribute('data-source-id'), { method: 'DELETE' });
          toast(ds.ok ? 'Source removed.' : 'Remove failed.');
          openDetail(id); refresh();
          return;
        }
        if (action === 'del-rel') {
          var dr = await api('/api/vault/knowledge/' + id + '/relationships/' + btn.getAttribute('data-rel-id'), { method: 'DELETE' });
          toast(dr.ok ? 'Relationship removed.' : 'Remove failed.');
          openDetail(id); refresh();
        }
      });

      drawerBody.addEventListener('submit', async function (ev) {
        var form = ev.target.closest('form[data-kv-action]');
        if (!form) return;
        ev.preventDefault();
        var id = drawerBody.getAttribute('data-kv-id');
        var action = form.getAttribute('data-kv-action');
        var fd = new FormData(form);
        var payload = {};
        fd.forEach(function (v, k) { payload[k] = String(v).trim(); });
        var data;
        if (action === 'add-source') {
          data = await api('/api/vault/knowledge/' + id + '/sources', { method: 'POST', body: JSON.stringify(payload) });
        } else if (action === 'add-rel') {
          payload.target_id = parseInt(payload.target_id, 10);
          data = await api('/api/vault/knowledge/' + id + '/relationships', { method: 'POST', body: JSON.stringify(payload) });
        } else if (action === 'verify') {
          if (payload.confidence) payload.confidence = parseFloat(payload.confidence);
          data = await api('/api/vault/knowledge/' + id + '/verify', { method: 'POST', body: JSON.stringify(payload) });
        }
        if (data && data.ok) {
          toast(action === 'verify' ? 'Verification status updated.' : 'Saved.');
          openDetail(id);
          refresh();
        } else {
          toast((data && data.error) || 'Action failed.');
        }
      });
    }

    /* ---------- Create / Edit editor ---------- */
    var modal = document.getElementById('kvEditorModal');
    var form = document.getElementById('kvEditorForm');

    function openEditor(itemOrNull) {
      state.editingId = itemOrNull ? itemOrNull.id : null;
      document.getElementById('kvEditorTitle').textContent = itemOrNull ? 'Edit KV-' + itemOrNull.id : 'New Knowledge Entry';
      document.getElementById('kvEditorSubmitBtn').textContent = itemOrNull ? 'Save Changes' : 'Create Entry';
      form.reset();
      if (itemOrNull) {
        var p = itemOrNull.provenance || {};
        var vals = {
          title: itemOrNull.title, category: itemOrNull.category,
          tags: (itemOrNull.tags || []).join(', '), confidence: Number(itemOrNull.confidence).toFixed(2),
          verification_status: itemOrNull.verification_status, verified_by: itemOrNull.verified_by || '',
          verification_note: itemOrNull.verification_note || '', summary: itemOrNull.summary || '',
          content: itemOrNull.content, origin_type: p.origin_type || 'manual',
          origin_ref: p.origin_ref || '', author: p.author || '', source_url: p.source_url || '',
          citation: (itemOrNull.sources && itemOrNull.sources[0] && itemOrNull.sources[0].citation) || ''
        };
        Object.keys(vals).forEach(function (k) {
          if (form.elements[k]) form.elements[k].value = vals[k] == null ? '' : vals[k];
        });
      }
      modal.classList.add('open');
    }

    function closeEditor() { modal.classList.remove('open'); }
    document.getElementById('kvNewBtn').addEventListener('click', function () { openEditor(null); });
    document.getElementById('kvEditorCloseBtn').addEventListener('click', closeEditor);
    document.getElementById('kvEditorCancelBtn').addEventListener('click', closeEditor);
    modal.addEventListener('click', function (ev) { if (ev.target === modal) closeEditor(); });

    form.addEventListener('submit', async function (ev) {
      ev.preventDefault();
      var fd = new FormData(form);
      var payload = { provenance: {} };
      fd.forEach(function (v, k) { payload[k] = String(v).trim(); });
      payload.tags = payload.tags ? payload.tags.split(',').map(function (x) { return x.trim(); }).filter(Boolean) : [];
      payload.confidence = parseFloat(payload.confidence || '0.5');
      ['origin_type', 'origin_ref', 'author', 'source_url'].forEach(function (k) {
        payload.provenance[k] = payload[k] || undefined;
      });
      if (payload.citation) {
        payload.sources = [{ title: payload.origin_ref, citation: payload.citation, url: payload.source_url || null }];
      }
      ['origin_type', 'origin_ref', 'author', 'source_url', 'citation'].forEach(function (k) { delete payload[k]; });
      if (payload.verified_by === '') payload.verified_by = null;
      if (payload.verification_note === '') payload.verification_note = null;

      var data = state.editingId
        ? await api('/api/vault/knowledge/' + state.editingId, { method: 'PATCH', body: JSON.stringify(payload) })
        : await api('/api/vault/knowledge', { method: 'POST', body: JSON.stringify(payload) });
      if (data.ok) {
        toast(data.duplicate ? 'Exact duplicate found; existing entry returned.' : (state.editingId ? 'Entry updated.' : 'Knowledge entry created (unverified unless explicitly verified).'));
        closeEditor();
        refresh();
      } else {
        toast(data.error || 'Could not save entry.');
      }
    });

    /* ---------- Export & backup ---------- */
    var exportBtn = document.getElementById('kvExportBtn');
    if (exportBtn) {
      exportBtn.addEventListener('click', function () {
        var menu = document.getElementById('kvExportMenu');
        if (menu) { menu.remove(); return; }
        var el = document.createElement('div');
        el.id = 'kvExportMenu';
        el.style.cssText = 'position:absolute;right:0;top:100%;z-index:30;display:flex;flex-direction:column;gap:0.2rem;padding:0.4rem;background:var(--bg-surface);border:1px solid rgba(138,125,175,0.28);border-radius:8px;';
        el.innerHTML =
          '<a class="btn btn-sm btn-ghost" href="/api/vault/export?format=json&download=1">JSON export</a>' +
          '<a class="btn btn-sm btn-ghost" href="/api/vault/export?format=markdown&download=1">Markdown export</a>' +
          '<a class="btn btn-sm btn-ghost" href="/api/vault/export?format=backup&download=1">SQLite backup</a>';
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
    }
    var backupBtn = document.getElementById('kvBackupBtn');
    if (backupBtn) backupBtn.addEventListener('click', async function () {
      var res = await api('/api/vault/backup', { method: 'POST' });
      toast(res.ok ? 'SQLite backup created.' : (res.error || 'Backup failed.'));
      refresh();
    });

    render(state.items);
  });
})();
