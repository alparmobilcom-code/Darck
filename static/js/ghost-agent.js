/* ==========================================================================
   DARCK NEURAL CORE — Ghost Agent UI controller (Phase 13)
   All server data is inserted as text; no innerHTML interpolation of untrusted
   strings without escaping. Actions are explicit and approval-gated server-side.
   ========================================================================== */

(function () {
  'use strict';

  let currentId = null;
  let pollTimer = null;

  function $(id) { return document.getElementById(id); }

  function esc(value) {
    return String(value === null || value === undefined ? '' : value)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;')
      .replace(/'/g, '&#039;');
  }

  function shortId(value, size = 14) {
    const text = String(value || '');
    return text.length > size ? text.slice(0, size) + '…' : text;
  }

  function toast(message, type) {
    const node = $('gaToast');
    if (!node) return;
    node.textContent = String(message || '');
    node.className = 'ga-toast show' + (type ? ' ' + type : '');
    clearTimeout(toast._timer);
    toast._timer = setTimeout(function () {
      node.className = 'ga-toast';
    }, 6500);
  }

  async function readResponse(response) {
    const text = await response.text();
    let data = null;
    try { data = JSON.parse(text); } catch (e) { data = null; }
    if (!response.ok || (data && data.ok === false)) {
      throw new Error((data && data.error) || ('HTTP ' + response.status));
    }
    return data || {};
  }

  async function api(path, options) {
    const opts = options || {};
    const headers = Object.assign({ Accept: 'application/json' }, opts.headers || {});
    if (opts.body && typeof opts.body === 'string' && !headers['Content-Type']) {
      headers['Content-Type'] = 'application/json';
    }
    const response = await fetch(path, Object.assign({}, opts, { headers: headers }));
    return readResponse(response);
  }

  async function apiForm(path, form) {
    const response = await fetch(path, { method: 'POST', body: form });
    return readResponse(response);
  }

  function statusTag(status) {
    const value = String(status || 'unknown');
    if (value === 'completed') return '<span class="tag tag-ok">COMPLETED</span>';
    if (value === 'running' || value === 'starting') return '<span class="tag tag-info">RUNNING</span>';
    if (value === 'waiting_approval') return '<span class="tag tag-warn">APPROVAL NEEDED</span>';
    if (value === 'failed') return '<span class="tag tag-danger">FAILED</span>';
    if (value === 'blocked') return '<span class="tag tag-danger">BLOCKED</span>';
    if (value === 'revoked') return '<span class="tag tag-danger">REVOKED</span>';
    if (value === 'stopped') return '<span class="tag tag-warn">STOPPED</span>';
    if (value === 'paused') return '<span class="tag tag-warn">PAUSED</span>';
    return '<span class="tag tag-info">' + esc(value.toUpperCase()) + '</span>';
  }

  function stepTag(status) {
    const value = String(status || 'pending');
    if (value === 'succeeded') return '<span class="tag tag-ok">OK</span>';
    if (value === 'running' || value === 'retrying') return '<span class="tag tag-info">' + esc(value.toUpperCase()) + '</span>';
    if (value === 'waiting_approval') return '<span class="tag tag-warn">APPROVAL</span>';
    if (value === 'failed') return '<span class="tag tag-danger">FAILED</span>';
    if (value === 'blocked') return '<span class="tag tag-danger">BLOCKED</span>';
    if (value === 'stopped') return '<span class="tag tag-warn">STOPPED</span>';
    return '<span class="tag">' + esc(value.toUpperCase()) + '</span>';
  }

  function approvalTag(status) {
    if (status === 'approved') return '<span class="tag tag-ok">APPROVED</span>';
    if (status === 'pending') return '<span class="tag tag-warn">PENDING</span>';
    if (status === 'rejected') return '<span class="tag tag-danger">REJECTED</span>';
    if (status === 'revoked') return '<span class="tag tag-danger">REVOKED</span>';
    return '<span class="tag">' + esc(String(status || '').toUpperCase()) + '</span>';
  }

  function changeTag(status) {
    if (status === 'applied') return '<span class="tag tag-ok">APPLIED</span>';
    if (status === 'rolled_back') return '<span class="tag tag-warn">ROLLED BACK</span>';
    if (status === 'rejected') return '<span class="tag tag-danger">REJECTED</span>';
    if (status === 'pending') return '<span class="tag tag-warn">PENDING</span>';
    return '<span class="tag">' + esc(String(status || '').toUpperCase()) + '</span>';
  }

  function formatTime(value) {
    if (!value) return '—';
    const text = String(value).replace('T', ' ').slice(0, 19);
    return text.replace('Z', ' UTC');
  }

  function resultSummary(step) {
    const result = step.result || {};
    const action = step.action;
    if (action === 'analyze_request') {
      return 'Intent: ' + (result.intent || '—') + ' · complexity: ' + (result.complexity || '—') +
        ' · confidence: ' + (result.confidence || '—') + ' · risk: ' + (result.risk_level || '—');
    }
    if (action === 'read_files') {
      let text = (result.file_count || 0) + ' file(s) read, ' + (result.total_chars || 0) + ' chars.';
      if (result.warnings && result.warnings.length) text += '\nWarnings: ' + result.warnings.join(' | ');
      return text;
    }
    if (action === 'analyze_files') {
      const analyses = result.analyses || [];
      const errors = analyses.filter(function (a) { return a.syntax_ok === false; }).length;
      return (result.analysis_count || 0) + ' file(s) analyzed; ' + errors + ' syntax error(s).' +
        (result.warnings && result.warnings.length ? '\nWarnings: ' + result.warnings.join(' | ') : '');
    }
    if (action === 'list_files') {
      return (result.file_count || 0) + ' file(s) in project scan; ' + (result.total_lines || 0) + ' lines.';
    }
    if (action === 'process_document') {
      return 'Document: ' + (result.filename || '—') + ' · doc_id: ' + (result.doc_id || '—') +
        ' · chars: ' + (result.char_count || 0) + ' · facts: ' + (result.fact_count || 0) +
        (result.duplicate ? ' (duplicate indexed)' : '');
    }
    if (action === 'web_research') {
      return 'Query: ' + (result.query || '—') + ' · sources: ' + (result.results_found || 0) +
        ' · history: ' + (result.history_status || '—');
    }
    if (action === 'propose_changes') {
      const changes = result.change_ids || [];
      let text = (changes.length + ' change(s) prepared.') + (result.approval_id ? '\nApproval: ' + result.approval_id : '');
      if (result.message) text += '\n' + result.message;
      return text;
    }
    if (action === 'apply_changes') {
      return (result.applied || []).length + ' change(s) applied: ' + (result.applied || []).join(', ');
    }
    if (action === 'run_command') {
      return 'Command: ' + JSON.stringify(result.command || result.requested_command || []) +
        '\nExit: ' + (result.exit_code === undefined ? '—' : result.exit_code) +
        '\n' + (result.output_excerpt || '');
    }
    if (action === 'synthesize') {
      return result.summary || '';
    }
    if (action === 'report') {
      return 'Final report generated.';
    }
    return '';
  }

  function renderSteps(steps) {
    const container = $('gaSteps');
    if (!container) return;
    if (!steps || !steps.length) {
      container.innerHTML = '<div class="ga-empty">No steps defined.</div>';
      return;
    }
    container.innerHTML = steps.map(function (step) {
      const summary = resultSummary(step);
      const error = step.error ? '<div class="ga-step-error">' + esc(step.error) + '</div>' : '';
      const approval = step.approval_id
        ? '<div class="ga-step-meta">Approval: ' + esc(step.approval_id) + '</div>' : '';
      const meta = 'Attempt ' + (step.attempts || 0) +
        (step.started_at ? ' · started ' + esc(formatTime(step.started_at)) : '') +
        (step.completed_at ? ' · finished ' + esc(formatTime(step.completed_at)) : '');
      return '<div class="ga-step ' + esc(step.status || 'pending') + '">' +
        '<div class="ga-step-head">' +
          '<span class="ga-step-title">' + esc(step.title || step.step_id) + '</span>' +
          stepTag(step.status) +
        '</div>' +
        '<div class="ga-step-action">' + esc(step.action) + ' · ' + esc(step.step_id) + '</div>' +
        '<div class="ga-step-body">' + esc(summary || step.description || '') + '</div>' +
        '<div class="ga-step-meta ga-mono" style="font-size:0.68rem;color:var(--text-muted);margin-top:0.35rem;">' + esc(meta) + '</div>' +
        approval + error +
      '</div>';
    }).join('');
  }

  function renderApprovals(approvals) {
    const container = $('gaApprovals');
    if (!container) return;
    if (!approvals || !approvals.length) {
      container.innerHTML = '<div class="ga-empty">No approval requests for this workflow.</div>';
      return;
    }
    container.innerHTML = approvals.map(function (approval) {
      const payload = approval.payload || {};
      let extras = '';
      if (payload.diffs && typeof payload.diffs === 'object') {
        extras += Object.keys(payload.diffs).map(function (path) {
          return '<pre class="ga-diff">' + esc('### ' + path + '\n' + payload.diffs[path]) + '</pre>';
        }).join('');
      } else if (payload.command) {
        extras += '<pre class="ga-diff">' + esc(JSON.stringify(payload.command, null, 2)) + '</pre>';
      } else if (payload.change_ids) {
        extras += '<div class="ga-step-body">Change IDs: ' + esc(payload.change_ids.join(', ')) + '</div>';
      }
      const actions = approval.status === 'pending'
        ? '<div class="ga-approval-actions">' +
            '<button class="btn btn-sm btn-primary" data-approval-action="approve" data-approval-id="' + esc(approval.approval_id) + '">Approve</button>' +
            '<button class="btn btn-sm" data-approval-action="reject" data-approval-id="' + esc(approval.approval_id) + '">Reject</button>' +
            '<button class="btn btn-sm btn-ghost" data-approval-action="revoke" data-approval-id="' + esc(approval.approval_id) + '">Revoke</button>' +
          '</div>'
        : '';
      return '<div class="ga-approval ' + esc(approval.status) + '">' +
        '<div class="ga-approval-head">' +
          '<strong>' + esc(approval.action) + '</strong>' + approvalTag(approval.status) +
        '</div>' +
        '<div class="ga-approval-target">' + esc(approval.target) + '</div>' +
        '<div class="ga-approval-rationale">' + esc(approval.rationale) + '</div>' +
        '<div class="ga-step-meta ga-mono" style="font-size:0.68rem;color:var(--text-muted);">' +
          esc(approval.approval_id) + ' · requested ' + esc(formatTime(approval.requested_at)) +
          (approval.decided_by ? ' · decided by ' + esc(approval.decided_by) + ' at ' + esc(formatTime(approval.decided_at)) : '') +
        '</div>' +
        extras + actions +
      '</div>';
    }).join('');
  }

  function renderChanges(changes) {
    const container = $('gaChanges');
    if (!container) return;
    if (!changes || !changes.length) {
      container.innerHTML = '<div class="ga-empty">No file changes were prepared.</div>';
      return;
    }
    container.innerHTML = changes.map(function (change) {
      const diff = change.unified_diff
        ? '<details style="margin-top:0.5rem;"><summary style="cursor:pointer;font-size:0.74rem;color:var(--text-muted);">Diff / details</summary>' +
          '<pre class="ga-diff">' + esc(change.unified_diff) + '</pre></details>'
        : '';
      return '<div class="ga-change">' +
        '<div class="ga-change-head">' +
          '<span class="ga-change-path">' + esc(change.operation.toUpperCase()) + ' · ' + esc(change.path) + '</span>' +
          changeTag(change.status) +
        '</div>' +
        '<div class="ga-change-meta">' +
          'ID ' + esc(change.change_id) + ' · backup: ' + esc(change.backup_path || 'n/a') +
          ' · trash: ' + esc(change.trash_path || 'n/a') +
          (change.error ? ' · error: ' + esc(change.error) : '') +
        '</div>' + diff +
      '</div>';
    }).join('');
  }

  function renderEvents(events) {
    const container = $('gaEvents');
    if (!container) return;
    if (!events || !events.length) {
      container.innerHTML = '<div class="ga-empty">No events yet.</div>';
      return;
    }
    container.innerHTML = events.map(function (event) {
      const details = event.details && Object.keys(event.details).length
        ? ' · ' + esc(JSON.stringify(event.details))
        : '';
      return '<div class="ga-event ' + esc(event.level || 'info') + '">' +
        '<span class="ga-event-time">' + esc(formatTime(event.created_at)) + '</span>' +
        '<span class="ga-event-event">' + esc(event.event) + '</span>' +
        '<span>' + esc(event.message || '') + details + '</span>' +
      '</div>';
    }).join('');
  }

  function renderDetailActions(workflow) {
    const container = $('gaDetailActions');
    if (!container) return;
    const status = workflow.status;
    let buttons = '';
    if (['ready', 'draft', 'paused', 'failed', 'stopped'].indexOf(status) !== -1) {
      buttons += '<button class="btn btn-sm btn-primary" data-detail-action="execute">Execute / Resume</button>';
    }
    if (status === 'running' || status === 'stopping') {
      buttons += '<button class="btn btn-sm" data-detail-action="stop">Stop</button>';
    }
    if (['running', 'waiting_approval', 'failed', 'stopped', 'blocked'].indexOf(status) !== -1) {
      buttons += '<button class="btn btn-sm" data-detail-action="revoke">Revoke</button>';
    }
    if (status === 'completed') {
      buttons += '<button class="btn btn-sm" data-detail-action="rollback">Rollback applied changes</button>';
    }
    container.innerHTML = buttons || '<span class="ga-step-meta">No actions available for this state.</span>';
  }

  function renderWorkflow(workflow) {
    currentId = workflow.workflow_id;
    const empty = $('gaDetailEmpty');
    const content = $('gaDetailContent');
    if (empty) empty.hidden = true;
    if (content) content.hidden = false;

    const classification = workflow.classification || {};
    const steps = workflow.steps || [];
    const changes = workflow.changes || [];
    const approvals = workflow.approvals || [];
    const applied = changes.filter(function (c) { return c.status === 'applied'; }).length;
    const pendingApprovals = approvals.filter(function (a) { return a.status === 'pending'; }).length;

    $('gaDetailTitle').textContent = workflow.request || workflow.workflow_id;
    $('gaDetailMeta').innerHTML =
      '<span>Status: ' + statusTag(workflow.status) + '</span>' +
      '<span>Intent: ' + esc(classification.intent || '—') + '</span>' +
      '<span>Complexity: ' + esc(classification.complexity || '—') + '</span>' +
      '<span>Confidence: ' + esc(String(classification.confidence || 0)) + '</span>' +
      '<span>Risk: ' + esc(classification.risk_level || '—') + '</span>' +
      '<span>Created: ' + esc(formatTime(workflow.created_at)) + '</span>' +
      '<span>Actor: ' + esc(workflow.actor || 'user') + '</span>' +
      (workflow.error ? '<span style="color:var(--status-danger)">Error: ' + esc(workflow.error) + '</span>' : '');

    $('gaDetailStats').innerHTML =
      '<span>Steps: ' + steps.length + '</span>' +
      '<span>Applied changes: ' + applied + '</span>' +
      '<span>Pending approvals: ' + pendingApprovals + '</span>' +
      '<span>Events: ' + ((workflow.events || []).length) + '</span>';

    renderDetailActions(workflow);
    renderSteps(steps);
    renderApprovals(approvals);
    renderChanges(changes);

    const report = workflow.final_report || '';
    $('gaReport').textContent = report || 'No final report yet. The workflow may still be running or waiting for approval.';

    const events = workflow.events || [];
    renderEvents(events);

    if (['running', 'stopping', 'waiting_approval', 'paused'].indexOf(workflow.status) !== -1) {
      startPolling();
    } else {
      stopPolling();
    }
  }

  function startPolling() {
    stopPolling();
    pollTimer = setInterval(function () {
      if (!currentId) return;
      api('/api/ghost/workflows/' + encodeURIComponent(currentId))
        .then(function (workflow) { renderWorkflow(workflow); })
        .catch(function (err) { /* keep polling; next tick may succeed */ });
    }, 2500);
  }

  function stopPolling() {
    if (pollTimer) clearInterval(pollTimer);
    pollTimer = null;
  }

  async function openWorkflow(workflowId) {
    try {
      const workflow = await api('/api/ghost/workflows/' + encodeURIComponent(workflowId));
      renderWorkflow(workflow);
      const panel = $('gaDetailPanel');
      if (panel) panel.scrollIntoView({ behavior: 'smooth', block: 'start' });
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function loadWorkflows(status) {
    try {
      const query = status ? '?status=' + encodeURIComponent(status) + '&limit=100' : '?limit=100';
      const data = await api('/api/ghost/workflows' + query);
      const items = data.items || [];
      const tbody = $('gaWorkflowBody');
      const empty = $('gaEmpty');
      if (!items.length) {
        tbody.innerHTML = '';
        if (empty) empty.hidden = false;
        return;
      }
      if (empty) empty.hidden = true;
      tbody.innerHTML = items.map(function (workflow) {
        const steps = workflow.steps || [];
        const changes = workflow.changes || [];
        const approvals = workflow.approvals || [];
        const done = (workflow.summary && workflow.summary.step_counts && workflow.summary.step_counts.succeeded) || 0;
        const total = steps.length;
        const pendingApprovals = (workflow.summary && workflow.summary.approval_counts && workflow.summary.approval_counts.pending) || 0;
        const applied = (workflow.summary && workflow.summary.change_counts && workflow.summary.change_counts.applied) || 0;
        const actions =
          '<button class="btn btn-sm" data-workflow-action="open" data-workflow-id="' + esc(workflow.workflow_id) + '">Open</button>' +
          (['ready', 'draft', 'paused', 'failed', 'stopped'].indexOf(workflow.status) !== -1
            ? '<button class="btn btn-sm btn-primary" data-workflow-action="execute" data-workflow-id="' + esc(workflow.workflow_id) + '">Execute</button>' : '') +
          (workflow.status === 'running' || workflow.status === 'stopping'
            ? '<button class="btn btn-sm" data-workflow-action="stop" data-workflow-id="' + esc(workflow.workflow_id) + '">Stop</button>' : '') +
          (['running', 'waiting_approval', 'failed', 'stopped', 'blocked'].indexOf(workflow.status) !== -1
            ? '<button class="btn btn-sm btn-ghost" data-workflow-action="revoke" data-workflow-id="' + esc(workflow.workflow_id) + '">Revoke</button>' : '') +
          (workflow.status === 'completed'
            ? '<button class="btn btn-sm btn-ghost" data-workflow-action="rollback" data-workflow-id="' + esc(workflow.workflow_id) + '">Rollback</button>' : '');
        return '<tr data-workflow-id="' + esc(workflow.workflow_id) + '">' +
          '<td><div class="ga-workflow-id">' + esc(shortId(workflow.workflow_id, 20)) + '</div>' +
            '<div class="panel-meta" style="max-width:340px;white-space:normal;">' + esc((workflow.request || '').slice(0, 240)) + '</div></td>' +
          '<td>' + statusTag(workflow.status) +
            '<div class="panel-meta" style="margin-top:0.3rem;">' + esc((workflow.classification || {}).intent || '—') + ' · ' + esc((workflow.classification || {}).complexity || '—') + '</div></td>' +
          '<td>' + done + '/' + total + ' steps' +
            (pendingApprovals ? '<div class="panel-meta">' + pendingApprovals + ' approval pending</div>' : '') +
            (applied ? '<div class="panel-meta">' + applied + ' change(s) applied</div>' : '') +
          '</td>' +
          '<td>' + esc(formatTime(workflow.created_at)) + '</td>' +
          '<td><div class="ga-actions">' + actions + '</div></td>' +
        '</tr>';
      }).join('');
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function refreshStatus() {
    try {
      const status = await api('/api/ghost/status');
      const stats = status.stats || {};
      const byStatus = stats.workflows_by_status || {};
      const active = (byStatus.running || 0) + (byStatus.stopping || 0) + (byStatus.waiting_approval || 0) + (byStatus.paused || 0);
      $('gaStatWorkflows').textContent = String(stats.workflows_total || 0);
      $('gaStatWorkflowsFoot').textContent = active + ' active · ' + (stats.workflows_by_status.completed || 0) + ' completed';
      $('gaStatApprovals').textContent = String(stats.pending_approvals || 0);
      const approvalCounts = stats.approvals_by_status || {};
      $('gaStatApprovalsFoot').textContent = (approvalCounts.approved || 0) + ' approved · ' + (approvalCounts.rejected || 0) + ' rejected';
      $('gaStatChanges').textContent = String(stats.applied_changes || 0);
      const changeCounts = stats.changes_by_status || {};
      $('gaStatChangesFoot').textContent = (changeCounts.pending || 0) + ' pending · ' + (changeCounts.rolled_back || 0) + ' rolled back';
      $('gaStatSafety').textContent = 'ON';
      $('gaStatSafetyFoot').textContent = 'Backups + trash + allowlisted commands';
      $('gaSafetyTag').className = 'tag tag-ok';
      $('gaSafetyTag').textContent = 'ENFORCED';
      const activeExecutions = (status.active_executions || []).length;
      $('gaStatActive').textContent = String(activeExecutions);
      $('gaStatActiveFoot').textContent = activeExecutions ? 'background execution in progress' : 'no active execution';
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function runWorkflowAction(workflowId, action) {
    try {
      let result;
      if (action === 'execute') {
        result = await api('/api/ghost/workflows/' + encodeURIComponent(workflowId) + '/execute', {
          method: 'POST', body: JSON.stringify({ actor: 'user' })
        });
      } else if (action === 'stop') {
        result = await api('/api/ghost/workflows/' + encodeURIComponent(workflowId) + '/stop', {
          method: 'POST', body: JSON.stringify({ actor: 'user' })
        });
      } else if (action === 'revoke') {
        if (!window.confirm('Revoke this workflow and its pending approvals? Applied changes are kept unless rollback is requested.')) return;
        result = await api('/api/ghost/workflows/' + encodeURIComponent(workflowId) + '/revoke', {
          method: 'POST', body: JSON.stringify({ actor: 'user', reason: 'Revoked from UI.' })
        });
      } else if (action === 'rollback') {
        if (!window.confirm('Roll back all applied changes in this workflow? Backups/trash journals are used.')) return;
        result = await api('/api/ghost/workflows/' + encodeURIComponent(workflowId) + '/rollback', {
          method: 'POST', body: JSON.stringify({ actor: 'user', reason: 'Rollback from UI.' })
        });
      } else {
        return;
      }
      toast(result.message || result.status || 'Action completed.', 'ok');
      if (workflowId) await openWorkflow(workflowId);
      refreshStatus();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function runApprovalAction(approvalId, action) {
    try {
      let result;
      if (action === 'approve') {
        result = await api('/api/ghost/approvals/' + encodeURIComponent(approvalId) + '/approve', {
          method: 'POST', body: JSON.stringify({ actor: 'user', comment: 'Approved from UI.' })
        });
      } else if (action === 'reject') {
        if (!window.confirm('Reject this approval? The workflow will be blocked.')) return;
        result = await api('/api/ghost/approvals/' + encodeURIComponent(approvalId) + '/reject', {
          method: 'POST', body: JSON.stringify({ actor: 'user', reason: 'Rejected from UI.' })
        });
      } else if (action === 'revoke') {
        if (!window.confirm('Revoke this pending approval?')) return;
        result = await api('/api/ghost/approvals/' + encodeURIComponent(approvalId) + '/revoke', {
          method: 'POST', body: JSON.stringify({ actor: 'user', reason: 'Revoked from UI.' })
        });
      } else {
        return;
      }
      toast(result.message || 'Approval action completed.', 'ok');
      if (currentId) await openWorkflow(currentId);
      refreshStatus();
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  async function createWorkflow(autoStart) {
    const request = ($('gaRequest') || {}).value?.trim() || '';
    if (!request) {
      toast('Please enter a task request.', 'error');
      return;
    }
    const filesValue = ($('gaFiles') || {}).value || '';
    const files = filesValue.split(',').map(function (item) { return item.trim(); }).filter(Boolean);
    const editsRaw = ($('gaEdits') || {}).value || '';
    let edits = [];
    if (editsRaw.trim()) {
      try {
        edits = JSON.parse(editsRaw);
        if (!Array.isArray(edits)) edits = [edits];
      } catch (err) {
        toast('Edits JSON is invalid: ' + err.message, 'error');
        return;
      }
    }
    const documentFile = ($('gaDocumentFile') && $('gaDocumentFile').files && $('gaDocumentFile').files[0]) || null;
    const payload = {
      request: request,
      files: files,
      query: ($('gaQuery') || {}).value?.trim() || null,
      document_path: ($('gaDocument') || {}).value?.trim() || null,
      edits: edits,
      run_tests: !!( $('gaRunTests') && $('gaRunTests').checked ),
      actor: 'user',
      auto_execute: !!autoStart
    };

    try {
      let result;
      if (documentFile) {
        const form = new FormData();
        form.append('request', payload.request);
        if (files.length) form.append('files', files.join(','));
        if (payload.query) form.append('query', payload.query);
        if (payload.document_path) form.append('document_path', payload.document_path);
        form.append('document', documentFile);
        form.append('edits', JSON.stringify(payload.edits));
        form.append('run_tests', payload.run_tests ? 'true' : 'false');
        form.append('actor', 'user');
        form.append('auto_execute', payload.auto_execute ? 'true' : 'false');
        result = await apiForm('/api/ghost/tasks', form);
      } else {
        result = await api('/api/ghost/tasks', {
          method: 'POST',
          body: JSON.stringify(payload)
        });
      }
      toast('Workflow created: ' + shortId(result.workflow_id, 20) + (payload.auto_execute ? ' (started)' : ''), 'ok');
      loadWorkflows();
      if (result.workflow_id) openWorkflow(result.workflow_id);
    } catch (err) {
      toast(err.message, 'error');
    }
  }

  document.addEventListener('click', function (event) {
    const workflowButton = event.target.closest('[data-workflow-action]');
    if (workflowButton) {
      const action = workflowButton.getAttribute('data-workflow-action');
      const id = workflowButton.getAttribute('data-workflow-id');
      if (action === 'open') openWorkflow(id);
      else runWorkflowAction(id, action);
      return;
    }
    const approvalButton = event.target.closest('[data-approval-action]');
    if (approvalButton) {
      runApprovalAction(
        approvalButton.getAttribute('data-approval-id'),
        approvalButton.getAttribute('data-approval-action')
      );
      return;
    }
    const detailButton = event.target.closest('[data-detail-action]');
    if (detailButton && currentId) {
      runWorkflowAction(currentId, detailButton.getAttribute('data-detail-action'));
    }
  });

  document.addEventListener('submit', function (event) {
    const form = event.target;
    if (form && form.id === 'gaTaskForm') {
      event.preventDefault();
      createWorkflow(false);
    }
  });

  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape') stopPolling();
  });

  document.addEventListener('DOMContentLoaded', function () {
    const refresh = $('gaRefresh');
    if (refresh) refresh.addEventListener('click', function () {
      loadWorkflows();
      refreshStatus();
      if (currentId) openWorkflow(currentId);
    });
    const create = $('gaCreate');
    if (create) create.addEventListener('click', function () { createWorkflow(false); });
    const createExecute = $('gaCreateExecute');
    if (createExecute) createExecute.addEventListener('click', function () { createWorkflow(true); });
    document.querySelectorAll('.js-ga-filter').forEach(function (chip) {
      chip.addEventListener('click', function () {
        document.querySelectorAll('.js-ga-filter').forEach(function (c) { c.classList.remove('active'); });
        chip.classList.add('active');
        loadWorkflows(chip.getAttribute('data-status') || '');
      });
    });
    loadWorkflows();
    refreshStatus();
  });
})();