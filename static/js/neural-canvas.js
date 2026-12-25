/* ==========================================================================
   DARCK NEURAL CORE — Lightweight Neural Visualization (Canvas 2D)
   Optimized for 4 GB RAM: capped DPR, ~30fps throttle, tab-hide pause,
   and automatic static render when Low-Power / Reduced Motion is enabled.
   ========================================================================== */

(function () {
  'use strict';

  var canvas = document.getElementById('neuralCanvas');
  if (!canvas) return;
  var ctx = canvas.getContext('2d');
  if (!ctx) return;

  var stage = document.getElementById('neuralStage');
  var tooltip = document.getElementById('neuralTooltip');
  var hudMode = document.getElementById('hudMode');
  var hudNodes = document.getElementById('hudNodes');
  var hudState = document.getElementById('hudState');
  var nodeInspectorBox = document.getElementById('nodeInspectorBox');

  var mode = canvas.getAttribute('data-mode') || 'mesh';
  var nodeCount = parseInt(canvas.getAttribute('data-nodes') || '26', 10);
  var linkDist = 135;
  var paused = false;
  var rafId = null;
  var lastFrame = 0;
  var frameInterval = 33; // ~30 fps cap for low CPU/RAM footprint
  var width = 640;
  var height = 310;
  var pulseWave = 0;
  var hoverIndex = -1;
  var nodes = [];

  var CLUSTER_LABELS = ['INPUT GATE', 'ENCODER', 'SHADOW LINK', 'VAULT INDEX', 'SHIELD CHECK', 'SYNTHESIS'];

  function shouldAnimate() {
    var root = document.documentElement;
    var perf = root.getAttribute('data-perf');
    var motion = root.getAttribute('data-motion');
    var mediaReduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    return !paused && !document.hidden && perf !== 'low' && motion !== 'reduced' && !mediaReduced;
  }

  function resize() {
    if (!stage) return;
    var rect = stage.getBoundingClientRect();
    width = Math.max(240, rect.width);
    height = Math.max(180, rect.height);
    var dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = width + 'px';
    canvas.style.height = height + 'px';
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    initNodes();
    drawFrame(performance.now());
  }

  function initNodes() {
    nodes = [];
    for (var i = 0; i < nodeCount; i++) {
      var x, y, vx, vy;
      if (mode === 'lattice') {
        var cols = Math.max(4, Math.ceil(Math.sqrt(nodeCount * 1.6)));
        var rows = Math.ceil(nodeCount / cols);
        var col = i % cols;
        var row = Math.floor(i / cols);
        x = (width * 0.14) + (col / Math.max(1, cols - 1)) * (width * 0.72);
        y = (height * 0.18) + (row / Math.max(1, rows - 1)) * (height * 0.64);
        vx = (Math.random() - 0.5) * 0.12;
        vy = (Math.random() - 0.5) * 0.12;
      } else if (mode === 'flow') {
        x = Math.random() * width;
        y = height * 0.15 + Math.random() * height * 0.7;
        vx = 0.25 + Math.random() * 0.45;
        vy = (Math.random() - 0.5) * 0.14;
      } else {
        x = 24 + Math.random() * (width - 48);
        y = 24 + Math.random() * (height - 48);
        vx = (Math.random() - 0.5) * 0.34;
        vy = (Math.random() - 0.5) * 0.34;
      }
      nodes.push({
        id: 'N-' + String(i + 1).padStart(2, '0'),
        cluster: CLUSTER_LABELS[i % CLUSTER_LABELS.length],
        weight: (0.45 + Math.random() * 0.5).toFixed(2),
        x: x,
        y: y,
        vx: vx,
        vy: vy,
        r: i % 5 === 0 ? 3.8 : 2.5
      });
    }
    if (hudNodes) hudNodes.textContent = String(nodeCount);
  }

  function step() {
    for (var i = 0; i < nodes.length; i++) {
      var n = nodes[i];
      n.x += n.vx;
      n.y += n.vy;

      if (mode === 'flow') {
        if (n.x > width + 16) n.x = -12;
        if (n.y < 18 || n.y > height - 18) n.vy *= -1;
      } else {
        if (n.x < 18 || n.x > width - 18) n.vx *= -1;
        if (n.y < 18 || n.y > height - 18) n.vy *= -1;
      }
    }
    if (pulseWave > 0) pulseWave = Math.max(0, pulseWave - 0.025);
  }

  function drawFrame() {
    ctx.clearRect(0, 0, width, height);

    var cx = width / 2;
    var cy = height / 2;

    // Subtle concentric core reticle
    ctx.save();
    ctx.strokeStyle = 'rgba(139, 61, 255, 0.14)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(cx, cy, Math.min(width, height) * 0.24, 0, Math.PI * 2);
    ctx.stroke();

    ctx.strokeStyle = 'rgba(139, 61, 255, 0.07)';
    ctx.beginPath();
    ctx.arc(cx, cy, Math.min(width, height) * 0.38, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    // Expanding visual pulse wave
    if (pulseWave > 0.01) {
      var radius = (1 - pulseWave) * Math.max(width, height) * 0.55;
      ctx.save();
      ctx.strokeStyle = 'rgba(192, 132, 252, ' + (pulseWave * 0.45).toFixed(3) + ')';
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.stroke();
      ctx.restore();
    }

    // Links
    var accentHex = document.documentElement.getAttribute('data-theme') === 'indigo-violet'
      ? '129, 140, 248'
      : '168, 85, 247';

    for (var i = 0; i < nodes.length; i++) {
      var a = nodes[i];
      for (var j = i + 1; j < nodes.length; j++) {
        var b = nodes[j];
        var dx = a.x - b.x;
        var dy = a.y - b.y;
        var dist = Math.sqrt(dx * dx + dy * dy);
        if (dist < linkDist) {
          var alpha = (1 - dist / linkDist) * (i === hoverIndex || j === hoverIndex ? 0.65 : 0.28);
          ctx.strokeStyle = 'rgba(' + accentHex + ', ' + alpha.toFixed(3) + ')';
          ctx.lineWidth = (i === hoverIndex || j === hoverIndex) ? 1.3 : 0.85;
          ctx.beginPath();
          ctx.moveTo(a.x, a.y);
          ctx.lineTo(b.x, b.y);
          ctx.stroke();
        }
      }
    }

    // Nodes
    for (var k = 0; k < nodes.length; k++) {
      var p = nodes[k];
      var isHover = k === hoverIndex;
      ctx.beginPath();
      ctx.arc(p.x, p.y, isHover ? p.r + 2.5 : p.r, 0, Math.PI * 2);
      ctx.fillStyle = isHover ? '#f3e8ff' : (k % 5 === 0 ? '#c084fc' : 'rgba(' + accentHex + ', 0.85)');
      ctx.fill();

      if (isHover || k % 5 === 0) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, isHover ? p.r + 7 : p.r + 4, 0, Math.PI * 2);
        ctx.fillStyle = 'rgba(' + accentHex + ', ' + (isHover ? '0.26' : '0.12') + ')';
        ctx.fill();
      }
    }
  }

  function updateHudState() {
    if (!hudState) return;
    if (shouldAnimate()) {
      hudState.textContent = 'ACTIVE';
    } else if (paused) {
      hudState.textContent = 'PAUSED';
    } else {
      hudState.textContent = 'STATIC (ECO)';
    }
  }

  function loop(ts) {
    if (!shouldAnimate()) {
      rafId = null;
      updateHudState();
      return;
    }
    if (ts - lastFrame >= frameInterval) {
      lastFrame = ts;
      step();
      drawFrame();
    }
    rafId = window.requestAnimationFrame(loop);
  }

  function syncLoop() {
    updateHudState();
    if (shouldAnimate() && !rafId) {
      rafId = window.requestAnimationFrame(loop);
    } else if (!shouldAnimate() && rafId) {
      window.cancelAnimationFrame(rafId);
      rafId = null;
    }
  }

  // Hover & click node metadata inspection
  function findNodeAt(mx, my) {
    var best = -1;
    var bestDist = 18;
    for (var i = 0; i < nodes.length; i++) {
      var d = Math.hypot(nodes[i].x - mx, nodes[i].y - my);
      if (d < bestDist) {
        bestDist = d;
        best = i;
      }
    }
    return best;
  }

  canvas.addEventListener('mousemove', function (ev) {
    var rect = canvas.getBoundingClientRect();
    var mx = ev.clientX - rect.left;
    var my = ev.clientY - rect.top;
    hoverIndex = findNodeAt(mx, my);
    if (tooltip) {
      if (hoverIndex >= 0) {
        var n = nodes[hoverIndex];
        tooltip.textContent = n.id + ' · ' + n.cluster + ' · w=' + n.weight + ' (demo)';
        tooltip.style.left = n.x + 'px';
        tooltip.style.top = n.y + 'px';
        tooltip.classList.add('visible');
      } else {
        tooltip.classList.remove('visible');
      }
    }
    if (!shouldAnimate()) drawFrame();
  });

  canvas.addEventListener('mouseleave', function () {
    hoverIndex = -1;
    if (tooltip) tooltip.classList.remove('visible');
    if (!shouldAnimate()) drawFrame();
  });

  canvas.addEventListener('click', function (ev) {
    var rect = canvas.getBoundingClientRect();
    var idx = findNodeAt(ev.clientX - rect.left, ev.clientY - rect.top);
    if (idx >= 0 && nodeInspectorBox) {
      var n = nodes[idx];
      nodeInspectorBox.textContent =
        'NODE: ' + n.id + ' | CLUSTER: ' + n.cluster +
        ' | SAMPLE WEIGHT: ' + n.weight + ' | STATUS: Visual placeholder only';
    } else {
      pulseWave = 1;
      if (!shouldAnimate()) drawFrame();
    }
  });

  // Topology switcher buttons
  document.querySelectorAll('[data-topology]').forEach(function (btn) {
    btn.addEventListener('click', function () {
      document.querySelectorAll('[data-topology]').forEach(function (b) { b.classList.remove('active'); });
      btn.classList.add('active');
      mode = btn.getAttribute('data-topology');
      if (hudMode) {
        hudMode.textContent = mode === 'mesh' ? 'CORE MESH' : (mode === 'flow' ? 'SIGNAL FLOW' : 'LAYERED LATTICE');
      }
      initNodes();
      drawFrame();
    });
  });

  // Pause / resume button
  var toggleBtn = document.getElementById('canvasToggleBtn');
  var toggleText = document.getElementById('canvasToggleText');
  if (toggleBtn) {
    toggleBtn.addEventListener('click', function () {
      paused = !paused;
      toggleBtn.classList.toggle('active', paused);
      toggleBtn.setAttribute('aria-pressed', String(paused));
      if (toggleText) {
        toggleText.textContent = paused ? 'Resume Motion' : 'Pause Motion';
      } else {
        toggleBtn.innerHTML = paused
          ? '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M7 5l12 7-12 7V5z"/></svg>'
          : '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="6" y="5" width="4" height="14" rx="1"/><rect x="14" y="5" width="4" height="14" rx="1"/></svg>';
      }
      syncLoop();
    });
  }

  // Pulse button (Neural Core page)
  var pulseBtn = document.getElementById('canvasPulseBtn');
  if (pulseBtn) {
    pulseBtn.addEventListener('click', function () {
      pulseWave = 1;
      drawFrame();
    });
  }

  // Range sliders (Neural Core page)
  var nodeRange = document.getElementById('nodeCountRange');
  var nodeLabel = document.getElementById('nodeCountLabel');
  if (nodeRange) {
    nodeRange.addEventListener('input', function () {
      nodeCount = parseInt(nodeRange.value, 10);
      if (nodeLabel) nodeLabel.textContent = String(nodeCount);
      initNodes();
      drawFrame();
    });
  }

  var distRange = document.getElementById('linkDistRange');
  var distLabel = document.getElementById('linkDistLabel');
  if (distRange) {
    distRange.addEventListener('input', function () {
      linkDist = parseInt(distRange.value, 10);
      if (distLabel) distLabel.textContent = String(linkDist);
      drawFrame();
    });
  }

  // Pause automatically when browser tab is hidden
  document.addEventListener('visibilitychange', syncLoop);
  document.addEventListener('dnc:prefs-change', function () {
    syncLoop();
    drawFrame();
  });

  var resizeTimer;
  window.addEventListener('resize', function () {
    window.clearTimeout(resizeTimer);
    resizeTimer = window.setTimeout(resize, 150);
  });

  resize();
  syncLoop();
})();
