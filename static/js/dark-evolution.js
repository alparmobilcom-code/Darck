/* ==========================================================================
   DARCK NEURAL CORE — Dark Evolution Live Dashboard (Phase 10)
   Read-only self-source scanning, findings, backup-first proposals, explicit
   approval, isolated sandbox tests, old/new comparison, deploy, rollback and
   persistent development history.
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', function () {
    if (!document.getElementById('deFindingsBody')) return;

    var initialEl = document.getElementById('deInitialData');
    var initial = {};
    try { initial = JSON.parse(initialEl ? initialEl.textContent : '{}'); } catch (e) { initial = {}; }

    var state = {
      status: initial.status || null,
      scanInfo: (initial.scan && initial.scan.scan) ? initial.scan.scan : null,
      findings: (initial.scan && initial.scan.findings) ? initial.scan.findings : [],
      proposals: initial.proposals || [],
      history: initial.history || [],
      reports: initial.reports || []
    };

    function esc(v) {
      return String(v == null ? '' : v)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
    }

    function toast(msg) {
      if (window.DNC && window.DNC.toast) window.DNC.toast(msg);
    }

    function fmtTime(iso) {
      if (!iso) return '—';
      var d = new Date(iso);
      return isNaN(d.getTime()) ? String(iso) : d.toLocaleString();
    }

    function fmtEvent(name) {
      return String(name || '').replace(/_/g, ' ').toUpperCase();
    }

    async function api(url, opts) {
      var options = Object.assign({ headers: { 'Content-Type': 'application/json' } }, opts || {});
      var resp = await fetch(url, options);
      var data = await resp.json().catch(function () { return { ok: false, error: 'Invalid JSON response' }; });
      if (!resp.ok && data.ok === undefined) data.ok = false;
      if (!resp.ok && !data.error) data.error = 'Request failed (HTTP ' + resp.status + ')';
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

    function closeDrawer() {
      var drawer = document.getElementById('detailDrawer');
      if (drawer) drawer.classList.remove('open');
    }

    // ------------------------------------------------------------------
    // Rendering
    // ------------------------------------------------------------------

    function severityTag(sev) {
      var cls = sev === 'error' ? 'tag-danger' : (sev === 'warning' ? 'tag-warn' : 'tag-info');
      return '<span class="tag ' + cls + '">' + esc(String(sev || 'info').toUpperCase()) + '</span>';
    }

    function categoryTag(cat) {
      var cls = cat === 'bug' ? 'tag-danger' : (cat === 'performance' ? 'tag-info' : 'tag-demo');
      return '<span class="tag ' + cls + '">' + esc(String(cat || '').toUpperCase()) + '</span>';
    }

    function statusTag(status) {
      var cls = 'tag-info';
      if (status === 'tests_passed' || status === 'deployed') cls = 'tag-ok';
      else if (status === 'pending' || status === 'approved' || status === 'tests_failed') cls = 'tag-warn';
      else if (status === 'rejected' || status === 'rolled_back') cls = 'tag-demo';
      return '<span class="tag ' + cls + '">' + esc(String(status || '').toUpperCase().replace(/_/g, ' ')) + '</span>';
    }

    function renderScanMeta() {
      var meta = document.getElementById('deScanMeta');
      if (!meta) return;
      if (!state.scanInfo || !state.scanInfo.summary) {
        meta.textContent = 'No scan recorded yet. Click "Scan Own Source" to analyze the project read-only.';
        return;
      }
      var s = state.scanInfo.summary || {};
      meta.textContent = 'Scan #' + state.scanInfo.scan_id + ' · ' + (s.files_scanned || 0) + ' files · ' +
        (s.total_lines || 0) + ' lines · ' + (s.generated_at || state.scanInfo.created_at || '') +
        ' · by ' + (state.scanInfo.actor || 'operator');
    }

    function findingMatches(f, q, cat, sev, patch) {
      if (cat && f.category !== cat) return false;
      if (sev && f.severity !== sev) return false;
      var isAuto = !!(f.auto_patchable && !(f.evidence && f.evidence.protected));
      if (patch === 'yes' && !isAuto) return false;
      if (patch === 'no' && isAuto) return false;
      if (q) {
        var hay = [f.file_path, f.code, f.message, f.suggestion].join(' ').toLowerCase();
        if (hay.indexOf(q) < 0) return false;
      }
      return true;
    }

    function renderFindings() {
      var body = document.getElementById('deFindingsBody');
      if (!body) return;
      var q = String((document.getElementById('deFindingSearch') || {}).value || '').trim().toLowerCase();
      var cat = (document.getElementById('deFindingCategory') || {}).value || '';
      var sev = (document.getElementById('deFindingSeverity') || {}).value || '';
      var patch = (document.getElementById('deFindingPatchable') || {}).value || '';
      var list = state.findings.filter(function (f) { return findingMatches(f, q, cat, sev, patch); });
      var scanId = state.scanInfo ? state.scanInfo.scan_id : 0;
      body.innerHTML = list.slice(0, 300).map(function (f) {
        var isAuto = !!(f.auto_patchable && !(f.evidence && f.evidence.protected));
        var protectedTag = (f.evidence && f.evidence.protected) ? ' <span class="tag tag-demo" title="Protected path: never auto-modified">PROTECTED</span>' : '';
        return '<tr>' +
          '<td>' + severityTag(f.severity) + '</td>' +
          '<td>' + categoryTag(f.category) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + esc(f.code) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + esc(f.file_path) + ':' + esc(f.line) + '</td>' +
          '<td>' + esc(f.message) + '</td>' +
          '<td>' + (isAuto ? '<span class="tag tag-ok">AUTO</span>' : '<span class="tag tag-demo">ADVISORY</span>') + protectedTag + '</td>' +
          '<td><div style="display:flex;gap:0.25rem;flex-wrap:wrap;">' +
          '<button type="button" class="btn btn-sm btn-ghost de-view-finding" data-fingerprint="' + esc(f.fingerprint) + '">Inspect</button>' +
          (isAuto
            ? '<button type="button" class="btn btn-sm btn-primary de-propose-finding" data-scan-id="' + esc(scanId) + '" data-fingerprint="' + esc(f.fingerprint) + '">Generate Patch</button>'
            : '') +
          '</div></td></tr>';
      }).join('');
      var empty = document.getElementById('deFindingsEmpty');
      if (empty) empty.classList.toggle('hidden', list.length > 0);
    }

    function proposalTests(p) {
      if (p.test_passed === null || p.test_passed === undefined) return '—';
      if (p.test_passed) {
        var base = p.baseline_passed === false ? ' <span class="tag tag-demo">BASELINE FAIL</span>' : '';
        return '<span class="tag tag-ok">PASS</span>' + base;
      }
      return '<span class="tag tag-warn">FAIL · BLOCKED</span>';
    }

    function renderProposals() {
      var body = document.getElementById('deProposalsBody');
      if (!body) return;
      body.innerHTML = state.proposals.map(function (p) {
        var id = esc(p.proposal_id);
        var actions = '<button type="button" class="btn btn-sm btn-ghost de-view-prop" data-id="' + id + '">View</button>';
        if (p.status === 'pending') {
          actions += '<button type="button" class="btn btn-sm de-approve-prop" data-id="' + id + '">Approve</button>';
        }
        if (p.status === 'approved' || p.status === 'tests_failed') {
          actions += '<button type="button" class="btn btn-sm btn-primary de-test-prop" data-id="' + id + '">Run Isolated Tests</button>';
        }
        if (p.status === 'tests_passed') {
          actions += '<button type="button" class="btn btn-sm btn-primary de-deploy-prop" data-id="' + id + '">Deploy</button>';
        }
        if (p.status === 'deployed') {
          actions += '<button type="button" class="btn btn-sm btn-ghost de-rollback-prop" data-id="' + id + '">Rollback</button>';
        }
        if (['pending', 'approved', 'tests_failed', 'tests_passed'].indexOf(p.status) >= 0) {
          actions += '<button type="button" class="btn btn-sm btn-ghost de-reject-prop" data-id="' + id + '">Reject</button>';
        }
        actions += '<button type="button" class="btn btn-sm btn-ghost de-report-prop" data-id="' + id + '">Report</button>';
        return '<tr>' +
          '<td class="mono" style="color:var(--accent-300);">P-' + id + '</td>' +
          '<td class="mono" style="font-size:0.7rem;">' + esc(p.file_path) + '</td>' +
          '<td>' + categoryTag(p.category) + ' <span class="mono" style="font-size:0.65rem;">' + esc(p.patch_kind || '') + '</span></td>' +
          '<td>' + statusTag(p.status) + '</td>' +
          '<td>' + proposalTests(p) + '</td>' +
          '<td><div style="display:flex;gap:0.25rem;flex-wrap:wrap;">' + actions + '</div></td></tr>';
      }).join('');
      var empty = document.getElementById('deProposalsEmpty');
      if (empty) empty.classList.toggle('hidden', state.proposals.length > 0);
    }

    function historyDotClass(eventType) {
      var et = String(eventType || '');
      if (['proposal_deployed', 'proposal_rolled_back', 'tests_passed', 'proposal_approved', 'scan_completed', 'comparison_generated'].indexOf(et) >= 0) return 'ok';
      if (et.indexOf('fail') >= 0 || et.indexOf('reject') >= 0 || et.indexOf('blocked') >= 0) return 'warn';
      return 'info';
    }

    function renderHistory() {
      var wrap = document.getElementById('deHistoryTimeline');
      if (!wrap) return;
      wrap.innerHTML = state.history.map(function (h) {
        var dot = historyDotClass(h.event_type);
        var badge = h.proposal_id ? ' <span class="tag tag-info">P-' + esc(h.proposal_id) + '</span>' : '';
        return '<div class="timeline-item">' +
          '<span class="timeline-dot ' + dot + '"></span>' +
          '<div><div class="timeline-title">' + esc(fmtEvent(h.event_type)) + badge + '</div>' +
          '<div class="timeline-sub">' + esc(h.summary) + '</div>' +
          '<div class="panel-meta">' + esc(h.actor || 'operator') + ' · ' + esc(fmtTime(h.created_at)) + '</div></div>' +
          '</div>';
      }).join('');
      var empty = document.getElementById('deHistoryEmpty');
      if (empty) empty.classList.toggle('hidden', state.history.length > 0);
    }

    function renderReports() {
      var body = document.getElementById('deReportsBody');
      if (!body) return;
      body.innerHTML = state.reports.map(function (r) {
        var prop = r.proposal_id ? ' <span class="mono" style="font-size:0.65rem;">P-' + esc(r.proposal_id) + '</span>' : '';
        return '<tr>' +
          '<td><span class="tag tag-info">' + esc(fmtEvent(r.event_type)) + '</span>' + prop + '</td>' +
          '<td>' + esc(r.summary) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + esc(r.actor || 'operator') + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + esc(fmtTime(r.created_at)) + '</td></tr>';
      }).join('');
      var empty = document.getElementById('deReportsEmpty');
      if (empty) empty.classList.toggle('hidden', state.reports.length > 0);
    }

    function updateStatCards(status) {
      if (!status || !status.stats) return;
      var cards = document.querySelectorAll('#mainContent > section.grid.grid-4 .stat-card');
      if (!cards || cards.length < 4) return;
      var st = status.stats;
      var latest = status.latest_scan ? status.latest_scan.summary : {};
      var fcat = latest.by_category || {};
      var hasScan = !!status.latest_scan;
      var runCount = st.test_runs || 0;
      var values = [
        { value: st.findings_latest_total || 0, foot: 'bugs ' + (fcat.bug || 0) + ' · performance ' + (fcat.performance || 0) + ' · architecture ' + (fcat.architecture || 0), tag: hasScan ? 'LIVE' : 'SCAN NEEDED', cls: hasScan ? 'tag-info' : 'tag-warn' },
        { value: st.findings_latest_auto_patchable || 0, foot: (latest.protected_findings || 0) + ' protected · advisory only', tag: 'READY', cls: st.findings_latest_auto_patchable ? 'tag-ok' : 'tag-demo' },
        { value: st.proposals_total || 0, foot: (st.pending_proposals || 0) + ' pending · ' + (st.passed_proposals || 0) + ' tests passed · ' + (st.deployed_proposals || 0) + ' deployed', tag: 'GATED', cls: st.pending_proposals ? 'tag-warn' : 'tag-info' },
        { value: st.history_entries || 0, foot: runCount + ' isolated test run' + (runCount === 1 ? '' : 's') + ' · ' + (st.rollbacks || 0) + ' rollbacks', tag: 'AUDIT', cls: 'tag-info' }
      ];
      for (var i = 0; i < 4; i++) {
        var valueEl = cards[i].querySelector('.stat-value');
        var footEl = cards[i].querySelector('.stat-foot span');
        var tagEl = cards[i].querySelector('.stat-foot .tag');
        if (valueEl) valueEl.textContent = String(values[i].value);
        if (footEl) footEl.textContent = values[i].foot;
        if (tagEl) {
          tagEl.textContent = values[i].tag;
          tagEl.className = 'tag ' + values[i].cls;
        }
      }
    }

    // ------------------------------------------------------------------
    // Drawer HTML helpers
    // ------------------------------------------------------------------

    function findingHtml(f) {
      var ev = f.evidence || {};
      var isAuto = !!(f.auto_patchable && !ev.protected);
      return '<div class="kv-detail-meta">' +
        '<div><span class="mono">SEVERITY</span> ' + severityTag(f.severity) + '</div>' +
        '<div><span class="mono">CATEGORY</span> ' + categoryTag(f.category) + '</div>' +
        '<div><span class="mono">CODE</span> ' + esc(f.code) + '</div>' +
        '<div><span class="mono">LOCATION</span> ' + esc(f.file_path) + ':' + esc(f.line) + '</div>' +
        '<div><span class="mono">AUTO-PATCH</span> ' + (isAuto ? 'AVAILABLE (' + esc(f.patch_kind) + ')' : 'ADVISORY ONLY') + '</div>' +
        '</div>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Issue</h3><p>' + esc(f.message) + '</p>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Explanation</h3><p class="panel-meta">' + esc(f.explanation) + '</p>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Suggestion</h3><p class="panel-meta">' + esc(f.suggestion) + '</p>' +
        (ev.protected ? '<div class="kv-warning" style="margin-top:0.8rem;">' + esc(ev.protection_reason || 'Protected path: automatic patching is disabled.') + '</div>' : '') +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Evidence</h3>' +
        '<pre class="code-pre" style="white-space:pre-wrap;max-height:220px;overflow:auto;">' + esc(JSON.stringify(ev, null, 2)) + '</pre>';
    }

    function compRow(label, oldVal, newVal, delta) {
      return '<tr><td>' + esc(label) + '</td><td class="mono">' + esc(oldVal) + '</td><td class="mono">' + esc(newVal) + '</td><td class="mono">' + esc(delta) + '</td></tr>';
    }

    function comparisonHtml(c) {
      if (!c) return '<p class="panel-meta">No comparison generated yet.</p>';
      var o = c.old || {};
      var n = c.new || {};
      var d = c.delta || {};
      var t = c.tests || {};
      function deltaOf(key) {
        var ov = Number(o[key] || 0);
        var nv = Number(n[key] || 0);
        var diff = nv - ov;
        return (diff > 0 ? '+' : '') + diff;
      }
      var rows = [];
      rows.push(compRow('Lines', o.line_count, n.line_count, (d.lines > 0 ? '+' : '') + (d.lines || 0)));
      rows.push(compRow('Non-empty lines', o.non_empty_lines, n.non_empty_lines, deltaOf('non_empty_lines')));
      rows.push(compRow('Complexity score', o.complexity_score, n.complexity_score, (d.complexity > 0 ? '+' : '') + (d.complexity || 0)));
      rows.push(compRow('Syntax OK', o.syntax_ok ? 'yes' : 'no', n.syntax_ok ? 'yes' : 'no', (o.syntax_ok === n.syntax_ok) ? '=' : 'changed'));
      rows.push(compRow('Static issues', o.issues_total, n.issues_total, deltaOf('issues_total')));
      rows.push(compRow('Errors', (o.issue_counts || {}).error || 0, (n.issue_counts || {}).error || 0, (d.errors > 0 ? '+' : '') + (d.errors || 0)));
      rows.push(compRow('Warnings', (o.issue_counts || {}).warning || 0, (n.issue_counts || {}).warning || 0, (d.warnings > 0 ? '+' : '') + (d.warnings || 0)));
      if (o.function_count !== undefined || n.function_count !== undefined) {
        rows.push(compRow('Top-level functions', o.function_count || 0, n.function_count || 0, deltaOf('function_count')));
        rows.push(compRow('Top-level classes', o.class_count || 0, n.class_count || 0, deltaOf('class_count')));
        rows.push(compRow('Imports', o.import_count || 0, n.import_count || 0, deltaOf('import_count')));
        rows.push(compRow('Documented definitions', o.documented_definitions || 0, n.documented_definitions || 0, deltaOf('documented_definitions')));
      }
      var testsHtml = '<div class="kv-detail-meta">' +
        '<div><span class="mono">BASELINE</span> ' + (t.baseline_passed === null || t.baseline_passed === undefined ? 'not run' : (t.baseline_passed ? '<span class="tag tag-ok">PASS</span>' : '<span class="tag tag-warn">FAIL</span>')) + '</div>' +
        '<div><span class="mono">CANDIDATE</span> ' + (t.candidate_passed === null || t.candidate_passed === undefined ? 'not run' : (t.candidate_passed ? '<span class="tag tag-ok">PASS</span>' : '<span class="tag tag-warn">FAIL</span>')) + '</div>' +
        '<div><span class="mono">RUN</span> ' + (t.run_id ? '#' + esc(t.run_id) : '—') + '</div>' +
        '</div>';
      var diff = c.diff || {};
      var symbols = '';
      if ((d.public_symbols_added || []).length || (d.public_symbols_removed || []).length) {
        symbols = '<div class="kv-warning" style="margin-top:0.5rem;">Public symbols added: ' + esc((d.public_symbols_added || []).join(', ') || 'none') +
          ' · removed: ' + esc((d.public_symbols_removed || []).join(', ') || 'none') + '</div>';
      }
      return '<h3 class="panel-title">Old vs. New Implementation</h3>' +
        '<p class="panel-meta">Diff: +' + esc(diff.additions || 0) + ' / -' + esc(diff.deletions || 0) + ' lines across ' + esc(diff.hunks || 0) + ' hunks.</p>' +
        '<div class="table-wrap"><table class="data-table"><thead><tr><th>Metric</th><th>Old</th><th>New</th><th>Delta</th></tr></thead><tbody>' + rows.join('') + '</tbody></table></div>' +
        testsHtml + symbols +
        '<div class="kv-policy-note" style="margin-top:0.7rem;"><span>' + esc(c.conclusion || '') + '</span></div>';
    }

    function testRunsHtml(runs) {
      if (!runs || !runs.length) return '<p class="panel-meta">No isolated test runs recorded yet.</p>';
      return runs.map(function (r) {
        var verdict = r.candidate_passed ? '<span class="tag tag-ok">CANDIDATE PASS</span>' : '<span class="tag tag-warn">CANDIDATE FAIL</span>';
        var base = r.baseline_passed ? '<span class="tag tag-info">BASELINE PASS</span>' : '<span class="tag tag-demo">BASELINE FAIL</span>';
        return '<details style="margin-bottom:0.6rem;">' +
          '<summary>Run #' + esc(r.run_id) + ' — ' + verdict + ' ' + base +
          ' · exit ' + esc(r.exit_code === null || r.exit_code === undefined ? '—' : r.exit_code) +
          ' · ' + esc(r.duration_ms) + ' ms · ' + esc(fmtTime(r.created_at)) + '</summary>' +
          '<div class="panel-meta">Sandbox: ' + esc(r.workspace_path || '—') + ' · test file: ' + esc(r.test_file || '—') + ' · timed out: ' + (r.timed_out ? 'yes' : 'no') + '</div>' +
          '<pre class="code-pre" style="white-space:pre-wrap;max-height:280px;overflow:auto;margin-top:0.4rem;">' + esc(r.output_excerpt || '(no output)') + '</pre>' +
          '</details>';
      }).join('');
    }

    function gatesHtml(gates) {
      if (!gates) return '';
      var labels = {
        backup_present: 'Backup present',
        backup_verified: 'Backup checksum verified',
        explanation_present: 'Explanation present',
        diff_present: 'Unified diff present',
        explicit_approval: 'Explicit user approval',
        isolated_tests_passed: 'Isolated tests passed',
        comparison_generated: 'Old/new comparison generated',
        deployment_ready: 'Deployment ready',
        deployed: 'Deployed',
        rollback_available: 'Rollback available'
      };
      var items = Object.keys(labels).map(function (k) {
        var ok = !!gates[k];
        return '<div><span class="mono">' + esc(labels[k].toUpperCase()) + '</span> <span class="tag ' + (ok ? 'tag-ok' : 'tag-warn') + '">' + (ok ? 'YES' : 'NO') + '</span></div>';
      });
      return '<div class="kv-detail-meta">' + items.join('') + '</div>';
    }

    function proposalDetailHtml(p) {
      var backupTag = p.backup_verified ? '<span class="tag tag-ok">VERIFIED</span>' : (p.backup_exists ? '<span class="tag tag-warn">CHECKSUM MISMATCH</span>' : '<span class="tag tag-warn">MISSING</span>');
      var testCode = p.test_code
        ? '<details style="margin-top:0.8rem;"><summary>Generated isolated test code</summary><pre class="code-pre" style="white-space:pre-wrap;max-height:320px;overflow:auto;margin-top:0.4rem;">' + esc(p.test_code) + '</pre></details>'
        : '';
      return '<div class="kv-detail-meta">' +
        '<div><span class="mono">STATUS</span> ' + statusTag(p.status) + '</div>' +
        '<div><span class="mono">FILE</span> ' + esc(p.file_path) + '</div>' +
        '<div><span class="mono">CATEGORY</span> ' + esc(p.category) + ' · ' + esc(p.patch_kind) + '</div>' +
        '<div><span class="mono">CREATED</span> ' + esc(p.created_by) + ' · ' + esc(fmtTime(p.created_at)) + '</div>' +
        '<div><span class="mono">APPROVED</span> ' + (p.approved_by ? esc(p.approved_by) + ' · ' + esc(fmtTime(p.approved_at)) : 'not yet') + '</div>' +
        '<div><span class="mono">TESTS</span> ' + (p.test_passed === null || p.test_passed === undefined ? 'not run' : (p.test_passed ? 'PASSED' : 'FAILED')) + '</div>' +
        '<div><span class="mono">DEPLOYED</span> ' + (p.deployed_by ? esc(p.deployed_by) + ' · ' + esc(fmtTime(p.deployed_at)) : 'not yet') + '</div>' +
        '<div><span class="mono">BACKUP</span> ' + backupTag + ' <span class="mono" style="font-size:0.65rem;">' + esc(p.backup_path || '—') + '</span></div>' +
        '</div>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Explanation</h3>' +
        '<pre class="code-pre" style="white-space:pre-wrap;margin:0;">' + esc(p.explanation || '—') + '</pre>' +
        (p.rationale ? '<h3 class="panel-title" style="margin-top:0.9rem;">Rationale</h3><p class="panel-meta">' + esc(p.rationale) + '</p>' : '') +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Proposed Unified Diff</h3>' +
        '<pre class="code-pre" style="white-space:pre-wrap;max-height:320px;overflow:auto;">' + esc(p.unified_diff || '(no diff)') + '</pre>' +
        testCode +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Old vs. New Comparison</h3>' +
        comparisonHtml(p.comparison) +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Isolated Test Runs</h3>' +
        testRunsHtml(p.test_runs) +
        ((p.deployments && p.deployments.length)
          ? '<h3 class="panel-title" style="margin-top:0.9rem;">Deployments &amp; Rollbacks</h3>' +
            '<ul class="kv-detail-list">' + p.deployments.map(function (d) {
              return '<li><span class="tag ' + (d.action === 'rollback' ? 'tag-warn' : 'tag-ok') + '">' + esc(String(d.action).toUpperCase()) + '</span> ' +
                esc(d.actor) + ' · ' + esc(fmtTime(d.created_at)) + '<div class="panel-meta">' + esc(d.note || '') + '</div></li>';
            }).join('') + '</ul>'
          : '');
    }

    function reportHtml(report) {
      var p = report.proposal || {};
      var backup = report.backup || {};
      var deployments = report.deployments || [];
      return gatesHtml(report.gates) +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Change Summary</h3>' +
        '<p><strong>P-' + esc(p.proposal_id) + '</strong> · ' + esc(p.file_path) + ' ' + statusTag(p.status) + '</p>' +
        '<pre class="code-pre" style="white-space:pre-wrap;margin:0;">' + esc(p.explanation || '—') + '</pre>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Backup</h3>' +
        '<p class="mono" style="font-size:0.7rem;">' + esc(backup.path || '—') + ' · verified: ' + (backup.verified ? 'yes' : 'no') + '</p>' +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Old vs. New Comparison</h3>' +
        comparisonHtml(report.comparison) +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Isolated Test Runs</h3>' +
        testRunsHtml(report.test_runs) +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Deployments &amp; Rollbacks</h3>' +
        (deployments.length
          ? '<ul class="kv-detail-list">' + deployments.map(function (d) {
              return '<li><span class="tag ' + (d.action === 'rollback' ? 'tag-warn' : 'tag-ok') + '">' + esc(String(d.action).toUpperCase()) + '</span> ' +
                esc(d.actor) + ' · ' + esc(fmtTime(d.created_at)) + ' · before ' + esc(String(d.before_sha256 || '').slice(0, 10)) + ' → after ' + esc(String(d.after_sha256 || '').slice(0, 10)) +
                '<div class="panel-meta">' + esc(d.note || '') + '</div></li>';
            }).join('') + '</ul>'
          : '<p class="panel-meta">Not deployed yet.</p>') +
        '<h3 class="panel-title" style="margin-top:0.9rem;">Change Report History</h3>' +
        '<ul class="kv-detail-list">' + (report.reports || []).map(function (r) {
          return '<li><span class="mono" style="font-size:0.65rem;">' + esc(fmtTime(r.created_at)) + '</span> <strong>' + esc(fmtEvent(r.event_type)) + '</strong> — ' + esc(r.summary) + '</li>';
        }).join('') + '</ul>';
    }

    // ------------------------------------------------------------------
    // Data refresh
    // ------------------------------------------------------------------

    async function refreshStatus() {
      var res = await api('/api/evolution/status');
      if (res.ok) {
        state.status = res;
        updateStatCards(res);
      }
    }

    async function refreshFindings() {
      var res = await api('/api/evolution/scan/latest');
      if (res.ok && res.scan) {
        state.scanInfo = res.scan;
        state.findings = res.findings || [];
        renderScanMeta();
        renderFindings();
      }
    }

    async function refreshProposals() {
      var res = await api('/api/evolution/proposals?limit=60');
      if (Array.isArray(res.items)) {
        state.proposals = res.items;
        renderProposals();
      }
    }

    async function refreshHistory() {
      var res = await api('/api/evolution/history?limit=60');
      if (Array.isArray(res.items)) {
        state.history = res.items;
        renderHistory();
      }
    }

    async function refreshReports() {
      var res = await api('/api/evolution/reports?limit=30');
      if (Array.isArray(res.items)) {
        state.reports = res.items;
        renderReports();
      }
    }

    async function refreshAll() {
      await Promise.all([refreshStatus(), refreshFindings(), refreshProposals(), refreshHistory(), refreshReports()]);
    }

    async function openProposalDrawer(id) {
      var res = await api('/api/evolution/proposals/' + encodeURIComponent(id));
      if (!res.ok) { toast(res.error || 'Could not load proposal'); return; }
      var p = res.proposal;
      openDrawerHtml('Dark Evolution · Change Proposal P-' + p.proposal_id, p.file_path, proposalDetailHtml(p));
    }

    async function openReportDrawer(id) {
      var res = await api('/api/evolution/proposals/' + encodeURIComponent(id) + '/report');
      if (!res.ok) { toast(res.error || 'Could not load change report'); return; }
      openDrawerHtml('Dark Evolution · Change Report P-' + id, (res.report.proposal || {}).file_path || ('Proposal #' + id), reportHtml(res.report));
    }

    // ------------------------------------------------------------------
    // Event wiring
    // ------------------------------------------------------------------

    ['deFindingSearch'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.addEventListener('input', renderFindings);
    });
    ['deFindingCategory', 'deFindingSeverity', 'deFindingPatchable'].forEach(function (id) {
      var el = document.getElementById(id);
      if (el) el.addEventListener('change', renderFindings);
    });

    var scanBtn = document.getElementById('deScanBtn');
    if (scanBtn) scanBtn.addEventListener('click', async function () {
      if (scanBtn.disabled) return;
      scanBtn.disabled = true;
      try {
        var res = await api('/api/evolution/scan', { method: 'POST', body: JSON.stringify({ actor: 'operator' }) });
        if (res.ok) {
          state.scanInfo = { scan_id: res.scan_id, summary: res.summary, actor: 'operator', created_at: (res.summary || {}).generated_at };
          state.findings = res.findings || [];
          renderScanMeta();
          renderFindings();
          toast('Scan #' + res.scan_id + ': ' + state.findings.length + ' findings (' + ((res.summary || {}).auto_patchable || 0) + ' auto-patchable) — read-only');
          await refreshAll();
        } else {
          toast(res.error || 'Scan failed');
        }
      } catch (err) {
        toast('Scan failed: ' + err.message);
      } finally {
        scanBtn.disabled = false;
      }
    });

    var refreshBtn = document.getElementById('deRefreshBtn');
    if (refreshBtn) refreshBtn.addEventListener('click', async function () {
      await refreshAll();
      toast('Dark Evolution state refreshed');
    });

    var refreshPropsBtn = document.getElementById('deRefreshProposalsBtn');
    if (refreshPropsBtn) refreshPropsBtn.addEventListener('click', async function () {
      await refreshProposals();
      await refreshStatus();
      toast('Proposals refreshed');
    });

    var snapBtn = document.getElementById('deSnapshotBtn');
    if (snapBtn) snapBtn.addEventListener('click', async function () {
      var res = await api('/api/evolution/snapshot', { method: 'POST', body: JSON.stringify({ actor: 'operator' }) });
      toast(res.ok ? 'Snapshot #' + res.snapshot_id + ' recorded in development history' : (res.error || 'Snapshot failed'));
      await refreshAll();
    });

    document.addEventListener('click', async function (e) {
      var btn = e.target.closest('button');
      if (!btn) return;

      try {
        if (btn.classList.contains('de-view-finding')) {
          var fp = btn.getAttribute('data-fingerprint');
          var f = state.findings.find(function (x) { return x.fingerprint === fp; });
          if (!f) return;
          openDrawerHtml('Dark Evolution · Finding', f.code + ' · ' + f.file_path + ':' + f.line, findingHtml(f));
          return;
        }

        if (btn.classList.contains('de-propose-finding')) {
          var scanId = btn.getAttribute('data-scan-id') || (state.scanInfo ? state.scanInfo.scan_id : 0);
          var fingerprint = btn.getAttribute('data-fingerprint');
          btn.disabled = true;
          var pRes = await api('/api/evolution/scan/' + encodeURIComponent(scanId) + '/findings/' + encodeURIComponent(fingerprint) + '/propose', {
            method: 'POST', body: JSON.stringify({ actor: 'operator' })
          });
          btn.disabled = false;
          if (pRes.ok) {
            var pid = pRes.proposal ? pRes.proposal.proposal_id : '?';
            toast(pRes.deduplicated ? 'Active proposal P-' + pid + ' already exists for this finding' : 'Proposal P-' + pid + ' created with backup, diff and tests — review before approving');
            await refreshAll();
            if (pRes.proposal && pRes.proposal.proposal_id) await openProposalDrawer(pRes.proposal.proposal_id);
          } else {
            toast(pRes.error || 'Could not generate proposal');
          }
          return;
        }

        if (btn.classList.contains('de-view-prop')) {
          await openProposalDrawer(btn.getAttribute('data-id'));
          return;
        }

        if (btn.classList.contains('de-approve-prop')) {
          var aId = Number(btn.getAttribute('data-id'));
          var aProp = state.proposals.find(function (p) { return p.proposal_id === aId; }) || {};
          var who = window.prompt('Explicitly approve proposal P-' + aId + ' (' + (aProp.file_path || '') + ')?\n\nApproval does NOT modify production; isolated tests run next.\nEnter your identity:', 'operator');
          if (!who || !who.trim()) return;
          var aRes = await api('/api/evolution/proposals/' + encodeURIComponent(aId) + '/approve', {
            method: 'POST', body: JSON.stringify({ approved_by: who.trim() })
          });
          toast(aRes.ok ? 'Proposal P-' + aId + ' approved by ' + who.trim() + ' — run isolated tests next' : (aRes.error || 'Approval failed'));
          await refreshAll();
          return;
        }

        if (btn.classList.contains('de-reject-prop')) {
          var rId = Number(btn.getAttribute('data-id'));
          var reason = window.prompt('Reject proposal P-' + rId + ' — optional reason:', '');
          if (reason === null) return;
          var rejectBy = window.prompt('Reject as (identity):', 'operator');
          if (!rejectBy || !rejectBy.trim()) return;
          var rRes = await api('/api/evolution/proposals/' + encodeURIComponent(rId) + '/reject', {
            method: 'POST', body: JSON.stringify({ actor: rejectBy.trim(), reason: reason })
          });
          toast(rRes.ok ? 'Proposal P-' + rId + ' rejected' : (rRes.error || 'Reject failed'));
          await refreshAll();
          return;
        }

        if (btn.classList.contains('de-test-prop')) {
          var tId = Number(btn.getAttribute('data-id'));
          var tProp = state.proposals.find(function (p) { return p.proposal_id === tId; }) || {};
          if (!window.confirm('Run isolated tests for proposal P-' + tId + ' in ephemeral sandbox copies?\n\nThe production file is NOT touched. Baseline and candidate versions are tested separately.')) return;
          var testActor = window.prompt('Run isolated tests as (identity):', tProp.approved_by || 'operator');
          if (!testActor || !testActor.trim()) return;
          btn.disabled = true;
          var tRes = await api('/api/evolution/proposals/' + encodeURIComponent(tId) + '/test', {
            method: 'POST', body: JSON.stringify({ actor: testActor.trim() })
          });
          btn.disabled = false;
          if (tRes.ok) {
            toast(tRes.passed ? 'Isolated tests PASSED for P-' + tId + ' — deployment is now available' : 'Isolated tests FAILED for P-' + tId + ' — deployment blocked');
          } else {
            toast(tRes.error || 'Isolated test run failed');
          }
          await refreshAll();
          if (tRes.ok) await openProposalDrawer(tId);
          return;
        }

        if (btn.classList.contains('de-compare-prop')) {
          var cId = Number(btn.getAttribute('data-id'));
          var cRes = await api('/api/evolution/proposals/' + encodeURIComponent(cId) + '/compare', {
            method: 'POST', body: JSON.stringify({ actor: 'operator' })
          });
          if (cRes.ok) {
            openDrawerHtml('Dark Evolution · Comparison P-' + cId, 'Old vs. New Implementation', comparisonHtml(cRes.comparison));
            await refreshProposals();
            await refreshHistory();
          } else {
            toast(cRes.error || 'Comparison failed');
          }
          return;
        }

        if (btn.classList.contains('de-deploy-prop')) {
          var dId = Number(btn.getAttribute('data-id'));
          var dProp = state.proposals.find(function (p) { return p.proposal_id === dId; }) || {};
          if (!window.confirm('DEPLOY proposal P-' + dId + ' to production file?\n\n' + (dProp.file_path || '') + '\n\nThis is the only step that modifies the real file. Approval and isolated tests already passed; a verified backup exists for rollback.\n\nContinue?')) return;
          var deployBy = window.prompt('Confirm deployment identity:', dProp.approved_by || 'operator');
          if (!deployBy || !deployBy.trim()) return;
          var dRes = await api('/api/evolution/proposals/' + encodeURIComponent(dId) + '/deploy', {
            method: 'POST', body: JSON.stringify({ deployed_by: deployBy.trim() })
          });
          toast(dRes.ok ? 'Proposal P-' + dId + ' deployed — rollback available from backup' : (dRes.error || 'Deployment failed'));
          await refreshAll();
          if (dRes.ok) await openProposalDrawer(dId);
          return;
        }

        if (btn.classList.contains('de-rollback-prop')) {
          var rbId = Number(btn.getAttribute('data-id'));
          if (!window.confirm('Rollback proposal P-' + rbId + '?\n\nThe exact original file content will be restored from the pre-deployment backup.')) return;
          var rbActor = window.prompt('Rollback as (identity):', 'operator');
          if (!rbActor || !rbActor.trim()) return;
          var rbRes = await api('/api/evolution/proposals/' + encodeURIComponent(rbId) + '/rollback', {
            method: 'POST', body: JSON.stringify({ actor: rbActor.trim() })
          });
          toast(rbRes.ok ? 'Proposal P-' + rbId + ' rolled back — exact original bytes restored' : (rbRes.error || 'Rollback failed'));
          await refreshAll();
          if (rbRes.ok) await openProposalDrawer(rbId);
          return;
        }

        if (btn.classList.contains('de-report-prop')) {
          await openReportDrawer(btn.getAttribute('data-id'));
          return;
        }
      } catch (err) {
        toast('Request failed: ' + (err && err.message ? err.message : 'unknown error'));
      }
    });

    renderScanMeta();
    renderFindings();
    renderProposals();
    renderHistory();
    renderReports();
  });
})();
