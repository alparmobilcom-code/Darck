/* ==========================================================================
   DARCK NEURAL CORE — Web Hunter Live UI Controller (Phase 03)
   All server-returned titles, URLs, and snippets are escaped strictly as text.
   ========================================================================== */

(function () {
  'use strict';

  function esc(val) {
    return String(val === null || val === undefined ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function statusTag(status) {
    if (status === 'verified') return 'tag-ok';
    if (status === 'unverified') return 'tag-info';
    if (status === 'robots_disallowed' || status === 'domain_filtered' || status === 'access_restricted') return 'tag-warn';
    if (status === 'fetch_failed' || status === 'invalid_url') return 'tag-danger';
    return 'tag-demo';
  }

  function activeStatusFilter() {
    var chip = document.querySelector('#whStatusFilter .chip.active');
    return chip ? chip.getAttribute('data-status') : 'all';
  }

  function refreshStatus() {
    return fetch('/api/hunter/status')
      .then(function (r) { return r.json(); })
      .then(function (st) {
        if (!st || !st.stats) return;
        var elProv = document.getElementById('whActiveProvider');
        var elRobots = document.getElementById('whRobotsState');
        var elSrc = document.getElementById('whSourceCount');
        var elVer = document.getElementById('whVerifiedFoot');
        var elQ = document.getElementById('whQueryCount');
        var elH = document.getElementById('whHistoryFoot');
        var elRate = document.getElementById('whRateLimit');

        if (elProv) elProv.textContent = (st.active_provider || '').toUpperCase();
        if (elRobots) elRobots.textContent = st.respect_robots_txt ? 'robots.txt enforced' : 'robots.txt off';
        if (elSrc) elSrc.textContent = String(st.stats.discovered_sources || 0);
        if (elVer) elVer.textContent = ((st.stats.by_status && st.stats.by_status.verified) || 0) + ' verified';
        if (elQ) elQ.textContent = String(st.stats.saved_queries || 0);
        if (elH) elH.textContent = (st.stats.history_runs || 0) + ' search runs';
        if (elRate) elRate.textContent = Number(st.min_domain_interval_s || 0).toFixed(1);
      })
      .catch(function () {});
  }

  function refreshQueries() {
    var wrap = document.getElementById('whSavedQueries');
    if (!wrap) return;
    fetch('/api/hunter/queries')
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var items = data.items || [];
        wrap.innerHTML = '';
        if (!items.length) {
          wrap.innerHTML = '<span class="panel-meta">No saved queries yet.</span>';
          return;
        }
        items.forEach(function (q) {
          var chip = document.createElement('span');
          chip.className = 'chip';
          chip.style.cursor = 'pointer';
          chip.innerHTML = '<span>' + esc(q.query_text) + '</span>' +
            '<span style="opacity:0.6;">(' + q.run_count + ')</span>' +
            '<button type="button" class="js-wh-del-query" data-id="' + q.query_id + '" title="Delete query" style="border:none;background:transparent;color:var(--text-muted);padding:0 0 0 4px;cursor:pointer;">×</button>';
          chip.addEventListener('click', function (ev) {
            if (ev.target.closest('.js-wh-del-query')) return;
            var input = document.getElementById('whQueryInput');
            if (input) input.value = q.query_text;
          });
          wrap.appendChild(chip);
        });
      })
      .catch(function () {});
  }

  function refreshSources() {
    var tbody = document.getElementById('whSourcesBody');
    if (!tbody) return;
    var params = new URLSearchParams();
    var status = activeStatusFilter();
    var qEl = document.getElementById('whSourceSearch');
    var q = qEl ? qEl.value.trim() : '';
    if (status && status !== 'all') params.set('status', status);
    if (q) params.set('q', q);

    fetch('/api/hunter/sources?' + params.toString())
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var items = data.items || [];
        tbody.innerHTML = '';
        if (!items.length) {
          tbody.innerHTML = '<tr><td colspan="7" class="empty-state">No sources match the current filter.</td></tr>';
          return;
        }
        items.forEach(function (s) {
          var tr = document.createElement('tr');
          var retDate = (s.retrieval_date || '').slice(0, 19).replace('T', ' ');
          var pubDate = s.publication_date || '—';
          var detail = [
            'URL: ' + s.url,
            'Domain: ' + s.domain,
            'Retrieved: ' + s.retrieval_date,
            'Published: ' + pubDate,
            'Content-Type: ' + s.content_type,
            'Verification: ' + s.verification_status,
            s.http_status ? 'HTTP Status: ' + s.http_status : '',
            s.notes ? 'Notes: ' + s.notes : '',
            s.snippet ? '\nSnippet (untrusted text):\n' + s.snippet : ''
          ].filter(Boolean).join('\n');

          tr.innerHTML =
            '<td class="cell-primary" style="max-width:290px;">' +
              '<div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + esc(s.title) + '</div>' +
              '<div class="panel-meta" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + esc(s.url) + '</div>' +
            '</td>' +
            '<td class="mono">' + esc(s.domain) + '</td>' +
            '<td class="mono" style="font-size:0.72rem;white-space:nowrap;">' + esc(retDate) + '</td>' +
            '<td class="mono" style="font-size:0.72rem;white-space:nowrap;">' + esc(pubDate) + '</td>' +
            '<td class="mono" style="font-size:0.72rem;">' + esc(s.content_type) + '</td>' +
            '<td><span class="tag ' + statusTag(s.verification_status) + '">' + esc(s.verification_status) + '</span></td>' +
            '<td style="white-space:nowrap;">' +
              '<button type="button" class="btn btn-sm btn-ghost js-open-drawer" data-eyebrow="Discovered Source (Untrusted Data)" data-title="' + esc(s.title) + '" data-body="' + esc(detail) + '">Inspect</button>' +
              '<button type="button" class="btn btn-sm btn-ghost js-wh-del-source" data-id="' + s.source_id + '" title="Remove">×</button>' +
            '</td>';
          tbody.appendChild(tr);
        });
      })
      .catch(function () {});
  }

  function refreshHistory() {
    var tbody = document.getElementById('whHistoryBody');
    if (!tbody) return;
    fetch('/api/hunter/history?limit=20')
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var items = data.items || [];
        tbody.innerHTML = '';
        if (!items.length) {
          tbody.innerHTML = '<tr><td colspan="8" class="empty-state">No search runs recorded yet.</td></tr>';
          return;
        }
        items.forEach(function (h) {
          var tr = document.createElement('tr');
          tr.innerHTML =
            '<td class="cell-primary">' + esc(h.query_text) + '</td>' +
            '<td class="mono">' + esc(h.provider) + '</td>' +
            '<td class="mono">' + h.results_found + '</td>' +
            '<td class="mono">' + h.sources_saved + '</td>' +
            '<td class="mono">' + h.duplicates_skipped + '</td>' +
            '<td class="mono">' + h.blocked_or_filtered + '</td>' +
            '<td class="mono">' + h.duration_ms + ' ms</td>' +
            '<td><span class="tag ' + (h.status === 'completed' ? 'tag-ok' : 'tag-danger') + '">' + esc(h.status) + '</span></td>';
          tbody.appendChild(tr);
        });
      })
      .catch(function () {});
  }

  function refreshAll() {
    refreshStatus();
    refreshQueries();
    refreshSources();
    refreshHistory();
  }

  document.addEventListener('DOMContentLoaded', function () {
    var searchForm = document.getElementById('whSearchForm');
    if (searchForm) {
      searchForm.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var query = document.getElementById('whQueryInput').value.trim();
        var provider = document.getElementById('whProviderSelect').value;
        var limit = parseInt(document.getElementById('whLimitInput').value || '5', 10);
        var btn = document.getElementById('whRunSearchBtn');
        if (!query) return;

        btn.disabled = true;
        btn.textContent = 'Searching…';
        fetch('/api/hunter/search', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query: query, provider: provider, max_results: limit })
        })
          .then(function (r) { return r.json().then(function (b) { return { ok: r.ok, body: b }; }); })
          .then(function (res) {
            if (window.DNC) {
              if (res.ok) {
                var h = res.body.history || {};
                window.DNC.toast('Search done: ' + h.results_found + ' found, ' + h.sources_saved + ' verified, ' + h.duplicates_skipped + ' duplicates.');
              } else {
                window.DNC.toast('Search error: ' + (res.body.error || 'failed'));
              }
            }
            refreshAll();
          })
          .catch(function () {
            if (window.DNC) window.DNC.toast('Network/API error running search.');
          })
          .finally(function () {
            btn.disabled = false;
            btn.textContent = 'Discover Sources';
          });
      });
    }

    var saveQueryBtn = document.getElementById('whSaveQueryBtn');
    if (saveQueryBtn) {
      saveQueryBtn.addEventListener('click', function () {
        var query = document.getElementById('whQueryInput').value.trim();
        var provider = document.getElementById('whProviderSelect').value;
        var limit = parseInt(document.getElementById('whLimitInput').value || '5', 10);
        if (!query) {
          if (window.DNC) window.DNC.toast('Enter a query first.');
          return;
        }
        fetch('/api/hunter/queries', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ query: query, provider: provider, max_results: limit })
        })
          .then(function (r) { return r.json(); })
          .then(function (res) {
            if (window.DNC) window.DNC.toast(res.ok ? 'Saved query.' : (res.error || 'Failed to save query.'));
            refreshQueries();
            refreshStatus();
          });
      });
    }

    var policyForm = document.getElementById('whPolicyForm');
    if (policyForm) {
      policyForm.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var allowed = document.getElementById('whAllowedDomains').value;
        var blocked = document.getElementById('whBlockedDomains').value;
        var robots = document.getElementById('whRespectRobots').checked;
        fetch('/api/hunter/config', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ allowed_domains: allowed, blocked_domains: blocked, respect_robots_txt: robots })
        })
          .then(function (r) { return r.json(); })
          .then(function (res) {
            if (window.DNC) window.DNC.toast(res.ok ? 'Web Hunter policy saved.' : (res.error || 'Save failed.'));
            refreshStatus();
          });
      });
    }

    document.addEventListener('click', function (ev) {
      var delQ = ev.target.closest('.js-wh-del-query');
      if (delQ) {
        fetch('/api/hunter/queries/' + delQ.getAttribute('data-id'), { method: 'DELETE' })
          .then(function () { refreshQueries(); refreshStatus(); });
        return;
      }
      var delS = ev.target.closest('.js-wh-del-source');
      if (delS) {
        fetch('/api/hunter/sources/' + delS.getAttribute('data-id'), { method: 'DELETE' })
          .then(function () { refreshSources(); refreshStatus(); });
      }
    });

    var filterBar = document.getElementById('whStatusFilter');
    if (filterBar) {
      filterBar.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          filterBar.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
          chip.classList.add('active');
          refreshSources();
        });
      });
    }

    var searchInput = document.getElementById('whSourceSearch');
    if (searchInput) searchInput.addEventListener('input', refreshSources);

    var refreshBtn = document.getElementById('whRefreshBtn');
    if (refreshBtn) refreshBtn.addEventListener('click', refreshAll);

    refreshAll();
  });
})();
