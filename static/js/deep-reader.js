/* ==========================================================================
   DARCK NEURAL CORE — Deep Reader Live UI Controller (Phase 04)
   All document content, titles, facts, and summaries are HTML-escaped strictly as text.
   ========================================================================== */

(function () {
  'use strict';

  var inputMode = 'file';

  function esc(val) {
    return String(val === null || val === undefined ? '' : val)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function statusTag(status) {
    if (status === 'completed') return 'tag-ok';
    if (status === 'duplicate') return 'tag-info';
    if (status === 'rejected') return 'tag-warn';
    return 'tag-danger';
  }

  function formatDocDetailText(doc) {
    var lines = [
      'Source Ref: ' + doc.source_ref,
      'File: ' + doc.original_filename + ' (' + doc.file_format.toUpperCase() + ', ' + doc.file_size_bytes + ' bytes)',
      'Classification: ' + doc.classification,
      'Language: ' + doc.language + ' (confidence ' + doc.language_confidence + ')',
      'Words: ' + doc.word_count + (doc.page_count ? ' · Pages: ' + doc.page_count : ''),
      'Summarizer: ' + doc.summary_provider,
      'Topics: ' + (doc.topics || []).join(', '),
      'Keywords: ' + (doc.keywords || []).join(', '),
      'SHA-256: ' + (doc.content_hash || '').slice(0, 16) + '…',
      '',
      'Summary:',
      doc.summary || '—'
    ];
    if (doc.facts && doc.facts.length) {
      lines.push('', 'Attributed Facts:');
      doc.facts.forEach(function (f, i) {
        var loc = f.page_number ? ('p.' + f.page_number) : (f.section_label || 'doc');
        lines.push((i + 1) + '. [' + loc + '] ' + f.statement);
      });
    }
    return lines.join('\n');
  }

  function renderLatestResult(doc, statusLabel) {
    var box = document.getElementById('drResultBox');
    var tag = document.getElementById('drResultTag');
    if (!box || !tag) return;

    tag.className = 'tag ' + statusTag(statusLabel);
    tag.textContent = statusLabel.toUpperCase();

    var factsHtml = (doc.facts || []).slice(0, 4).map(function (f) {
      var loc = f.page_number ? ('p.' + f.page_number) : (f.section_label || 'ref');
      return '<li style="margin-bottom:4px;"><span class="tag tag-demo" style="margin-right:4px;">' + esc(loc) + '</span>' + esc(f.statement) + '</li>';
    }).join('');

    box.innerHTML =
      '<div class="cell-primary" style="font-size:0.95rem;margin-bottom:4px;">' + esc(doc.title) + '</div>' +
      '<div style="display:flex;flex-wrap:wrap;gap:0.35rem;margin-bottom:0.65rem;">' +
        '<span class="tag tag-info">' + esc(doc.file_format.toUpperCase()) + '</span>' +
        '<span class="tag tag-demo">' + esc(doc.classification) + '</span>' +
        '<span class="tag tag-ok">' + esc(doc.language) + ' (' + doc.language_confidence + ')</span>' +
        '<span class="tag tag-info">' + esc(doc.summary_provider) + '</span>' +
      '</div>' +
      '<p style="margin:0 0 0.65rem;line-height:1.55;">' + esc(doc.summary) + '</p>' +
      '<div class="panel-meta" style="margin-bottom:0.3rem;">TOPICS: ' + esc((doc.topics || []).join(', ')) + '</div>' +
      '<div class="panel-meta" style="margin-bottom:0.55rem;">KEYWORDS: ' + esc((doc.keywords || []).slice(0, 8).join(', ')) + '</div>' +
      (factsHtml ? '<div class="page-eyebrow" style="margin-bottom:0.3rem;">Attributed Facts</div><ul style="margin:0;padding-left:1.1rem;font-size:0.78rem;">' + factsHtml + '</ul>' : '');
  }

  function refreshStatus() {
    fetch('/api/reader/status')
      .then(function (r) { return r.json(); })
      .then(function (st) {
        if (!st || !st.vault) return;
        document.getElementById('drDocCount').textContent = String(st.vault.documents_indexed || 0);
        document.getElementById('drFactCount').textContent = String(st.vault.facts_extracted || 0);
        document.getElementById('drSummarizer').textContent = String(st.summarizer_provider || '').toUpperCase();
        document.getElementById('drFtsState').textContent = st.vault.fts_enabled ? 'FTS5 search ready' : 'LIKE search fallback';
      })
      .catch(function () {});
  }

  function refreshDocs() {
    var tbody = document.getElementById('drDocsBody');
    if (!tbody) return;
    var fmt = document.getElementById('drFormatFilter').value;
    var q = document.getElementById('drVaultSearch').value.trim();
    var params = new URLSearchParams();
    if (fmt && fmt !== 'all') params.set('format', fmt);
    if (q) params.set('q', q);

    fetch('/api/vault/documents?' + params.toString())
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var items = data.items || [];
        tbody.innerHTML = '';
        if (!items.length) {
          tbody.innerHTML = '<tr><td colspan="7" class="empty-state">No indexed documents match.</td></tr>';
          return;
        }
        items.forEach(function (doc) {
          var tr = document.createElement('tr');
          tr.innerHTML =
            '<td class="cell-primary" style="max-width:250px;">' +
              '<div style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + esc(doc.title) + '</div>' +
              '<div class="panel-meta" style="overflow:hidden;text-overflow:ellipsis;white-space:nowrap;">' + esc(doc.source_ref) + '</div>' +
            '</td>' +
            '<td><span class="tag tag-info">' + esc(doc.file_format.toUpperCase()) + '</span></td>' +
            '<td class="mono" style="font-size:0.72rem;">' + esc(doc.classification) + '</td>' +
            '<td class="mono">' + esc(doc.language) + '</td>' +
            '<td style="font-size:0.72rem;color:var(--text-muted);max-width:190px;">' + esc((doc.keywords || []).slice(0, 4).join(', ')) + '</td>' +
            '<td class="mono">' + ((doc.facts || []).length) + '</td>' +
            '<td style="white-space:nowrap;">' +
              '<button type="button" class="btn btn-sm btn-ghost js-open-drawer" data-eyebrow="Knowledge Vault · #' + doc.doc_id + '" data-title="' + esc(doc.title) + '" data-body="' + esc(formatDocDetailText(doc)) + '">Inspect</button>' +
              '<button type="button" class="btn btn-sm btn-ghost js-dr-del-doc" data-id="' + doc.doc_id + '" title="Delete">×</button>' +
            '</td>';
          tbody.appendChild(tr);
        });
      })
      .catch(function () {});
  }

  function refreshHistory() {
    var tbody = document.getElementById('drHistoryBody');
    if (!tbody) return;
    fetch('/api/reader/history?limit=20')
      .then(function (r) { return r.json(); })
      .then(function (data) {
        var items = data.items || [];
        tbody.innerHTML = '';
        if (!items.length) {
          tbody.innerHTML = '<tr><td colspan="6" class="empty-state">No processing runs yet.</td></tr>';
          return;
        }
        items.forEach(function (h) {
          var tr = document.createElement('tr');
          tr.innerHTML =
            '<td class="cell-primary mono">' + esc(h.filename) + '</td>' +
            '<td class="mono">' + esc((h.file_format || '').toUpperCase()) + '</td>' +
            '<td><span class="tag ' + statusTag(h.status) + '">' + esc(h.status) + '</span></td>' +
            '<td class="mono" style="font-size:0.72rem;">' + esc(h.summary_provider || '—') + '</td>' +
            '<td class="mono">' + h.duration_ms + ' ms</td>' +
            '<td style="font-size:0.74rem;color:var(--text-secondary);">' + esc(h.message) + '</td>';
          tbody.appendChild(tr);
        });
      })
      .catch(function () {});
  }

  function refreshAll() {
    refreshStatus();
    refreshDocs();
    refreshHistory();
  }

  document.addEventListener('DOMContentLoaded', function () {
    // Mode tabs (Upload File vs Paste Text)
    var tabs = document.getElementById('drInputModeTabs');
    var filePane = document.getElementById('drFileInputs');
    var textPane = document.getElementById('drTextInputs');
    if (tabs) {
      tabs.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          tabs.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
          chip.classList.add('active');
          inputMode = chip.getAttribute('data-mode');
          filePane.classList.toggle('hidden', inputMode !== 'file');
          textPane.classList.toggle('hidden', inputMode !== 'text');
        });
      });
    }

    var form = document.getElementById('drUploadForm');
    if (form) {
      form.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var btn = document.getElementById('drSubmitBtn');
        var bar = document.getElementById('drProgressBar');
        var lbl = document.getElementById('drProgressLabel');
        var srcUrl = document.getElementById('drSourceUrl').value.trim();

        var fetchPromise;
        if (inputMode === 'file') {
          var fi = document.getElementById('drFileInput');
          if (!fi.files || !fi.files[0]) {
            if (window.DNC) window.DNC.toast('Select a file first.');
            return;
          }
          var fd = new FormData();
          fd.append('file', fi.files[0]);
          if (srcUrl) fd.append('source_url', srcUrl);
          fetchPromise = fetch('/api/reader/analyze', { method: 'POST', body: fd });
        } else {
          var content = document.getElementById('drTextContent').value;
          var filename = document.getElementById('drTextFilename').value.trim() || 'notes.txt';
          var fmt = document.getElementById('drTextFormat').value;
          if (!content.trim()) {
            if (window.DNC) window.DNC.toast('Paste text content first.');
            return;
          }
          fetchPromise = fetch('/api/reader/analyze', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ content: content, filename: filename, format: fmt, source_url: srcUrl })
          });
        }

        btn.disabled = true;
        bar.style.width = '45%';
        lbl.textContent = 'Validating, extracting & indexing…';

        fetchPromise
          .then(function (r) { return r.json().then(function (b) { return { ok: r.ok, body: b }; }); })
          .then(function (res) {
            bar.style.width = '100%';
            if (res.ok && res.body.document) {
              lbl.textContent = res.body.status === 'duplicate' ? 'Duplicate detected (existing vault entry returned).' : 'Complete · Indexed into Knowledge Vault.';
              renderLatestResult(res.body.document, res.body.status);
              if (window.DNC) window.DNC.toast(res.body.status === 'duplicate' ? 'Duplicate content detected.' : 'Document analyzed & indexed!');
            } else {
              lbl.textContent = 'Error: ' + (res.body.error || 'Processing failed');
              var tag = document.getElementById('drResultTag');
              if (tag) { tag.className = 'tag tag-warn'; tag.textContent = 'REJECTED'; }
              if (window.DNC) window.DNC.toast(res.body.error || 'Document rejected.');
            }
            refreshAll();
          })
          .catch(function () {
            lbl.textContent = 'Network/API error during analysis.';
            bar.style.width = '0%';
          })
          .finally(function () {
            btn.disabled = false;
          });
      });
    }

    document.addEventListener('click', function (ev) {
      var del = ev.target.closest('.js-dr-del-doc');
      if (del) {
        fetch('/api/vault/documents/' + del.getAttribute('data-id'), { method: 'DELETE' })
          .then(function () { refreshAll(); });
      }
    });

    document.getElementById('drFormatFilter').addEventListener('change', refreshDocs);
    document.getElementById('drVaultSearch').addEventListener('input', refreshDocs);
    document.getElementById('drRefreshBtn').addEventListener('click', refreshAll);

    refreshAll();
  });
})();
