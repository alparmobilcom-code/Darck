/* ==========================================================================
   DARCK NEURAL CORE — Core UI Shell Controller (Vanilla JS)
   Preferences, sidebar, mobile drawer, command palette, drawer, toasts
   ========================================================================== */

(function () {
  'use strict';

  var PREFS_KEY = 'dnc_ui_prefs';
  var DEFAULT_PREFS = {
    theme: 'black-genesis',
    perf: 'balanced',
    motion: 'normal',
    sidebarCollapsed: false,
    showDemoBanner: true,
    termFont: 12.5
  };

  function loadPrefs() {
    try {
      var saved = JSON.parse(localStorage.getItem(PREFS_KEY) || '{}');
      return Object.assign({}, DEFAULT_PREFS, saved);
    } catch (e) {
      return Object.assign({}, DEFAULT_PREFS);
    }
  }

  function savePrefs(prefs) {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
    } catch (e) {}
  }

  function applyPrefs(prefs) {
    var root = document.documentElement;
    root.setAttribute('data-theme', prefs.theme);
    root.setAttribute('data-perf', prefs.perf);
    root.setAttribute('data-motion', prefs.motion);
    root.setAttribute('data-show-demo-banner', String(prefs.showDemoBanner));
    root.style.setProperty('--terminal-font-size', prefs.termFont + 'px');

    var shell = document.getElementById('appShell');
    if (shell && window.innerWidth > 900) {
      shell.classList.toggle('sidebar-collapsed', Boolean(prefs.sidebarCollapsed));
    }

    var perfLabel = document.getElementById('perfToggleLabel');
    var perfBtn = document.getElementById('perfToggleBtn');
    if (perfLabel) {
      perfLabel.textContent = prefs.perf === 'low' ? 'LOW PERF MODE' : 'BALANCED';
    }
    if (perfBtn) {
      perfBtn.classList.toggle('active', prefs.perf === 'low');
      perfBtn.setAttribute('aria-pressed', String(prefs.perf === 'low'));
      perfBtn.title = prefs.perf === 'low'
        ? 'LOW PERFORMANCE MODE active — click for Balanced'
        : 'Toggle LOW PERFORMANCE MODE';
    }

    document.dispatchEvent(new CustomEvent('dnc:prefs-change', { detail: prefs }));
  }

  function showToast(message) {
    var container = document.getElementById('toastContainer');
    if (!container) return;
    var el = document.createElement('div');
    el.className = 'toast';
    var dot = document.createElement('span');
    dot.className = 'toast-dot';
    var text = document.createElement('span');
    text.textContent = message;
    el.appendChild(dot);
    el.appendChild(text);
    container.appendChild(el);
    window.setTimeout(function () {
      el.remove();
    }, 3200);
  }

  function openDrawer(eyebrow, title, bodyText) {
    var drawer = document.getElementById('detailDrawer');
    if (!drawer) return;
    document.getElementById('drawerEyebrow').textContent = eyebrow || 'Inspector';
    document.getElementById('drawerTitle').textContent = title || 'Details';
    var body = document.getElementById('drawerBody');
    body.innerHTML = '';

    var p = document.createElement('p');
    p.style.cssText = 'margin:0; font-size:0.86rem; line-height:1.65; color:var(--text-secondary); white-space:pre-wrap;';
    p.textContent = bodyText || 'No additional details available.';
    body.appendChild(p);

    drawer.classList.add('open');
  }

  function closeDrawer() {
    var drawer = document.getElementById('detailDrawer');
    if (drawer) drawer.classList.remove('open');
  }

  // Expose tiny namespace for sibling vanilla JS modules
  window.DNC = {
    loadPrefs: loadPrefs,
    savePrefs: savePrefs,
    applyPrefs: applyPrefs,
    resetPrefs: function () {
      savePrefs(DEFAULT_PREFS);
      applyPrefs(DEFAULT_PREFS);
      showToast('UI preferences restored to defaults.');
      return Object.assign({}, DEFAULT_PREFS);
    },
    setPref: function (key, value) {
      var prefs = loadPrefs();
      prefs[key] = value;
      savePrefs(prefs);
      applyPrefs(prefs);
      return prefs;
    },
    toast: showToast,
    openDrawer: openDrawer,
    closeDrawer: closeDrawer
  };

  document.addEventListener('DOMContentLoaded', function () {
    var prefs = loadPrefs();
    applyPrefs(prefs);

    // Desktop sidebar collapse toggle
    var collapseBtn = document.getElementById('sidebarCollapseBtn');
    if (collapseBtn) {
      collapseBtn.addEventListener('click', function () {
        var current = loadPrefs();
        window.DNC.setPref('sidebarCollapsed', !current.sidebarCollapsed);
      });
    }

    // Mobile drawer toggle
    var mobileBtn = document.getElementById('mobileMenuBtn');
    var sidebar = document.getElementById('sidebar');
    var backdrop = document.getElementById('sidebarBackdrop');

    function setMobileMenu(open) {
      if (!sidebar || !backdrop) return;
      sidebar.classList.toggle('mobile-open', open);
      backdrop.classList.toggle('open', open);
      if (mobileBtn) mobileBtn.setAttribute('aria-expanded', String(open));
    }

    if (mobileBtn) {
      mobileBtn.addEventListener('click', function () {
        setMobileMenu(!sidebar.classList.contains('mobile-open'));
      });
    }
    if (backdrop) {
      backdrop.addEventListener('click', function () { setMobileMenu(false); });
    }

    // Quick Low-Power Mode toggle in topbar
    var perfBtn = document.getElementById('perfToggleBtn');
    if (perfBtn) {
      perfBtn.addEventListener('click', function () {
        var current = loadPrefs();
        var next = current.perf === 'low' ? 'balanced' : 'low';
        window.DNC.setPref('perf', next);
        showToast(next === 'low'
          ? 'LOW PERFORMANCE MODE enabled (fewer particles, simpler eye, no background effects).'
          : 'Balanced performance mode restored.');
      });
    }

    // Local browser clock
    var clockEl = document.getElementById('localClock');
    function updateClock() {
      if (!clockEl || document.hidden) return;
      var d = new Date();
      clockEl.textContent = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit', hour12: false });
    }
    updateClock();
    window.setInterval(updateClock, 1000);
    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) updateClock();
    });

    // Detail drawer wiring
    var closeDrawerBtn = document.getElementById('closeDrawerBtn');
    var drawerBackdrop = document.getElementById('detailDrawer');
    if (closeDrawerBtn) closeDrawerBtn.addEventListener('click', closeDrawer);
    if (drawerBackdrop) {
      drawerBackdrop.addEventListener('click', function (ev) {
        if (ev.target === drawerBackdrop) closeDrawer();
      });
    }

    document.addEventListener('click', function (ev) {
      var trigger = ev.target.closest('.js-open-drawer');
      if (trigger) {
        openDrawer(
          trigger.getAttribute('data-eyebrow'),
          trigger.getAttribute('data-title'),
          trigger.getAttribute('data-body')
        );
        return;
      }
      var toastBtn = ev.target.closest('.js-toast-btn');
      if (toastBtn) {
        showToast(toastBtn.getAttribute('data-toast') || 'Preview action triggered.');
      }
    });

    // Command Palette (Ctrl+K)
    var paletteModal = document.getElementById('paletteModal');
    var paletteInput = document.getElementById('paletteInput');
    var paletteList = document.getElementById('paletteList');
    var openPaletteBtn = document.getElementById('openPaletteBtn');
    var closePaletteBtn = document.getElementById('closePaletteBtn');
    var paletteItems = (window.DNC_ROUTES || []).concat([
      {
        id: 'action-perf',
        label: 'Toggle LOW PERFORMANCE MODE (4 GB RAM)',
        kind: 'Action',
        action: function () {
          var next = loadPrefs().perf === 'low' ? 'balanced' : 'low';
          window.DNC.setPref('perf', next);
          showToast(next === 'low' ? 'LOW PERFORMANCE MODE enabled.' : 'Balanced performance mode restored.');
        }
      },
      {
        id: 'action-theme',
        label: 'Toggle BLACK GENESIS / CLASSIC DARK theme',
        kind: 'Action',
        action: function () {
          var next = loadPrefs().theme === 'black-genesis' ? 'violet' : 'black-genesis';
          window.DNC.setPref('theme', next);
          showToast(next === 'black-genesis' ? 'BLACK GENESIS theme active.' : 'CLASSIC DARK theme active.');
        }
      },
      {
        id: 'action-theme-cycle',
        label: 'Cycle Theme Variant',
        kind: 'Action',
        action: function () {
          var order = ['violet', 'obsidian', 'indigo-violet', 'black-genesis'];
          var idx = order.indexOf(loadPrefs().theme);
          var next = order[(idx + 1) % order.length];
          window.DNC.setPref('theme', next);
          showToast('Theme switched to ' + next);
        }
      }
    ]);

    function renderPalette(query) {
      if (!paletteList) return;
      var q = (query || '').trim().toLowerCase();
      paletteList.innerHTML = '';
      var matches = paletteItems.filter(function (item) {
        return !q || item.label.toLowerCase().indexOf(q) !== -1;
      });
      if (!matches.length) {
        paletteList.innerHTML = '<div class="empty-state">No matching views or actions.</div>';
        return;
      }
      matches.forEach(function (item, idx) {
        var btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'palette-item' + (idx === 0 ? ' selected' : '');
        btn.innerHTML = '<span class="palette-item-left"><span>' + item.label + '</span></span>' +
          '<span class="palette-item-kind">' + item.kind + '</span>';
        btn.addEventListener('click', function () {
          closePalette();
          if (item.url) {
            window.location.href = item.url;
          } else if (typeof item.action === 'function') {
            item.action();
          }
        });
        paletteList.appendChild(btn);
      });
    }

    function openPalette() {
      if (!paletteModal) return;
      paletteModal.classList.add('open');
      if (paletteInput) {
        paletteInput.value = '';
        renderPalette('');
        window.setTimeout(function () { paletteInput.focus(); }, 20);
      }
    }

    function closePalette() {
      if (paletteModal) paletteModal.classList.remove('open');
    }

    if (openPaletteBtn) openPaletteBtn.addEventListener('click', openPalette);
    if (closePaletteBtn) closePaletteBtn.addEventListener('click', closePalette);
    if (paletteModal) {
      paletteModal.addEventListener('click', function (ev) {
        if (ev.target === paletteModal) closePalette();
      });
    }
    if (paletteInput) {
      paletteInput.addEventListener('input', function () {
        renderPalette(paletteInput.value);
      });
      paletteInput.addEventListener('keydown', function (ev) {
        if (ev.key === 'Enter') {
          var first = paletteList.querySelector('.palette-item');
          if (first) first.click();
        }
      });
    }

    document.addEventListener('keydown', function (ev) {
      if ((ev.ctrlKey || ev.metaKey) && ev.key.toLowerCase() === 'k') {
        ev.preventDefault();
        openPalette();
      } else if (ev.key === 'Escape') {
        closePalette();
        closeDrawer();
        setMobileMenu(false);
      }
    });
  });
})();
