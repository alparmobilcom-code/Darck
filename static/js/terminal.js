/* ==========================================================================
   DARCK NEURAL CORE — Offline Illustrative Diagnostic Console
   Client-side UI commands only. No shell execution or backend API calls.
   ========================================================================== */

(function () {
  'use strict';

  var form = document.getElementById('terminalForm');
  var input = document.getElementById('terminalInput');
  var output = document.getElementById('terminalOutput');
  var clearBtn = document.getElementById('termClearBtn');

  if (!form || !input || !output) return;

  var history = [];
  var histIndex = -1;

  function appendLine(text, cls) {
    var line = document.createElement('div');
    line.className = 'term-line' + (cls ? ' ' + cls : '');
    line.textContent = text;
    output.appendChild(line);
    output.scrollTop = output.scrollHeight;
  }

  function runCommand(raw) {
    var cmd = raw.trim();
    if (!cmd) return;

    history.unshift(cmd);
    histIndex = -1;
    appendLine('dnc@ui:~$ ' + cmd, 'accent');

    var parts = cmd.toLowerCase().split(/\s+/);
    var head = parts[0];
    var arg = parts.slice(1).join(' ');

    if (head === 'help') {
      appendLine('Available client-side UI commands:', 'ok');
      appendLine('  help             Show this command list');
      appendLine('  status           Display illustrative Phase 01 UI status');
      appendLine('  modules          List all 12 navigable dashboard views');
      appendLine('  perf [low|bal]   Switch 4 GB RAM Low-Power / Balanced UI mode');
      appendLine('  theme [v|o|i]    Switch palette (violet, obsidian, indigo-violet)');
      appendLine('  goto <name>      Navigate to a view (e.g., goto settings)');
      appendLine('  about            Show build disclaimer');
      appendLine('  clear            Clear console output');
    } else if (head === 'status') {
      var prefs = window.DNC ? window.DNC.loadPrefs() : { perf: 'balanced', theme: 'violet' };
      appendLine('[ILLUSTRATIVE] Phase: 01 (Visual Frontend Only)', 'ok');
      appendLine('[ILLUSTRATIVE] Backend / AI Engine: NOT CONNECTED');
      appendLine('[LIVE UI] Theme: ' + prefs.theme + ' | Perf Mode: ' + prefs.perf);
    } else if (head === 'modules') {
      (window.DNC_ROUTES || []).forEach(function (r) {
        appendLine('  • ' + r.label + '  (' + r.url + ')', 'dim');
      });
    } else if (head === 'perf') {
      var target = arg === 'low' ? 'low' : 'balanced';
      if (window.DNC) window.DNC.setPref('perf', target);
      appendLine('UI performance mode set to: ' + target, 'ok');
    } else if (head === 'theme') {
      var map = { v: 'violet', violet: 'violet', o: 'obsidian', obsidian: 'obsidian', i: 'indigo-violet', indigo: 'indigo-violet' };
      var chosen = map[arg];
      if (!chosen) {
        appendLine('Usage: theme violet | obsidian | indigo', 'warn');
      } else {
        if (window.DNC) window.DNC.setPref('theme', chosen);
        appendLine('Theme accent switched to: ' + chosen, 'ok');
      }
    } else if (head === 'goto') {
      var match = (window.DNC_ROUTES || []).find(function (r) {
        return r.label.toLowerCase().indexOf(arg) !== -1 || r.id.indexOf(arg) !== -1;
      });
      if (match && arg) {
        appendLine('Navigating to ' + match.label + '…', 'ok');
        window.location.href = match.url;
      } else {
        appendLine('Unknown module "' + arg + '". Try "modules".', 'err');
      }
    } else if (head === 'about') {
      appendLine('DARCK NEURAL CORE — Phase 01 UI Shell (Flask + HTML5 + CSS3 + Vanilla JS).');
      appendLine('All displayed metrics, feeds, and logs are illustrative placeholders.', 'dim');
    } else if (head === 'clear') {
      output.innerHTML = '';
    } else {
      appendLine('Unrecognized UI command: "' + cmd + '". Type "help".', 'warn');
    }
  }

  form.addEventListener('submit', function (ev) {
    ev.preventDefault();
    runCommand(input.value);
    input.value = '';
  });

  input.addEventListener('keydown', function (ev) {
    if (ev.key === 'ArrowUp' && history.length) {
      ev.preventDefault();
      histIndex = Math.min(history.length - 1, histIndex + 1);
      input.value = history[histIndex];
    } else if (ev.key === 'ArrowDown') {
      ev.preventDefault();
      histIndex = Math.max(-1, histIndex - 1);
      input.value = histIndex >= 0 ? history[histIndex] : '';
    }
  });

  if (clearBtn) {
    clearBtn.addEventListener('click', function () {
      output.innerHTML = '';
      appendLine('Console cleared. (Illustrative UI shell)', 'dim');
    });
  }
})();
