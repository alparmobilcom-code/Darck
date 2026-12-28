/* ==========================================================================
   DARCK NEURAL CORE — Page-Specific UI Interactions (Vanilla JS)
   ========================================================================== */

(function () {
  'use strict';

  document.addEventListener('DOMContentLoaded', function () {
    // Generic UI switch toast feedback
    document.querySelectorAll('.js-ui-toggle').forEach(function (sw) {
      sw.addEventListener('change', function () {
        if (window.DNC) {
          window.DNC.toast((sw.getAttribute('data-label') || 'Setting') + ': ' + (sw.checked ? 'ON' : 'OFF') + ' (UI preview)');
        }
      });
    });

    /* ---------- OVERVIEW: Learning Activity Bar Chart ---------- */
    var chartEl = document.getElementById('learningBarChart');
    var axisEl = document.getElementById('learningBarAxis');
    var summaryEl = document.getElementById('learningChartSummary');

    var CHART_DATA = {
      '24h': {
        vals: [24, 38, 31, 45, 58, 72, 61, 84, 67, 52, 40, 29],
        labels: ['00', '02', '04', '06', '08', '10', '12', '14', '16', '18', '20', '22'],
        summary: 'Illustrative cycle distribution (24-hour preview)'
      },
      '7d': {
        vals: [42, 64, 53, 78, 86, 60, 49, 71, 65, 82, 74, 58],
        labels: ['D1', 'D2', 'D3', 'D4', 'D5', 'D6', 'D7', 'D8', 'D9', 'D10', 'D11', 'D12'],
        summary: 'Illustrative rolling activity bars (7-day sample view)'
      },
      '30d': {
        vals: [30, 44, 49, 55, 62, 68, 74, 70, 81, 88, 79, 91],
        labels: ['W1', 'W2', 'W3', 'W4', 'W5', 'W6', 'W7', 'W8', 'W9', 'W10', 'W11', 'W12'],
        summary: 'Illustrative cumulative index trend (30-day placeholder)'
      }
    };

    function renderBarChart(range) {
      if (!chartEl || !axisEl) return;
      var d = CHART_DATA[range] || CHART_DATA['24h'];
      chartEl.innerHTML = '';
      axisEl.innerHTML = '';
      d.vals.forEach(function (v) {
        var col = document.createElement('div');
        col.className = 'bar-col';
        col.title = 'Illustrative value: ' + v;
        var fill = document.createElement('div');
        fill.className = 'bar-fill';
        fill.style.height = v + '%';
        col.appendChild(fill);
        chartEl.appendChild(col);
      });
      d.labels.forEach(function (lbl) {
        var s = document.createElement('span');
        s.textContent = lbl;
        axisEl.appendChild(s);
      });
      if (summaryEl) summaryEl.textContent = d.summary;
    }

    if (chartEl) {
      renderBarChart('24h');
      document.querySelectorAll('[data-chart-range]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          document.querySelectorAll('[data-chart-range]').forEach(function (b) { b.classList.remove('active'); });
          btn.classList.add('active');
          renderBarChart(btn.getAttribute('data-chart-range'));
        });
      });
    }

    /* ---------- OVERVIEW: Activity History Filter ---------- */
    var actFilter = document.getElementById('activityFilter');
    if (actFilter) {
      actFilter.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          actFilter.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
          chip.classList.add('active');
          var f = chip.getAttribute('data-filter');
          document.querySelectorAll('#activityTimeline .timeline-item').forEach(function (item) {
            item.classList.toggle('hidden', f !== 'all' && item.getAttribute('data-kind') !== f);
          });
        });
      });
    }

    /* ---------- OVERVIEW: Source Monitoring Filter ---------- */
    var srcFilter = document.getElementById('sourceFilter');
    if (srcFilter) {
      srcFilter.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          srcFilter.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
          chip.classList.add('active');
          var f = chip.getAttribute('data-filter');
          document.querySelectorAll('#sourceTable tbody tr').forEach(function (row) {
            row.classList.toggle('hidden', f !== 'all' && row.getAttribute('data-state') !== f);
          });
        });
      });
    }

    /* ---------- WEB HUNTER: Search & Add Draft Target ---------- */
    var hunterSearch = document.getElementById('hunterSearch');
    if (hunterSearch) {
      hunterSearch.addEventListener('input', function () {
        var q = hunterSearch.value.trim().toLowerCase();
        document.querySelectorAll('#hunterTable tbody tr').forEach(function (row) {
          var name = row.getAttribute('data-name') || row.textContent.toLowerCase();
          row.classList.toggle('hidden', q && name.indexOf(q) === -1);
        });
      });
    }
    var addTargetBtn = document.getElementById('addTargetPreviewBtn');
    if (addTargetBtn) {
      addTargetBtn.addEventListener('click', function () {
        var tbody = document.querySelector('#hunterTable tbody');
        if (!tbody) return;
        var row = document.createElement('tr');
        var idx = tbody.children.length + 1;
        row.setAttribute('data-name', 'custom draft target ' + idx);
        row.innerHTML =
          '<td class="cell-primary">Draft Target #' + idx + ' (Local Preview)</td>' +
          '<td>Custom</td>' +
          '<td class="mono">Manual</td>' +
          '<td><span class="tag tag-info">Draft</span></td>' +
          '<td><button type="button" class="btn btn-sm btn-ghost js-open-drawer" data-eyebrow="Draft Target" data-title="Draft Target #' + idx + '" data-body="Temporary client-side draft row created in Phase 01 UI preview.">View</button></td>';
        tbody.appendChild(row);
        if (window.DNC) window.DNC.toast('Draft target #' + idx + ' added locally (preview only).');
      });
    }

    /* ---------- DARK SHIELD: Posture Ring & Severity Filter ---------- */
    var shieldArc = document.getElementById('shieldRingArc');
    var shieldScoreText = document.getElementById('shieldScoreText');
    function updateShieldScore() {
      if (!shieldArc || !shieldScoreText) return;
      var total = 0;
      document.querySelectorAll('.js-shield-toggle').forEach(function (cb) {
        if (cb.checked) total += parseInt(cb.getAttribute('data-weight') || '0', 10);
      });
      var circumference = 314.16;
      var offset = circumference - (circumference * Math.min(100, total) / 100);
      shieldArc.setAttribute('stroke-dashoffset', offset.toFixed(2));
      shieldScoreText.textContent = total + '%';
    }
    document.querySelectorAll('.js-shield-toggle').forEach(function (cb) {
      cb.addEventListener('change', updateShieldScore);
    });
    updateShieldScore();

    var shieldFilter = document.getElementById('shieldFilter');
    if (shieldFilter) {
      shieldFilter.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          shieldFilter.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
          chip.classList.add('active');
          var f = chip.getAttribute('data-filter');
          document.querySelectorAll('#shieldTable tbody tr').forEach(function (row) {
            row.classList.toggle('hidden', f !== 'all' && row.getAttribute('data-severity') !== f);
          });
        });
      });
    }

    /* ---------- SYSTEM LOGS: Filter, Search, Mock Add, Export ---------- */
    var logList = document.getElementById('logList');
    var logSearch = document.getElementById('logSearch');
    var logEmpty = document.getElementById('logEmptyState');
    var activeLogLevel = 'all';

    function filterLogs() {
      if (!logList) return;
      var q = logSearch ? logSearch.value.trim().toLowerCase() : '';
      var visible = 0;
      logList.querySelectorAll('.log-row').forEach(function (row) {
        var lvlOk = activeLogLevel === 'all' || row.getAttribute('data-level') === activeLogLevel;
        var txtOk = !q || row.textContent.toLowerCase().indexOf(q) !== -1;
        var show = lvlOk && txtOk;
        row.classList.toggle('hidden', !show);
        if (show) visible++;
      });
      if (logEmpty) logEmpty.classList.toggle('hidden', visible > 0);
    }

    var logFilter = document.getElementById('logLevelFilter');
    if (logFilter) {
      logFilter.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          logFilter.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
          chip.classList.add('active');
          activeLogLevel = chip.getAttribute('data-level');
          filterLogs();
        });
      });
    }
    if (logSearch) logSearch.addEventListener('input', filterLogs);

    var addLogBtn = document.getElementById('addMockLogBtn');
    if (addLogBtn && logList) {
      addLogBtn.addEventListener('click', function () {
        var d = new Date();
        var ts = d.toTimeString().slice(0, 8);
        var row = document.createElement('div');
        row.className = 'log-row';
        row.setAttribute('data-level', 'SIM');
        row.innerHTML = '<span class="log-time">' + ts + '</span><span><span class="tag tag-demo">SIM</span></span>' +
          '<span class="log-src">ui.manual</span><span class="log-msg">User-generated illustrative test log entry.</span>';
        logList.prepend(row);
        filterLogs();
      });
    }

    var clearLogsBtn = document.getElementById('clearLogsBtn');
    if (clearLogsBtn && logList) {
      clearLogsBtn.addEventListener('click', function () {
        logList.innerHTML = '';
        filterLogs();
        if (window.DNC) window.DNC.toast('Log preview view cleared.');
      });
    }

    var exportLogsBtn = document.getElementById('exportLogsBtn');
    if (exportLogsBtn && logList) {
      exportLogsBtn.addEventListener('click', function () {
        var entries = [];
        logList.querySelectorAll('.log-row:not(.hidden)').forEach(function (row) {
          entries.push({
            time: row.querySelector('.log-time').textContent,
            level: row.getAttribute('data-level'),
            source: row.querySelector('.log-src').textContent,
            message: row.querySelector('.log-msg').textContent,
            illustrative: true
          });
        });
        var blob = new Blob([JSON.stringify(entries, null, 2)], { type: 'application/json' });
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob);
        a.download = 'darck_neural_core_demo_logs.json';
        a.click();
        URL.revokeObjectURL(a.href);
        if (window.DNC) window.DNC.toast('Exported illustrative log sample JSON.');
      });
    }

    /* ---------- SETTINGS: Sync UI with localStorage ---------- */
    var themeGrid = document.getElementById('themeSwatchGrid');
    if ((themeGrid || document.querySelector('[data-theme-choice]')) && window.DNC) {
      var prefs = window.DNC.loadPrefs();

      function syncSettingsUi(p) {
        document.querySelectorAll('[data-theme-choice]').forEach(function (btn) {
          btn.classList.toggle('active', btn.getAttribute('data-theme-choice') === p.theme);
        });
        var elDemo = document.getElementById('prefDemoBanner');
        var elCol = document.getElementById('prefSidebarCollapsed');
        var elLow = document.getElementById('prefLowPower');
        var elMot = document.getElementById('prefReducedMotion');
        var elFont = document.getElementById('prefTermFont');
        var elFontVal = document.getElementById('prefTermFontVal');
        if (elDemo) elDemo.checked = Boolean(p.showDemoBanner);
        if (elCol) elCol.checked = Boolean(p.sidebarCollapsed);
        if (elLow) elLow.checked = p.perf === 'low';
        if (elMot) elMot.checked = p.motion === 'reduced';
        if (elFont) elFont.value = p.termFont;
        if (elFontVal) elFontVal.textContent = p.termFont + 'px';
      }

      syncSettingsUi(prefs);

      document.querySelectorAll('[data-theme-choice]').forEach(function (btn) {
        btn.addEventListener('click', function () {
          var next = window.DNC.setPref('theme', btn.getAttribute('data-theme-choice'));
          syncSettingsUi(next);
          window.DNC.toast('Theme updated to ' + next.theme);
        });
      });

      var demoToggle = document.getElementById('prefDemoBanner');
      if (demoToggle) demoToggle.addEventListener('change', function () {
        window.DNC.setPref('showDemoBanner', demoToggle.checked);
      });

      var colToggle = document.getElementById('prefSidebarCollapsed');
      if (colToggle) colToggle.addEventListener('change', function () {
        window.DNC.setPref('sidebarCollapsed', colToggle.checked);
      });

      var lowToggle = document.getElementById('prefLowPower');
      if (lowToggle) lowToggle.addEventListener('change', function () {
        window.DNC.setPref('perf', lowToggle.checked ? 'low' : 'balanced');
        window.DNC.toast(lowToggle.checked ? 'Low-Power Mode enabled.' : 'Balanced Mode restored.');
      });

      var motToggle = document.getElementById('prefReducedMotion');
      if (motToggle) motToggle.addEventListener('change', function () {
        window.DNC.setPref('motion', motToggle.checked ? 'reduced' : 'normal');
      });

      var fontRange = document.getElementById('prefTermFont');
      if (fontRange) fontRange.addEventListener('input', function () {
        var val = parseFloat(fontRange.value);
        window.DNC.setPref('termFont', val);
        var label = document.getElementById('prefTermFontVal');
        if (label) label.textContent = val + 'px';
      });

      var resetBtn = document.getElementById('resetPrefsBtn');
      if (resetBtn) resetBtn.addEventListener('click', function () {
        syncSettingsUi(window.DNC.resetPrefs());
      });
    }
  });
})();
