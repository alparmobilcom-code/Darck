/* ==========================================================================
   DARCK NEURAL CORE — Simulation Engine Live Dashboard (Phase 14)
   Scenario modeling, outcome comparison, risk analysis, run lifecycle,
   reports, history review and Oracle Engine consultation.
   Hypothetical only — no external operations are executed.
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', function () {
    if (!document.getElementById('simScenariosBody')) return;

    var initialEl = document.getElementById('simInitialData');
    var initial = {};
    try { initial = JSON.parse(initialEl ? initialEl.textContent : '{}'); } catch (e) { initial = {}; }

    var state = {
      status: initial.status || null,
      scenarios: [],
      outcomes: [],
      runs: [],
      reports: [],
      compare: null,
      risk: null,
      activeScenarioId: null,
      activeRunId: null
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

    function statusTag(status) {
      var cls = 'tag-info';
      if (status === 'completed') cls = 'tag-ok';
      else if (status === 'running' || status === 'paused') cls = 'tag-warn';
      else if (status === 'stopped') cls = 'tag-demo';
      return '<span class="tag ' + cls + '">' + esc(String(status || '').toUpperCase().replace(/_/g, ' ')) + '</span>';
    }

    function outcomeTypeTag(o) {
      if (o.measured) return '<span class="tag tag-ok">MEASURED</span>';
      if (o.predicted) return '<span class="tag tag-info">PREDICTED</span>';
      return '<span class="tag tag-demo">UNKNOWN</span>';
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

    var closeDrawerBtn = document.getElementById('closeDrawerBtn');
    if (closeDrawerBtn) closeDrawerBtn.addEventListener('click', closeDrawer);

    // ------------------------------------------------------------------
    // Fetch
    // ------------------------------------------------------------------

    async function fetchStatus() {
      var data = await api('/api/simulation/status');
      if (!data.ok) return;
      var st = data.stats || {};
      var el = document.getElementById('simStatScenarios');
      if (el) el.textContent = st.scenarios || 0;
      var el2 = document.getElementById('simStatOutcomes');
      if (el2) el2.textContent = st.outcomes || 0;
      var el3 = document.getElementById('simStatRuns');
      if (el3) el3.textContent = st.runs || 0;
      var el4 = document.getElementById('simStatReports');
      if (el4) el4.textContent = st.reports || 0;
    }

    async function fetchScenarios() {
      var data = await api('/api/simulation/scenarios?limit=200');
      if (!data.ok) return;
      state.scenarios = data.items || [];
      renderScenarios();
      populateScenarioSelects();
    }

    async function fetchOutcomes(scenarioId) {
      var data = await api('/api/simulation/scenarios/' + encodeURIComponent(scenarioId) + '/outcomes');
      if (!data.ok) return;
      state.outcomes = data.items || [];
      renderOutcomes();
      if (state.compare) renderCompare();
      if (state.risk) renderRisk();
    }

    async function fetchCompare(scenarioId) {
      var data = await api('/api/simulation/scenarios/' + encodeURIComponent(scenarioId) + '/compare');
      if (!data.ok) return;
      state.compare = data;
      renderCompare();
    }

    async function fetchRisk(scenarioId) {
      var data = await api('/api/simulation/scenarios/' + encodeURIComponent(scenarioId) + '/risk');
      if (!data.ok) return;
      state.risk = data;
      renderRisk();
    }

    async function fetchRuns() {
      var params = state.activeScenarioId ? ('?scenario_id=' + encodeURIComponent(state.activeScenarioId)) : '';
      var data = await api('/api/simulation/runs' + params);
      if (!data.ok) return;
      state.runs = data.items || [];
      renderRuns();
      renderHistory();
    }

    async function fetchReports() {
      var params = state.activeScenarioId ? ('?scenario_id=' + encodeURIComponent(state.activeScenarioId)) : '';
      var data = await api('/api/simulation/reports' + params + '&limit=100');
      if (!data.ok) return;
      state.reports = data.items || [];
      renderReports();
    }

    // ------------------------------------------------------------------
    // Rendering
    // ------------------------------------------------------------------

    function renderScenarios() {
      var body = document.getElementById('simScenariosBody');
      if (!body) return;
      var q = String((document.getElementById('simScenarioFilter') || {}).value || '').trim().toLowerCase();
      var st = (document.getElementById('simScenarioStatusFilter') || {}).value || '';
      var list = state.scenarios.filter(function (s) {
        if (st && s.status !== st) return false;
        if (q) {
          var hay = [s.name, s.description, s.id].join(' ').toLowerCase();
          return hay.indexOf(q) >= 0;
        }
        return true;
      });
      body.innerHTML = list.map(function (s) {
        var conditions = JSON.stringify(s.conditions || {});
        var variables = JSON.stringify(s.variables || {});
        return '<tr>' +
          '<td class="mono" style="font-size:0.72rem;">' + esc(s.name) + '</td>' +
          '<td style="font-size:0.72rem; color:var(--text-muted);">' + esc(s.description) + '</td>' +
          '<td>' + statusTag(s.status) + '</td>' +
          '<td class="mono" style="font-size:0.65rem; max-width:140px; overflow:hidden; text-overflow:ellipsis;" title="' + esc(conditions) + '">' + esc(conditions) + '</td>' +
          '<td class="mono" style="font-size:0.65rem; max-width:140px; overflow:hidden; text-overflow:ellipsis;" title="' + esc(variables) + '">' + esc(variables) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + fmtTime(s.created_at) + '</td>' +
          '<td><div style="display:flex;gap:0.25rem;flex-wrap:wrap;">' +
          '<button type="button" class="btn btn-sm btn-ghost sim-view-scen" data-id="' + esc(s.id) + '">View</button>' +
          '<button type="button" class="btn btn-sm sim-sel-scen" data-id="' + esc(s.id) + '" data-name="' + esc(s.name) + '">Select</button>' +
          (s.status === 'draft' || s.status === 'stopped' || s.status === 'completed'
            ? '<button type="button" class="btn btn-sm btn-ghost sim-del-scen" data-id="' + esc(s.id) + '" data-name="' + esc(s.name) + '">Delete</button>'
            : '') +
          '</div></td></tr>';
      }).join('');
      var empty = document.getElementById('simScenariosEmpty');
      if (empty) empty.classList.toggle('hidden', list.length > 0);
    }

    function renderOutcomes() {
      var body = document.getElementById('simOutcomesBody');
      if (!body) return;
      body.innerHTML = state.outcomes.map(function (o) {
        var mv = o.measured_value == null ? '—' : o.measured_value.toFixed(4);
        return '<tr>' +
          '<td class="mono" style="font-size:0.72rem;">' + esc(o.label) + '</td>' +
          '<td>' + outcomeTypeTag(o) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + Number(o.probability || 0).toFixed(2) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + Number(o.impact || 0).toFixed(2) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + Number(o.risk || 0).toFixed(2) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + esc(mv) + '</td>' +
          '<td><div style="display:flex;gap:0.25rem;flex-wrap:wrap;">' +
          '<button type="button" class="btn btn-sm btn-ghost sim-meas-out" data-id="' + esc(o.id) + '" data-label="' + esc(o.label) + '">' + (o.measured ? 'Edit Measure' : 'Measure') + '</button>' +
          (o.measured ? '' : '<button type="button" class="btn btn-sm btn-ghost sim-del-out" data-id="' + esc(o.id) + '" data-label="' + esc(o.label) + '">Delete</button>') +
          '</div></td></tr>';
      }).join('');
      var empty = document.getElementById('simOutcomesEmpty');
      if (empty) empty.classList.toggle('hidden', state.outcomes.length > 0);
    }

    function renderCompare() {
      var meta = document.getElementById('simCompareMeta');
      var body = document.getElementById('simCompareBody');
      var best = document.getElementById('simCompareBest');
      var empty = document.getElementById('simCompareEmpty');
      if (!meta || !body || !best) return;
      if (!state.compare || !state.compare.ok) {
        meta.textContent = 'Select a scenario to compare outcomes.';
        body.innerHTML = '';
        best.textContent = '—';
        if (empty) empty.classList.remove('hidden');
        return;
      }
      meta.textContent = 'Comparing ' + state.compare.predicted_count + ' predicted · ' + state.compare.measured_count + ' measured outcomes · scenario ' + esc(state.compare.scenario_id);
      body.innerHTML = (state.compare.ranked || []).map(function (o) {
        var score = ((o.probability || 0) * (o.impact || 0) - (o.risk || 0)).toFixed(4);
        return '<tr>' +
          '<td class="mono" style="font-size:0.72rem;">' + esc(o.label) + '</td>' +
          '<td class="mono" style="font-size:0.72rem; color:var(--accent-300);">' + esc(score) + '</td>' +
          '<td>' + outcomeTypeTag(o) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + Number(o.probability || 0).toFixed(2) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + Number(o.impact || 0).toFixed(2) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + Number(o.risk || 0).toFixed(2) + '</td>' +
          '</tr>';
      }).join('');
      best.textContent = state.compare.best ? (state.compare.best.label + '  (score ' + ((state.compare.best.probability || 0) * (state.compare.best.impact || 0) - (state.compare.best.risk || 0)).toFixed(4) + ')') : '—';
      if (empty) empty.classList.toggle('hidden', (state.compare.ranked || []).length > 0);
    }

    function renderRisk() {
      var meta = document.getElementById('simRiskMeta');
      var agg = document.getElementById('simRiskAggregate');
      var body = document.getElementById('simRiskHighBody');
      var empty = document.getElementById('simRiskEmpty');
      if (!meta || !agg || !body) return;
      if (!state.risk || !state.risk.ok) {
        meta.textContent = 'Select a scenario to analyze risk.';
        agg.textContent = '—';
        body.innerHTML = '';
        if (empty) empty.classList.remove('hidden');
        return;
      }
      meta.textContent = state.risk.predicted_count + ' predicted · ' + state.risk.measured_count + ' measured · scenario ' + esc(state.risk.scenario_id);
      agg.textContent = (state.risk.aggregate_predicted_risk || 0).toFixed(4);
      body.innerHTML = (state.risk.high_risk_predicted || []).map(function (o) {
        return '<tr>' +
          '<td class="mono" style="font-size:0.72rem;">' + esc(o.label) + '</td>' +
          '<td class="mono" style="font-size:0.72rem; color:var(--accent-300);">' + Number(o.risk || 0).toFixed(2) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + Number(o.probability || 0).toFixed(2) + '</td>' +
          '<td class="mono" style="font-size:0.72rem;">' + Number(o.impact || 0).toFixed(2) + '</td>' +
          '</tr>';
      }).join('');
      if (empty) empty.classList.toggle('hidden', (state.risk.high_risk_predicted || []).length > 0);
    }

    function renderRuns() {
      var body = document.getElementById('simRunsBody');
      if (!body) return;
      body.innerHTML = state.runs.map(function (r) {
        return '<tr>' +
          '<td class="mono" style="font-size:0.7rem;">' + esc(r.id) + '</td>' +
          '<td class="mono" style="font-size:0.7rem;">' + esc(r.scenario_id) + '</td>' +
          '<td>' + statusTag(r.status) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + fmtTime(r.started_at) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + fmtTime(r.ended_at) + '</td>' +
          '</tr>';
      }).join('');
      var empty = document.getElementById('simRunsEmpty');
      if (empty) empty.classList.toggle('hidden', state.runs.length > 0);
    }

    function renderHistory() {
      var body = document.getElementById('simHistoryBody');
      if (!body) return;
      body.innerHTML = state.runs.map(function (r) {
        return '<tr>' +
          '<td class="mono" style="font-size:0.7rem;">' + esc(r.id) + '</td>' +
          '<td class="mono" style="font-size:0.7rem;">' + esc(r.scenario_id) + '</td>' +
          '<td>' + statusTag(r.status) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + fmtTime(r.started_at) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + fmtTime(r.ended_at) + '</td>' +
          '</tr>';
      }).join('');
      var empty = document.getElementById('simHistoryEmpty');
      if (empty) empty.classList.toggle('hidden', state.runs.length > 0);
    }

    function renderReports() {
      var body = document.getElementById('simReportsBody');
      if (!body) return;
      body.innerHTML = state.reports.map(function (r) {
        return '<tr>' +
          '<td class="mono" style="font-size:0.72rem;">' + esc(r.title) + '</td>' +
          '<td class="mono" style="font-size:0.7rem;">' + esc(r.report_type) + '</td>' +
          '<td class="mono" style="font-size:0.68rem;">' + fmtTime(r.generated_at) + '</td>' +
          '<td><div style="display:flex;gap:0.25rem;flex-wrap:wrap;">' +
          '<button type="button" class="btn btn-sm btn-ghost sim-view-report" data-id="' + esc(r.id) + '">View</button>' +
          '<button type="button" class="btn btn-sm btn-ghost sim-del-report" data-id="' + esc(r.id) + '" data-title="' + esc(r.title) + '">Delete</button>' +
          '</div></td></tr>';
      }).join('');
      var empty = document.getElementById('simReportsEmpty');
      if (empty) empty.classList.toggle('hidden', state.reports.length > 0);
    }

    function populateScenarioSelects() {
      var outSel = document.getElementById('simOutcomeScenarioSelect');
      var runSel = document.getElementById('simRunScenarioSelect');
      var opts = state.scenarios.map(function (s) {
        return '<option value="' + esc(s.id) + '">' + esc(s.name) + ' (' + esc(s.status) + ')</option>';
      }).join('');
      if (outSel) {
        outSel.disabled = state.scenarios.length === 0;
        outSel.innerHTML = '<option value="">Select a scenario</option>' + opts;
      }
      if (runSel) {
        runSel.disabled = state.scenarios.length === 0;
        runSel.innerHTML = '<option value="">Select a scenario</option>' + opts;
      }
    }

    function selectScenario(id) {
      state.activeScenarioId = id;
      var s = state.scenarios.find(function (x) { return x.id === id; });
      if (!s) return;
      document.getElementById('simOutcomeScenarioSelect').value = id;
      document.getElementById('simRunScenarioSelect').value = id;
      fetchOutcomes(id);
      fetchCompare(id);
      fetchRisk(id);
      fetchRuns();
      fetchReports();
    }

    // ------------------------------------------------------------------
    // Event handlers
    // ------------------------------------------------------------------

    var createForm = document.getElementById('simCreateScenarioForm');
    if (createForm) {
      createForm.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var name = document.getElementById('simScenarioName').value.trim();
        var desc = document.getElementById('simScenarioDesc').value.trim();
        var conditionsRaw = document.getElementById('simScenarioConditions') ? document.getElementById('simScenarioConditions').value.trim() : '{}';
        var variablesRaw = document.getElementById('simScenarioVariables') ? document.getElementById('simScenarioVariables').value.trim() : '{}';
        var conditions = {};
        var variables = {};
        try { conditions = conditionsRaw ? JSON.parse(conditionsRaw) : {}; } catch (e) { return toast('Invalid conditions JSON'); }
        try { variables = variablesRaw ? JSON.parse(variablesRaw) : {}; } catch (e) { return toast('Invalid variables JSON'); }
        api('/api/simulation/scenarios', {
          method: 'POST',
          body: JSON.stringify({ name: name, description: desc, conditions: conditions, variables: variables, actor: 'operator' })
        }).then(function (data) {
          if (!data.ok) { toast(data.error || 'Failed to create scenario'); return; }
          createForm.reset();
          fetchScenarios();
          toast('Scenario created');
        });
      });
    }

    var addOutcomeForm = document.getElementById('simAddOutcomeForm');
    if (addOutcomeForm) {
      addOutcomeForm.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var sid = document.getElementById('simOutcomeScenarioSelect').value;
        if (!sid) { toast('Select a scenario first.'); return; }
        var measured = document.getElementById('simOutcomeMeasured').checked;
        api('/api/simulation/scenarios/' + encodeURIComponent(sid) + '/outcomes', {
          method: 'POST',
          body: JSON.stringify({
            label: document.getElementById('simOutcomeLabel').value.trim(),
            probability: parseFloat(document.getElementById('simOutcomeProb').value || 0.5),
            impact: parseFloat(document.getElementById('simOutcomeImpact').value || 0.5),
            risk: parseFloat(document.getElementById('simOutcomeRisk').value || 0.5),
            predicted: !measured,
            actor: 'operator'
          })
        }).then(function (data) {
          if (!data.ok) { toast(data.error || 'Failed to add outcome'); return; }
          addOutcomeForm.reset();
          document.getElementById('simOutcomeMeasured').checked = false;
          fetchOutcomes(sid);
          toast('Outcome added');
        });
      });
    }

    var compareBtn = document.getElementById('simCompareRefreshBtn');
    if (compareBtn) {
      compareBtn.addEventListener('click', function () {
        if (state.activeScenarioId) fetchCompare(state.activeScenarioId);
      });
    }

    var riskBtn = document.getElementById('simRiskRefreshBtn');
    if (riskBtn) {
      riskBtn.addEventListener('click', function () {
        if (state.activeScenarioId) fetchRisk(state.activeScenarioId);
      });
    }

    var startRunBtn = document.getElementById('simStartRunBtn');
    if (startRunBtn) {
      startRunBtn.addEventListener('click', function () {
        var sid = document.getElementById('simRunScenarioSelect').value || state.activeScenarioId;
        if (!sid) { toast('Select a scenario first.'); return; }
        api('/api/simulation/runs', {
          method: 'POST',
          body: JSON.stringify({ scenario_id: sid, actor: 'operator' })
        }).then(function (data) {
          if (!data.ok) { toast(data.error || 'Failed to start run'); return; }
          state.activeRunId = data.run.id;
          fetchRuns();
          toast('Run started');
        });
      });
    }

    var pauseBtn = document.getElementById('simPauseRunBtn');
    if (pauseBtn) {
      pauseBtn.addEventListener('click', function () {
        if (!state.activeRunId) { toast('No active run.'); return; }
        api('/api/simulation/runs/' + encodeURIComponent(state.activeRunId), {
          method: 'POST',
          body: JSON.stringify({ action: 'pause', actor: 'operator' })
        }).then(function (data) {
          if (!data.ok) { toast(data.error || 'Failed to pause'); return; }
          fetchRuns();
        });
      });
    }

    var stopBtn = document.getElementById('simStopRunBtn');
    if (stopBtn) {
      stopBtn.addEventListener('click', function () {
        if (!state.activeRunId) { toast('No active run.'); return; }
        api('/api/simulation/runs/' + encodeURIComponent(state.activeRunId), {
          method: 'POST',
          body: JSON.stringify({ action: 'stop', actor: 'operator' })
        }).then(function (data) {
          if (!data.ok) { toast(data.error || 'Failed to stop'); return; }
          fetchRuns();
        });
      });
    }

    var completeBtn = document.getElementById('simCompleteRunBtn');
    if (completeBtn) {
      completeBtn.addEventListener('click', function () {
        if (!state.activeRunId) { toast('No active run.'); return; }
        api('/api/simulation/runs/' + encodeURIComponent(state.activeRunId), {
          method: 'POST',
          body: JSON.stringify({ action: 'complete', actor: 'operator' })
        }).then(function (data) {
          if (!data.ok) { toast(data.error || 'Failed to complete'); return; }
          state.activeRunId = null;
          fetchRuns();
          toast('Run completed');
        });
      });
    }

    var reportForm = document.getElementById('simGenerateReportForm');
    if (reportForm) {
      reportForm.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var sid = state.activeScenarioId;
        if (!sid) { toast('Select a scenario first.'); return; }
        api('/api/simulation/reports', {
          method: 'POST',
          body: JSON.stringify({
            scenario_id: sid,
            title: document.getElementById('simReportTitle').value.trim(),
            report_type: document.getElementById('simReportType').value,
            actor: 'operator'
          })
        }).then(function (data) {
          if (!data.ok) { toast(data.error || 'Failed to generate report'); return; }
          reportForm.reset();
          fetchReports();
          toast('Report generated');
        });
      });
    }

    var oracleForm = document.getElementById('simOracleForm');
    if (oracleForm) {
      oracleForm.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var sid = document.getElementById('simOracleScenario').value.trim() || state.activeScenarioId;
        var question = document.getElementById('simOracleQuestion').value.trim();
        if (!sid) { toast('Provide a scenario ID.'); return; }
        if (!question) { toast('Provide a question.'); return; }
        var resultDiv = document.getElementById('simOracleResult');
        resultDiv.textContent = 'Consulting Oracle…';
        api('/api/simulation/scenarios/' + encodeURIComponent(sid) + '/oracle', {
          method: 'POST',
          body: JSON.stringify({ question: question, actor: 'operator' })
        }).then(function (data) {
          resultDiv.textContent = data.ok
            ? JSON.stringify(data.oracle || data, null, 2)
            : 'Oracle error: ' + esc(data.error || 'unknown');
        });
      });
    }

    // Delegated row actions
    document.body.addEventListener('click', function (ev) {
      var t = ev.target;
      var id;
      // Select scenario
      if (t.classList.contains('sim-sel-scen')) {
        id = t.getAttribute('data-id');
        selectScenario(id);
        return;
      }
      // View scenario detail
      if (t.classList.contains('sim-view-scen')) {
        id = t.getAttribute('data-id');
        var s = state.scenarios.find(function (x) { return x.id === id; });
        if (!s) return;
        openDrawerHtml('SCENARIO DETAIL', esc(s.name),
          '<div class="kv-detail-meta">' +
          '<div><span class="mono">ID</span> ' + esc(s.id) + '</div>' +
          '<div><span class="mono">STATUS</span> ' + statusTag(s.status) + '</div>' +
          '<div><span class="mono">CREATED</span> ' + fmtTime(s.created_at) + '</div>' +
          '</div>' +
          '<h3 class="panel-title">Description</h3><p class="panel-meta">' + esc(s.description) + '</p>' +
          '<h3 class="panel-title">Conditions</h3><pre class="code-pre" style="max-height:160px;overflow:auto;">' + esc(JSON.stringify(s.conditions || {}, null, 2)) + '</pre>' +
          '<h3 class="panel-title">Variables</h3><pre class="code-pre" style="max-height:160px;overflow:auto;">' + esc(JSON.stringify(s.variables || {}, null, 2)) + '</pre>');
        return;
      }
      // Delete scenario
      if (t.classList.contains('sim-del-scen')) {
        id = t.getAttribute('data-id');
        var name = t.getAttribute('data-name');
        if (!confirm('Delete scenario "' + esc(name) + '"?')) return;
        api('/api/simulation/scenarios/' + encodeURIComponent(id), { method: 'DELETE', body: JSON.stringify({ actor: 'operator' }) })
          .then(function (data) {
            if (!data.ok) { toast(data.error || 'Delete failed'); return; }
            toast('Scenario deleted');
            fetchScenarios();
            populateScenarioSelects();
          });
        return;
      }
      // Measure outcome
      if (t.classList.contains('sim-meas-out')) {
        id = t.getAttribute('data-id');
        var label = t.getAttribute('data-label');
        var val = prompt('Enter measured value for "' + esc(label) + '":');
        if (val === null || val === '') return;
        api('/api/simulation/outcomes/' + encodeURIComponent(id) + '/measure', {
          method: 'POST',
          body: JSON.stringify({ value: parseFloat(val), actor: 'operator' })
        }).then(function (data) {
          if (!data.ok) { toast(data.error || 'Measure failed'); return; }
          toast('Measurement recorded');
          fetchOutcomes(state.activeScenarioId);
        });
        return;
      }
      // Delete outcome
      if (t.classList.contains('sim-del-out')) {
        id = t.getAttribute('data-id');
        var label = t.getAttribute('data-label');
        if (!confirm('Delete outcome "' + esc(label) + '"?')) return;
        api('/api/simulation/outcomes/' + encodeURIComponent(id), { method: 'DELETE', body: JSON.stringify({ actor: 'operator' }) })
          .then(function (data) {
            if (!data.ok) { toast(data.error || 'Delete failed'); return; }
            toast('Outcome deleted');
            fetchOutcomes(state.activeScenarioId);
          });
        return;
      }
      // View report
      if (t.classList.contains('sim-view-report')) {
        id = t.getAttribute('data-id');
        var r = state.reports.find(function (x) { return x.id === id; });
        if (!r) return;
        openDrawerHtml('REPORT · ' + esc(r.report_type.toUpperCase()), esc(r.title),
          '<div class="kv-detail-meta">' +
          '<div><span class="mono">ID</span> ' + esc(r.id) + '</div>' +
          '<div><span class="mono">TYPE</span> ' + esc(r.report_type) + '</div>' +
          '<div><span class="mono">GENERATED</span> ' + fmtTime(r.generated_at) + '</div>' +
          '</div>' +
          '<pre class="code-pre" style="max-height:400px;overflow:auto;">' + esc(JSON.stringify(r.content || {}, null, 2)) + '</pre>');
        return;
      }
      // Delete report
      if (t.classList.contains('sim-del-report')) {
        id = t.getAttribute('data-id');
        var title = t.getAttribute('data-title');
        if (!confirm('Delete report "' + esc(title) + '"?')) return;
        api('/api/simulation/reports/' + encodeURIComponent(id), { method: 'DELETE', body: JSON.stringify({ actor: 'operator' }) })
          .then(function (data) {
            if (!data.ok) { toast(data.error || 'Delete failed'); return; }
            toast('Report deleted');
            fetchReports();
          });
        return;
      }
    });

    // Filter handlers
    var filter = document.getElementById('simScenarioFilter');
    if (filter) filter.addEventListener('input', renderScenarios);
    var statusFilter = document.getElementById('simScenarioStatusFilter');
    if (statusFilter) statusFilter.addEventListener('change', renderScenarios);

    var refreshScenarios = document.getElementById('simRefreshScenariosBtn');
    if (refreshScenarios) refreshScenarios.addEventListener('click', fetchScenarios);
    var refreshHistory = document.getElementById('simHistoryRefreshBtn');
    if (refreshHistory) refreshHistory.addEventListener('click', fetchRuns);

    // ------------------------------------------------------------------
    // Init
    // ------------------------------------------------------------------
    fetchStatus();
    fetchScenarios();
  });
})();
