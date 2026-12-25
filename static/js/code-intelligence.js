/* ==========================================================================
   DARCK NEURAL CORE — Code Intelligence Live Dashboard (Phase 08)
   Read-only static analysis, dependency inspection, docs/test recs,
   backup-first approval-gated change proposals & DARK EVOLUTION integration.
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', function () {
    if (!document.getElementById('ciFilesBody')) return;

    var initialEl = document.getElementById('ciInitialData');
    var initial = {};
    try { initial = JSON.parse(initialEl ? initialEl.textContent : '{}'); } catch (e) { initial = {}; }

    var state = {
      files: (initial.scan && initial.scan.files) ? initial.scan.files : [],
      proposals: initial.proposals || []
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

    function renderFiles(filterText) {
      var body = document.getElementById('ciFilesBody');
      if (!body) return;
      var q = String(filterText || '').toLowerCase();
      var list = state.files.filter(function (f) {
        return !q || f.path.toLowerCase().indexOf(q) >= 0 || f.language.toLowerCase().indexOf(q) >= 0;
      }).slice(0, 120);
      body.innerHTML = list.map(function (f) {
        return '<tr>' +
          '<td class="mono" style="font-size:0.7rem;">' + esc(f.path) + '</td>' +
          '<td><span class="tag tag-info">' + esc(f.language) + '</span></td>' +
          '<td class="mono">' + esc(f.lines) + '</td>' +
          '<td><button type="button" class="btn btn-sm btn-ghost ci-analyze-file" data-path="' + esc(f.path) + '">Analyze</button></td></tr>';
      }).join('');
    }

    function renderProposals() {
      var body = document.getElementById('ciProposalsBody');
      if (!body) return;
      body.innerHTML = state.proposals.map(function (p) {
        var cls = p.status === 'applied' ? 'tag-ok' : (['pending', 'rolled_back'].indexOf(p.status) >= 0 ? 'tag-warn' : 'tag-info');
        var tests = p.test_passed === null || p.test_passed === undefined
          ? '—'
          : (p.test_passed ? '<span class="tag tag-ok">PASS</span>' : '<span class="tag tag-warn">FAIL · ROLLBACK</span>');
        return '<tr>' +
          '<td class="mono" style="color:var(--accent-300);">P-' + esc(p.proposal_id) + '</td>' +
          '<td class="mono" style="font-size:0.7rem;">' + esc(p.file_path) + '</td>' +
          '<td><span class="tag ' + cls + '">' + esc(String(p.status || '').toUpperCase()) + '</span></td>' +
          '<td>' + esc(p.rationale || '—') + '</td>' +
          '<td>' + tests + '</td>' +
          '<td><div style="display:flex;gap:0.25rem;flex-wrap:wrap;">' +
          '<button type="button" class="btn btn-sm btn-ghost ci-view-prop" data-id="' + esc(p.proposal_id) + '">Diff</button>' +
          (p.status === 'pending' ? '<button type="button" class="btn btn-sm ci-approve-prop" data-id="' + esc(p.proposal_id) + '">Approve</button>' : '') +
          (p.status === 'approved' ? '<button type="button" class="btn btn-sm btn-primary ci-apply-prop" data-id="' + esc(p.proposal_id) + '">Apply</button>' : '') +
          (p.status === 'applied' ? '<button type="button" class="btn btn-sm btn-ghost ci-rollback-prop" data-id="' + esc(p.proposal_id) + '">Rollback</button>' : '') +
          '</div></td></tr>';
      }).join('');
      var empty = document.getElementById('ciProposalsEmpty');
      if (empty) empty.classList.toggle('hidden', state.proposals.length > 0);
    }

    function analysisHtml(a) {
      var counts = a.issue_counts || { error: 0, warning: 0, info: 0 };
      var issues = (a.issues || []).map(function (i) {
        var cls = i.severity === 'error' ? 'tag-warn' : (i.severity === 'warning' ? 'tag-demo' : 'tag-info');
        return '<li style="margin-bottom:0.65rem;">' +
          '<span class="tag ' + cls + '">' + esc(String(i.severity || '').toUpperCase()) + '</span> ' +
          '<span class="mono">L' + esc(i.line) + ':' + esc(i.column) + '</span> ' +
          '<strong>' + esc(i.message) + '</strong>' +
          '<div class="panel-meta">' + esc(i.explanation) + '</div>' +
          '<div class="panel-meta" style="color:var(--accent-200);">Suggestion: ' + esc(i.suggestion) + '</div></li>';
      }).join('');
      var recs = (a.test_recommendations || []).map(function (r) { return '<li>' + esc(r) + '</li>'; }).join('');
      var suggs = (a.suggestions || []).map(function (s) { return '<li>' + esc(s) + '</li>'; }).join('');
      return '<div class="kv-detail-meta">' +
        '<div><span class="mono">LANGUAGE</span> ' + esc(a.language) + '</div>' +
        '<div><span class="mono">SYNTAX</span> ' + (a.syntax_ok ? 'OK' : 'ERROR') + '</div>' +
        '<div><span class="mono">LINES</span> ' + esc(a.line_count) + '</div>' +
        '<div><span class="mono">COMPLEXITY</span> ' + esc(a.complexity_score) + ' (' + esc(a.complexity_label) + ')</div>' +
        '<div><span class="mono">ERRORS</span> ' + esc(counts.error) + '</div>' +
        '<div><span class="mono">WARNINGS</span> ' + esc(counts.warning) + '</div>' +
        '</div>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Issues &amp; Bug Explanations (' + (a.issues || []).length + ')</h3>' +
        '<ul class="kv-detail-list">' + (issues || '<li>No static issues detected.</li>') + '</ul>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Code Suggestions</h3>' +
        '<ul class="kv-detail-list">' + (suggs || '<li>—</li>') + '</ul>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Test Recommendations</h3>' +
        '<ul class="kv-detail-list">' + (recs || '<li>—</li>') + '</ul>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Generated Documentation</h3>' +
        '<pre class="code-pre" style="white-space:pre-wrap;max-height:240px;overflow:auto;">' + esc(a.documentation_md || '') + '</pre>';
    }

    async function refreshProposals() {
      var res = await api('/api/code/proposals');
      if (Array.isArray(res.items)) {
        state.proposals = res.items;
        renderProposals();
      }
    }

    var filterEl = document.getElementById('ciFileFilter');
    if (filterEl) filterEl.addEventListener('input', function () { renderFiles(filterEl.value); });

    var scanBtn = document.getElementById('ciScanBtn');
    if (scanBtn) scanBtn.addEventListener('click', async function () {
      var res = await api('/api/code/structure');
      if (res.ok) {
        state.files = res.files || [];
        renderFiles(filterEl ? filterEl.value : '');
        toast('Scanned ' + res.file_count + ' files (' + res.total_lines + ' lines)');
      }
    });

    var depsBtn = document.getElementById('ciDepsBtn');
    if (depsBtn) depsBtn.addEventListener('click', async function () {
      var res = await api('/api/code/dependencies');
      if (!res.ok) return toast(res.error || 'Dependency scan failed');
      var ext = Object.keys(res.external_imports || {}).map(function (k) {
        return '<li><code>' + esc(k) + '</code> — used in ' + res.external_imports[k].length + ' file(s)</li>';
      }).join('');
      openDrawerHtml(
        'Code Intelligence · Dependencies',
        'Project Imports & Requirements',
        '<h3 class="panel-title">Declared (requirements.txt)</h3><p class="mono">' + esc((res.declared_requirements || []).join(', ') || 'none') + '</p>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">External Imports</h3><ul class="kv-detail-list">' + (ext || '<li>None detected.</li>') + '</ul>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Local Packages</h3><p class="mono">' + esc((res.local_packages || []).join(', ') || 'none') + '</p>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Stdlib Modules (' + (res.stdlib_modules || []).length + ')</h3><p class="mono" style="font-size:0.7rem;">' + esc((res.stdlib_modules || []).join(', ')) + '</p>'
      );
    });

    var snapBtn = document.getElementById('ciSnapshotBtn');
    if (snapBtn) snapBtn.addEventListener('click', async function () {
      snapBtn.disabled = true;
      try {
        var res = await api('/api/evolution/snapshot', { method: 'POST', body: '{}' });
        toast(res.ok ? 'Snapshot #' + res.snapshot_id + ' sent to Dark Evolution' : (res.error || 'Snapshot failed'));
      } finally {
        snapBtn.disabled = false;
      }
    });

    var analyzeSnippetBtn = document.getElementById('ciAnalyzeSnippetBtn');
    if (analyzeSnippetBtn) analyzeSnippetBtn.addEventListener('click', async function () {
      var content = document.getElementById('ciSnippetInput').value;
      var language = document.getElementById('ciSnippetLang').value;
      var res = await api('/api/code/analyze', {
        method: 'POST', body: JSON.stringify({ content: content, language: language, filename: 'snippet.' + (language === 'python' ? 'py' : language === 'javascript' ? 'js' : language) })
      });
      var out = document.getElementById('ciAnalysisOutput');
      if (res.ok && res.analysis) {
        out.innerHTML = analysisHtml(res.analysis);
      } else {
        toast(res.error || 'Analysis failed');
      }
    });

    var refreshPropsBtn = document.getElementById('ciRefreshProposalsBtn');
    if (refreshPropsBtn) refreshPropsBtn.addEventListener('click', refreshProposals);

    document.addEventListener('click', async function (e) {
      var btn = e.target.closest('button');
      if (!btn) return;
      if (btn.classList.contains('ci-analyze-file')) {
        var path = btn.getAttribute('data-path');
        var res = await api('/api/code/analyze', { method: 'POST', body: JSON.stringify({ path: path }) });
        if (res.ok && res.analysis) {
          openDrawerHtml('Code Intelligence · Static Analysis', path, analysisHtml(res.analysis));
        } else {
          toast(res.error || 'Could not analyze file');
        }
      } else if (btn.classList.contains('ci-view-prop')) {
        var id = Number(btn.getAttribute('data-id'));
        var prop = state.proposals.find(function (p) { return p.proposal_id === id; });
        if (!prop) return;
        openDrawerHtml(
          'Change Proposal P-' + prop.proposal_id,
          prop.file_path,
          '<div class="kv-warning" style="margin-bottom:0.8rem;">Status: ' + esc(prop.status) + ' · Backup: ' + esc(prop.backup_path || '—') + '</div>' +
          '<p><strong>Rationale:</strong> ' + esc(prop.rationale || '—') + '</p>' +
          '<pre class="code-pre" style="white-space:pre-wrap;max-height:360px;overflow:auto;">' + esc(prop.unified_diff || '(no diff)') + '</pre>'
        );
      } else if (btn.classList.contains('ci-approve-prop')) {
        var aid = btn.getAttribute('data-id');
        var who = window.prompt('Approve this change proposal — enter your user identity:', 'operator');
        if (!who) return;
        var appr = await api('/api/code/proposals/' + encodeURIComponent(aid) + '/approve', {
          method: 'POST', body: JSON.stringify({ approved_by: who.trim() })
        });
        toast(appr.ok ? 'Proposal approved' : (appr.error || 'Approval failed'));
        await refreshProposals();
      } else if (btn.classList.contains('ci-apply-prop')) {
        var pid = btn.getAttribute('data-id');
        var runTests = window.confirm('Apply approved proposal? Click OK to run unittest suite after applying, or Cancel to abort.');
        if (!runTests) return;
        var applied = await api('/api/code/proposals/' + encodeURIComponent(pid) + '/apply', {
          method: 'POST', body: JSON.stringify({ run_tests: true })
        });
        toast(applied.ok ? (applied.rollback_offered ? 'Applied, tests FAILED — rollback offered!' : 'Applied & tests passed') : (applied.error || 'Apply failed'));
        await refreshProposals();
      } else if (btn.classList.contains('ci-rollback-prop')) {
        if (!window.confirm('Restore exact original file from backup?')) return;
        var rid = btn.getAttribute('data-id');
        var rb = await api('/api/code/proposals/' + encodeURIComponent(rid) + '/rollback', { method: 'POST', body: '{}' });
        toast(rb.ok ? 'Rolled back from backup' : (rb.error || 'Rollback failed'));
        await refreshProposals();
      }
    });

    renderProposals();
  });
})();
