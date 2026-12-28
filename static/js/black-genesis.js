/* ==========================================================================
   DARK CODEX: BLACK GENESIS — Frontend State Controller + Digital Eye
   - Reads real backend data from /api/codex/status, /api/engine/logs
   - The digital eye state follows real engine / chat activity
   - No random or fake metrics. Missing data shows N/A.
   - Performance: DPR cap, frame cap, tab-hide pause, low-power and reduced motion support.
   ========================================================================== */

(function () {
  'use strict';

  var POLL_MS = 4000;
  var RECONNECT_MIN_MS = 2000;
  var RECONNECT_MAX_MS = 10000;

  var state = {
    online: false,
    data: null,
    logs: [],
    logLevel: 'all',
    logSearch: '',
    autoscroll: true,
    transient: null,        // 'PROCESSING' | 'SUCCESS' | 'ERROR' | null
    transientUntil: 0,
    termStatus: '',
    eyeState: 'UNKNOWN',
    moduleSignature: '',
    reconnectDelay: RECONNECT_MIN_MS,
    pollTimer: null,
    logTimer: null,
    started: false
  };

  /* ---------------------------------------------------------------------
   * Helpers
   * ------------------------------------------------------------------- */

  function esc(str) {
    return String(str === null || str === undefined ? '' : str)
      .replace(/&/g, '&amp;')
      .replace(/</g, '&lt;')
      .replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;');
  }

  function setText(id, value) {
    var el = document.getElementById(id);
    if (el) el.textContent = (value === null || value === undefined || value === '') ? 'N/A' : String(value);
  }

  function formatUptime(sec) {
    if (sec === null || sec === undefined || isNaN(Number(sec))) return 'N/A';
    var s = Math.max(0, Math.floor(Number(sec)));
    var d = Math.floor(s / 86400);
    var h = Math.floor((s % 86400) / 3600);
    var m = Math.floor((s % 3600) / 60);
    var r = s % 60;
    if (d > 0) return d + 'd ' + h + 'h ' + m + 'm';
    if (h > 0) return h + 'h ' + m + 'm';
    if (m > 0) return m + 'm ' + r + 's';
    return r + 's';
  }

  function timeShort(iso) {
    if (!iso) return '--:--:--';
    return String(iso).slice(11, 19) || '--:--:--';
  }

  function lsGet(key, fallback) {
    try {
      var raw = localStorage.getItem(key);
      if (raw !== null) return raw;
    } catch (e) {}
    return fallback;
  }

  function lsSet(key, value) {
    try { localStorage.setItem(key, String(value)); } catch (e) {}
  }

  // Cross-page chat activity flag, written by ascension-chat.js during a real AI run.
  function chatIsProcessing() {
    try {
      var raw = localStorage.getItem('dnc_chat_processing');
      if (!raw) return false;
      var flag = JSON.parse(raw);
      return Boolean(flag && flag.active && flag.until && Date.now() < Number(flag.until));
    } catch (e) {
      return false;
    }
  }

  /* ---------------------------------------------------------------------
   * Digital Eye (Canvas 2D — no external dependency)
   * ------------------------------------------------------------------- */

  function EyeRenderer(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.stage = canvas.parentElement;
    this.panel = document.getElementById('bgEyePanel');
    this.w = 600;
    this.h = 440;
    this.dpr = 1;
    this.particles = [];
    this.bolts = [];
    this.rings = [];
    this.raf = null;
    this.last = 0;
    this.pointer = { x: 0.5, y: 0.5 };
    this.bound = false;

    this.init();
  }

  EyeRenderer.prototype.state = function () {
    return state.eyeState;
  };

  EyeRenderer.prototype.lowPerf = function () {
    var root = document.documentElement;
    return root.getAttribute('data-perf') === 'low';
  };

  EyeRenderer.prototype.reducedMotion = function () {
    var root = document.documentElement;
    if (root.getAttribute('data-motion') === 'reduced') return true;
    return Boolean(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
  };

  EyeRenderer.prototype.targetFps = function () {
    // Low Performance Mode: fewer frames per second, fewer particles, simpler eye.
    if (this.lowPerf()) return 12;
    return 30;
  };

  EyeRenderer.prototype.init = function () {
    var self = this;
    this.resize();
    this.bindInput();
    var onResize = function () {
      window.clearTimeout(self._resizeTimer);
      self._resizeTimer = window.setTimeout(function () {
        self.resize();
        self.draw(0);
      }, 150);
    };
    window.addEventListener('resize', onResize);
    document.addEventListener('visibilitychange', function () { self.syncLoop(); });
    document.addEventListener('dnc:prefs-change', function () {
      self.resize();
      self.draw(0);
      self.syncLoop();
    });
  };

  EyeRenderer.prototype.bindInput = function () {
    var self = this;
    if (this.bound) return;
    this.bound = true;
    var stage = this.stage;
    stage.addEventListener('pointermove', function (ev) {
      if (self.lowPerf()) return; // Low Performance Mode: no pointer parallax work.
      var rect = stage.getBoundingClientRect();
      if (!rect.width || !rect.height) return;
      self.pointer.x = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
      self.pointer.y = Math.max(0, Math.min(1, (ev.clientY - rect.top) / rect.height));
    });
    stage.addEventListener('pointerleave', function () {
      self.pointer.x = 0.5;
      self.pointer.y = 0.5;
    });
  };

  EyeRenderer.prototype.resize = function () {
    if (!this.stage) return;
    var rect = this.stage.getBoundingClientRect();
    if (!rect.width || !rect.height) return;
    this.w = Math.max(240, rect.width);
    this.h = Math.max(240, rect.height);
    var cap = this.lowPerf() ? 1 : 1.5;
    this.dpr = Math.min(window.devicePixelRatio || 1, cap);
    this.canvas.width = Math.round(this.w * this.dpr);
    this.canvas.height = Math.round(this.h * this.dpr);
    this.ctx.setTransform(this.dpr, 0, 0, this.dpr, 0, 0);
    this.buildParticles();
  };

  EyeRenderer.prototype.buildParticles = function () {
    var count = this.lowPerf() ? 12 : 64;
    this.particles = [];
    for (var i = 0; i < count; i++) {
      var a = Math.random() * Math.PI * 2;
      var r = 0.2 + Math.random() * 0.62;
      this.particles.push({
        angle: a,
        radius: r,
        speed: (Math.random() - 0.5) * 0.0022,
        drift: 0.0004 + Math.random() * 0.0012,
        size: 0.5 + Math.random() * 1.6,
        hue: Math.random() < 0.75 ? 'purple' : 'blue',
        phase: Math.random() * Math.PI * 2
      });
    }
    // Holographic HUD tick rings
    this.rings = [];
    var ringCount = 3;
    for (var k = 0; k < ringCount; k++) {
      this.rings.push({
        radius: 0.86 + k * 0.1,
        speed: [0.22, -0.32, 0.14][k],
        segments: [3, 5, 8][k],
        gap: [0.26, 0.16, 0.1][k],
        width: [1.6, 1, 1.4][k]
      });
    }
  };

  EyeRenderer.prototype.palette = function () {
    var s = this.state();
    if (s === 'ERROR') {
      return { main: '#FF1744', soft: '255, 23, 68', accent: '#ff6b6b', glow: 'rgba(255,23,68,' };
    }
    if (s === 'SUCCESS') {
      return { main: '#00FF9C', soft: '0, 255, 156', accent: '#7dffc8', glow: 'rgba(0,255,156,' };
    }
    if (s === 'LEARNING') {
      return { main: '#B026FF', soft: '176, 38, 255', accent: '#00D9FF', glow: 'rgba(0,217,255,' };
    }
    if (s === 'PROCESSING') {
      return { main: '#B026FF', soft: '176, 38, 255', accent: '#00D9FF', glow: 'rgba(176,38,255,' };
    }
    if (s === 'OFFLINE') {
      return { main: '#5a4d74', soft: '90, 77, 116', accent: '#4b4160', glow: 'rgba(90,77,116,' };
    }
    if (s === 'UNKNOWN') {
      return { main: '#7a6f92', soft: '122, 111, 146', accent: '#8a80a0', glow: 'rgba(122,111,146,' };
    }
    // IDLE
    return { main: '#8B00FF', soft: '139, 0, 255', accent: '#B026FF', glow: 'rgba(139,0,255,' };
  };

  EyeRenderer.prototype.speedFactor = function () {
    var s = this.state();
    if (s === 'PROCESSING') return 3.2;
    if (s === 'LEARNING') return 1.8;
    if (s === 'ERROR') return 2.6;
    if (s === 'SUCCESS') return 2.4;
    if (s === 'OFFLINE') return 0.12;
    if (s === 'UNKNOWN') return 0.5;
    return 1;
  };

  EyeRenderer.prototype.draw = function (t) {
    var ctx = this.ctx;
    var w = this.w, h = this.h;
    var cx = w / 2, cy = h / 2;
    var minDim = Math.min(w, h);
    var pal = this.palette();
    var s = this.state();
    var time = (t || 0) / 1000;
    var sf = this.speedFactor();
    var low = this.lowPerf();

    ctx.clearRect(0, 0, w, h);

    // 1. Deep space vortex background
    var bg = ctx.createRadialGradient(cx, cy, minDim * 0.05, cx, cy, minDim * 0.75);
    bg.addColorStop(0, pal.glow + (s === 'OFFLINE' ? '0.04)' : '0.2)'));
    bg.addColorStop(0.45, pal.glow + '0.06)');
    bg.addColorStop(1, 'rgba(5,5,8,0)');
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, w, h);

    // 2. Cosmic particles (orbiting + subtle drift)
    for (var i = 0; i < this.particles.length; i++) {
      var p = this.particles[i];
      p.angle += p.speed * sf * (low ? 1.6 : 1);
      p.radius += Math.sin(time * 0.4 + p.phase) * 0.00025 * sf;
      if (p.radius > 0.94) p.radius = 0.2;
      if (p.radius < 0.16) p.radius = 0.94;
      var px = cx + Math.cos(p.angle) * p.radius * minDim * 0.62;
      var py = cy + Math.sin(p.angle) * p.radius * minDim * 0.5;
      var tw = 0.35 + 0.35 * Math.sin(time * 1.4 * sf + p.phase);
      ctx.beginPath();
      ctx.arc(px, py, p.size, 0, Math.PI * 2);
      if (p.hue === 'blue') {
        ctx.fillStyle = 'rgba(0, 217, 255, ' + (tw * (s === 'OFFLINE' ? 0.25 : 0.8)).toFixed(3) + ')';
      } else {
        ctx.fillStyle = 'rgba(176, 38, 255, ' + (tw * (s === 'OFFLINE' ? 0.25 : 0.85)).toFixed(3) + ')';
      }
      ctx.fill();
    }

    // 3. Rotating holographic HUD arcs
    var ringRnd = low ? 1 : 3;
    for (var r = 0; r < Math.min(ringRnd, this.rings.length); r++) {
      var ring = this.rings[r];
      var radius = ring.radius * minDim * 0.42;
      var rot = time * ring.speed * sf;
      ctx.save();
      ctx.translate(cx, cy);
      ctx.rotate(rot);
      ctx.strokeStyle = r === 0
        ? 'rgba(' + pal.soft + ', ' + (s === 'OFFLINE' ? '0.18' : '0.55') + ')'
        : 'rgba(' + pal.soft + ', ' + (s === 'OFFLINE' ? '0.1' : '0.28') + ')';
      ctx.lineWidth = ring.width;
      var step = (Math.PI * 2) / ring.segments;
      for (var sg = 0; sg < ring.segments; sg++) {
        var start = sg * step;
        var end = start + step * (1 - ring.gap);
        ctx.beginPath();
        ctx.arc(0, 0, radius, start, end);
        ctx.stroke();
        // tick marks
        ctx.beginPath();
        ctx.moveTo(Math.cos(start) * (radius - 5), Math.sin(start) * (radius - 5));
        ctx.lineTo(Math.cos(start) * (radius + 5), Math.sin(start) * (radius + 5));
        ctx.strokeStyle = 'rgba(' + pal.soft + ', 0.35)';
        ctx.lineWidth = 1;
        ctx.stroke();
      }
      ctx.restore();
    }

    // 4. Concentric energy rings (breathing)
    var pulse = 0.5 + 0.5 * Math.sin(time * (1.1 * sf));
    var ringBase = minDim * 0.3;
    var energyLevels = [1, 1.16, 1.34];
    for (var e = 0; e < energyLevels.length; e++) {
      var er = ringBase * energyLevels[e] + pulse * 3 * (e + 1);
      ctx.beginPath();
      ctx.arc(cx, cy, er, 0, Math.PI * 2);
      ctx.strokeStyle = 'rgba(' + pal.soft + ', ' + (0.34 - e * 0.09) + ')';
      ctx.lineWidth = e === 0 ? 2 : 1;
      ctx.stroke();
    }

    // 5. Reactive neural connections (ring nodes to iris)
    if (!low) {
      var nodeCount = s === 'LEARNING' ? 14 : 9;
      for (var n = 0; n < nodeCount; n++) {
        var na = (n / nodeCount) * Math.PI * 2 + time * 0.25 * sf;
        var nr = ringBase * 1.34;
        var nx = cx + Math.cos(na) * nr;
        var ny = cy + Math.sin(na) * nr;
        var pulseNode = 0.4 + 0.6 * Math.abs(Math.sin(time * 1.7 * sf + n));
        var hotspot = pal.accent;
        ctx.beginPath();
        ctx.moveTo(nx, ny);
        ctx.lineTo(cx + Math.cos(na + 0.45) * ringBase * 0.5, cy + Math.sin(na + 0.45) * ringBase * 0.5);
        ctx.strokeStyle = (s === 'LEARNING' || s === 'PROCESSING')
          ? 'rgba(0, 217, 255, ' + (0.12 + pulseNode * 0.22).toFixed(3) + ')'
          : 'rgba(' + pal.soft + ', ' + (0.08 + pulseNode * 0.16).toFixed(3) + ')';
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.beginPath();
        ctx.arc(nx, ny, 2 + pulseNode * 1.4, 0, Math.PI * 2);
        ctx.fillStyle = hotspot;
        ctx.globalAlpha = s === 'OFFLINE' ? 0.2 : 0.75;
        ctx.fill();
        ctx.globalAlpha = 1;
      }
    }

    // 6. Electric discharges (only when active states)
    if (!low && (s === 'PROCESSING' || s === 'ERROR' || s === 'LEARNING' || s === 'SUCCESS' || s === 'IDLE')) {
      if (Math.random() < (s === 'PROCESSING' ? 0.28 : s === 'ERROR' ? 0.34 : 0.1)) {
        this.spawnBolt(cx, cy, minDim, pal);
      }
    }
    for (var b = this.bolts.length - 1; b >= 0; b--) {
      var bolt = this.bolts[b];
      bolt.life -= 1 / 60 * sf;
      if (bolt.life <= 0) { this.bolts.splice(b, 1); continue; }
      ctx.beginPath();
      ctx.strokeStyle = bolt.color;
      ctx.lineWidth = bolt.width;
      ctx.globalAlpha = Math.max(0, bolt.life);
      for (var k = 0; k < bolt.points.length - 1; k++) {
        if (k === 0) ctx.moveTo(bolt.points[k].x, bolt.points[k].y);
        else ctx.lineTo(bolt.points[k].x, bolt.points[k].y);
      }
      ctx.stroke();
      ctx.globalAlpha = 1;
    }

    // 7. Dynamic halo behind the eye
    var halo = ctx.createRadialGradient(cx, cy, minDim * 0.04, cx, cy, minDim * 0.3);
    halo.addColorStop(0, 'rgba(' + pal.soft + ', ' + (s === 'OFFLINE' ? 0.22 : (0.55 + pulse * 0.18)).toFixed(3) + ')');
    halo.addColorStop(0.55, pal.glow + '0.16)');
    halo.addColorStop(1, 'rgba(5,5,8,0)');
    ctx.fillStyle = halo;
    ctx.beginPath();
    ctx.arc(cx, cy, minDim * 0.36, 0, Math.PI * 2);
    ctx.fill();

    // 8. The Eye — outer sclera/iris body
    var gx = low ? 0 : (this.pointer.x - 0.5) * minDim * 0.022;
    var gy = low ? 0 : (this.pointer.y - 0.5) * minDim * 0.016;
    var eyeX = cx + gx;
    var eyeY = cy + gy;
    var irisR = minDim * 0.215 + pulse * 2.2;

    // Outer almond contour
    ctx.save();
    ctx.strokeStyle = 'rgba(' + pal.soft + ', ' + (s === 'OFFLINE' ? '0.22' : '0.7') + ')';
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.ellipse(cx, cy, minDim * 0.42, minDim * 0.265, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.strokeStyle = 'rgba(' + pal.soft + ', 0.2)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.ellipse(cx, cy, minDim * 0.445, minDim * 0.29, 0, 0, Math.PI * 2);
    ctx.stroke();
    ctx.restore();

    // Iris
    var iris = ctx.createRadialGradient(eyeX, eyeY, irisR * 0.08, eyeX, eyeY, irisR);
    iris.addColorStop(0, s === 'OFFLINE' ? 'rgba(60,50,80,0.6)' : 'rgba(' + pal.soft + ', 0.95)');
    iris.addColorStop(0.42, s === 'OFFLINE' ? 'rgba(34,28,48,0.85)' : 'rgba(50,6,90,0.96)');
    iris.addColorStop(0.8, s === 'OFFLINE' ? 'rgba(16,12,24,0.95)' : 'rgba(16,4,34,0.98)');
    iris.addColorStop(1, '#050508');
    ctx.beginPath();
    ctx.arc(eyeX, eyeY, irisR, 0, Math.PI * 2);
    ctx.fillStyle = iris;
    ctx.fill();

    // Iris glowing rim
    ctx.beginPath();
    ctx.arc(eyeX, eyeY, irisR, 0, Math.PI * 2);
    ctx.strokeStyle = 'rgba(' + pal.soft + ', ' + (s === 'OFFLINE' ? '0.3' : '0.9') + ')';
    ctx.lineWidth = 2.4;
    ctx.shadowColor = 'rgba(' + pal.soft + ', 0.85)';
    ctx.shadowBlur = this.lowPerf() ? 0 : (s === 'OFFLINE' ? 0 : 18);
    ctx.stroke();
    ctx.shadowBlur = 0;

    // Layered cosmic iris: outer magenta/blue ring (organic, multi-hue)
    if (!low && s !== 'OFFLINE') {
      ctx.beginPath();
      ctx.arc(eyeX, eyeY, irisR * 1.04, 0, Math.PI * 2);
      ctx.strokeStyle = 'rgba(0, 217, 255, 0.35)';
      ctx.lineWidth = 1.2;
      ctx.shadowColor = 'rgba(0, 217, 255, 0.6)';
      ctx.shadowBlur = 12;
      ctx.stroke();
      ctx.shadowBlur = 0;
    }

    // Iris radial fibers
    var fibers = low ? 12 : 44;
    for (var f = 0; f < fibers; f++) {
      var fa = (f / fibers) * Math.PI * 2 + time * 0.06 * sf;
      var inner = irisR * (0.56 + 0.06 * Math.sin(time * 1.3 * sf + f));
      var outer = irisR * 0.94;
      ctx.beginPath();
      ctx.moveTo(eyeX + Math.cos(fa) * inner, eyeY + Math.sin(fa) * inner);
      ctx.lineTo(eyeX + Math.cos(fa) * outer, eyeY + Math.sin(fa) * outer);
      ctx.strokeStyle = 'rgba(' + pal.soft + ', ' + (s === 'OFFLINE' ? '0.1' : '0.3') + ')';
      ctx.lineWidth = 1;
      ctx.stroke();
    }

    // Vertical glowing slit pupil
    var pupilW = irisR * (s === 'PROCESSING' ? 0.085 + 0.02 * Math.sin(time * 9) : 0.12 + 0.015 * Math.sin(time * 2.4 * sf));
    var pupilH = irisR * (s === 'PROCESSING' ? 0.76 : 0.7 + 0.04 * Math.sin(time * 1.8 * sf));
    ctx.save();
    ctx.beginPath();
    ctx.ellipse(eyeX, eyeY, pupilW, pupilH, 0, 0, Math.PI * 2);
    var pg = ctx.createRadialGradient(eyeX, eyeY, 0, eyeX, eyeY, pupilH);
    pg.addColorStop(0, s === 'OFFLINE' ? '#a9a0bd' : pal.accent);
    pg.addColorStop(0.45, s === 'OFFLINE' ? '#4b4160' : pal.main);
    pg.addColorStop(1, '#050508');
    ctx.fillStyle = pg;
    ctx.fill();
    ctx.shadowColor = pal.main;
    ctx.shadowBlur = low ? 0 : (s === 'OFFLINE' ? 0 : (s === 'PROCESSING' ? 30 : 20));
    ctx.strokeStyle = s === 'OFFLINE' ? 'rgba(169,160,189,0.35)' : 'rgba(' + pal.soft + ', 0.95)';
    ctx.lineWidth = 1.6;
    ctx.stroke();
    ctx.restore();
    ctx.shadowBlur = 0;

    // Inner bright core line inside pupil (vertical energy slit)
    ctx.save();
    ctx.beginPath();
    var coreH = pupilH * (0.55 + 0.18 * pulse);
    ctx.moveTo(eyeX, eyeY - coreH);
    ctx.lineTo(eyeX, eyeY + coreH);
    ctx.strokeStyle = s === 'OFFLINE' ? 'rgba(169,160,189,0.3)' : pal.accent;
    ctx.lineWidth = 2;
    ctx.shadowColor = pal.accent;
    ctx.shadowBlur = low ? 0 : 16;
    ctx.stroke();
    ctx.restore();
    ctx.shadowBlur = 0;

    // 9. Success shockwave
    if (s === 'SUCCESS') {
      var wave = (time % 1.6) / 1.6;
      ctx.beginPath();
      ctx.arc(cx, cy, ringBase * 0.6 + wave * minDim * 0.4, 0, Math.PI * 2);
      ctx.strokeStyle = 'rgba(0, 255, 156, ' + (0.55 * (1 - wave)).toFixed(3) + ')';
      ctx.lineWidth = 2.4;
      ctx.stroke();
    }

    // 10. HUD crosshair ticks
    ctx.save();
    ctx.translate(cx, cy);
    ctx.strokeStyle = 'rgba(' + pal.soft + ', ' + (s === 'OFFLINE' ? '0.12' : '0.35') + ')';
    ctx.lineWidth = 1;
    var tickR = ringBase * 1.5;
    for (var q = 0; q < 4; q++) {
      var ang = q * Math.PI / 2 + time * 0.05;
      ctx.beginPath();
      ctx.moveTo(Math.cos(ang) * (tickR - 8), Math.sin(ang) * (tickR - 8));
      ctx.lineTo(Math.cos(ang) * (tickR + 8), Math.sin(ang) * (tickR + 8));
      ctx.stroke();
    }
    ctx.restore();
  };

  EyeRenderer.prototype.spawnBolt = function (cx, cy, minDim, pal) {
    var angle = Math.random() * Math.PI * 2;
    var startR = minDim * (0.15 + Math.random() * 0.1);
    var endR = minDim * (0.36 + Math.random() * 0.2);
    var points = [];
    var steps = 6 + Math.floor(Math.random() * 4);
    for (var i = 0; i <= steps; i++) {
      var t = i / steps;
      var r = startR + (endR - startR) * t;
      var jitter = (Math.random() - 0.5) * 14 * (1 - Math.abs(t - 0.5));
      var a = angle + jitter / Math.max(40, r);
      points.push({ x: cx + Math.cos(a) * r, y: cy + Math.sin(a) * r });
    }
    this.bolts.push({
      points: points,
      life: 1,
      width: 0.8 + Math.random() * 1.2,
      color: pal.accent
    });
    if (this.bolts.length > 10) this.bolts.shift();
  };

  EyeRenderer.prototype.syncLoop = function () {
    var self = this;
    var reduced = this.reducedMotion();
    var shouldRun = !document.hidden && !reduced;
    if (shouldRun && !this.raf) {
      this.last = 0;
      var loop = function (ts) {
        if (document.hidden || self.reducedMotion()) {
          self.raf = null;
          return;
        }
        var interval = 1000 / self.targetFps();
        if (!self.last || ts - self.last >= interval) {
          self.last = ts;
          self.draw(ts);
        }
        self.raf = window.requestAnimationFrame(loop);
      };
      this.raf = window.requestAnimationFrame(loop);
    } else if (!shouldRun && this.raf) {
      window.cancelAnimationFrame(this.raf);
      this.raf = null;
    }
    // Reduced motion: show one static frame instead of an empty canvas.
    if (reduced && !document.hidden) {
      this.draw(0);
    }
  };

  /* ---------------------------------------------------------------------
   * State machine
   * ------------------------------------------------------------------- */

  function computeEyeState() {
    var now = Date.now();
    if (state.transient && now < state.transientUntil) return state.transient;
    if (state.transient) state.transient = null;

    if (!state.online) return 'OFFLINE';
    var d = state.data;
    if (!d) return 'UNKNOWN';

    var engineState = (d.engine && d.engine.state) || 'unknown';
    if (engineState === 'failed') return 'ERROR';
    if (engineState === 'degraded') return 'ERROR';
    if (engineState === 'stopped' || engineState === 'shutting_down') return 'UNKNOWN';
    if (engineState !== 'operational') return 'UNKNOWN';

    if (d.processing && d.processing.active) return 'PROCESSING';
    if (chatIsProcessing()) return 'PROCESSING';

    // LEARNING: auto_learn / readers actively processing
    var learningIds = ['neural_evolution', 'deep_void', 'forbidden_vault'];
    var modules = d.modules || [];
    for (var i = 0; i < modules.length; i++) {
      if (learningIds.indexOf(modules[i].id) !== -1 && modules[i].state === 'PROCESSING') {
        return 'LEARNING';
      }
    }
    // Any module failed => error state on the eye
    for (var j = 0; j < modules.length; j++) {
      if (modules[j].state === 'ERROR') return 'ERROR';
    }
    return 'IDLE';
  }

  function applyEyeState() {
    var next = computeEyeState();
    var changed = next !== state.eyeState;
    state.eyeState = next;
    // Avoid redundant DOM writes when the state did not change.
    var panel = document.getElementById('bgEyePanel');
    if (panel && panel.getAttribute('data-eye-state') !== next) panel.setAttribute('data-eye-state', next);
    var label = document.getElementById('bgEyeState');
    if (label && label.textContent !== next) label.textContent = next;
    var chip = document.getElementById('bgEyeStateChipText');
    if (chip && chip.textContent !== next) chip.textContent = next;
    if (changed && eye) {
      eye.draw(performance.now());
      eye.syncLoop();
    }
  }

  var eye = null;

  function triggerTransient(eyeState, durationMs) {
    state.transient = eyeState;
    state.transientUntil = Date.now() + (durationMs || 2200);
    applyEyeState();
    window.setTimeout(function () {
      if (state.transient === eyeState && Date.now() >= state.transientUntil) {
        state.transient = null;
        applyEyeState();
      }
    }, (durationMs || 2200) + 30);
  }

  /* ---------------------------------------------------------------------
   * DOM rendering
   * ------------------------------------------------------------------- */

  function renderCoreMetrics() {
    var d = state.data;
    if (!d || !state.online) {
      ['bgEngineState', 'bgCpuValue', 'bgRamValue', 'bgUptime', 'bgThreads', 'bgActiveTasks',
        'bgModulesCount', 'bgSchedValue', 'bgLastDuration', 'bgLastSuccess', 'bgLastError'].forEach(function (id) {
        setText(id, 'N/A');
      });
      var cpuBarOff = document.getElementById('bgCpuBar');
      var ramBarOff = document.getElementById('bgRamBar');
      if (cpuBarOff) cpuBarOff.style.width = '0%';
      if (ramBarOff) ramBarOff.style.width = '0%';
      var chip = document.getElementById('bgBackendChip');
      if (chip) chip.textContent = 'BACKEND OFFLINE';
      var updOff = document.getElementById('bgCoreUpdated');
      if (updOff) updOff.textContent = '—';
      return;
    }

    var engine = d.engine || {};
    var health = d.health || {};
    var sched = d.scheduler || {};
    var mods = d.modules || [];

    var chip = document.getElementById('bgBackendChip');
    if (chip) chip.textContent = 'BACKEND ONLINE';
    var upd = document.getElementById('bgCoreUpdated');
    if (upd) upd.textContent = d.timestamp ? 'FRISSÍTVE ' + timeShort(d.timestamp) : '—';

    setText('bgEngineState', String(engine.state || 'unknown').toUpperCase());
    var uptimeEl = document.getElementById('bgUptime');
    if (uptimeEl) uptimeEl.textContent = formatUptime(engine.uptime_s);
    setText('bgThreads', engine.thread_count !== null && engine.thread_count !== undefined ? engine.thread_count + ' threads' : 'N/A');

    // CPU
    var cpu = health.cpu_percent;
    var cpuEl = document.getElementById('bgCpuValue');
    var cpuBar = document.getElementById('bgCpuBar');
    if (cpu !== null && cpu !== undefined) {
      if (cpuEl) cpuEl.textContent = Number(cpu).toFixed(1) + ' %';
      if (cpuBar) {
        cpuBar.style.width = Math.min(100, Math.max(0, Number(cpu))) + '%';
        cpuBar.classList.toggle('warn', Number(cpu) >= 85);
      }
    } else {
      if (cpuEl) cpuEl.textContent = 'N/A';
      if (cpuBar) { cpuBar.style.width = '0%'; cpuBar.classList.remove('warn'); }
    }

    // RAM
    var ram = health.memory_used_percent;
    var ramEl = document.getElementById('bgRamValue');
    var ramBar = document.getElementById('bgRamBar');
    var ramFoot = document.getElementById('bgRamFoot');
    if (ram !== null && ram !== undefined) {
      var totalMb = health.memory_total_mb !== null && health.memory_total_mb !== undefined
        ? Math.round(health.memory_total_mb) + ' MB total' : '';
      var rss = health.process_rss_mb !== null && health.process_rss_mb !== undefined
        ? ' · App ' + Number(health.process_rss_mb).toFixed(1) + ' MB' : '';
      if (ramEl) ramEl.textContent = Number(ram).toFixed(1) + ' %';
      if (ramBar) {
        ramBar.style.width = Math.min(100, Math.max(0, Number(ram))) + '%';
        ramBar.classList.toggle('warn', health.low_memory_warning === true || Number(ram) >= 90);
      }
      if (ramFoot) ramFoot.textContent = [totalMb, rss.trim()].filter(Boolean).join(' · ') || '—';
    } else {
      if (ramEl) ramEl.textContent = 'N/A';
      if (ramBar) ramBar.style.width = '0%';
      if (ramFoot) ramFoot.textContent = 'OS RAM metric unavailable';
    }

    // Active processes / tasks (running tasks + scheduled background tasks)
    var runningTasks = (d.processing && d.processing.active_tasks) || [];
    var scheduledTasks = (d.processing && d.processing.scheduled_tasks) || sched.active_tasks || [];
    var activeCount = sched.active_count !== null && sched.active_count !== undefined ? sched.active_count : 'N/A';
    var tasksEl = document.getElementById('bgActiveTasks');
    if (tasksEl) {
      tasksEl.textContent = String(activeCount);
    }
    var tasksFoot = document.getElementById('bgActiveTasksFoot');
    if (tasksFoot) {
      tasksFoot.textContent = runningTasks.length
        ? 'Fut: ' + runningTasks.slice(0, 3).join(', ')
        : (scheduledTasks.length ? 'Ütemezett: ' + scheduledTasks.slice(0, 2).join(', ') : 'Nincs aktív feldolgozás');
    }

    // Modules count
    var totalMods = mods.length;
    var opMods = 0;
    mods.forEach(function (m) { if (m.state === 'OPERATIONAL' || m.state === 'PROCESSING') opMods++; });
    setText('bgModulesCount', opMods + ' / ' + totalMods);
    setText('bgModulesFoot', String(d.module_counts && d.module_counts.operational !== undefined ? d.module_counts.operational : 'N/A') + ' engine operational');

    // Scheduler totals / processing time
    var runs = sched.total_executed !== null && sched.total_executed !== undefined ? sched.total_executed : 'N/A';
    var fails = sched.total_failed !== null && sched.total_failed !== undefined ? sched.total_failed : 'N/A';
    setText('bgSchedValue', runs + ' runs · ' + fails + ' errors');
    var ld = sched.last_duration_ms;
    setText('bgLastDuration', (ld !== null && ld !== undefined) ? String(ld) + ' ms' : 'N/A');

    // Last success / last error from real engine logs
    var ls = d.last_success;
    var le = d.last_error;
    var lsEl = document.getElementById('bgLastSuccess');
    if (lsEl) {
      if (ls) {
        lsEl.textContent = (ls.message || '') + (ls.timestamp ? ' (' + timeShort(ls.timestamp) + ')' : '');
        lsEl.title = 'source: ' + (ls.source || '—');
      } else {
        lsEl.textContent = 'N/A';
      }
    }
    var leEl = document.getElementById('bgLastError');
    if (leEl) {
      if (le) {
        leEl.textContent = (le.message || '') + (le.timestamp ? ' (' + timeShort(le.timestamp) + ')' : '');
        leEl.title = 'source: ' + (le.source || '—');
      } else {
        leEl.textContent = 'N/A';
      }
    }
  }

  /* ---------------------------------------------------------------------
   * Dense layout panels (hero side cards, entity badge, metrics, sparklines)
   * All values come from real backend snapshots. Missing data shows N/A.
   * ------------------------------------------------------------------- */

  var samples = { cpu: [], ram: [], exec: [], disk: [], net: [] };
  var SAMPLE_MAX = 30;
  var RATE_MAX = 30; // MB/s history cap

  function pushPercentSample(arr, value) {
    if (value === null || value === undefined || isNaN(Number(value))) return;
    arr.push(Math.max(0, Math.min(100, Number(value))));
    if (arr.length > SAMPLE_MAX) arr.shift();
  }

  function renderSpark(id, arr) {
    var svg = document.getElementById(id);
    if (!svg) return;
    var line = svg.querySelector('polyline');
    var area = svg.querySelector('polygon');
    if (!line) return;
    if (!arr.length) {
      line.setAttribute('points', '');
      if (area) area.setAttribute('points', '');
      return;
    }
    var h = 26;
    var w = 100;
    var points = arr.map(function (v, i) {
      var x = arr.length === 1 ? 0 : (i / (arr.length - 1)) * w;
      return x.toFixed(2) + ',' + (h - (v / 100) * h).toFixed(2);
    });
    if (arr.length === 1) points.push('100,' + (h - (arr[0] / 100) * h).toFixed(2));
    line.setAttribute('points', points.join(' '));
    if (area) area.setAttribute('points', points.concat(['100,' + h, '0,' + h]).join(' '));
  }

  // Live line chart for rate series in MB/s. Scales to the sampled maximum.
  function renderSparkMbps(id, arr) {
    var svg = document.getElementById(id);
    if (!svg) return;
    var line = svg.querySelector('polyline');
    var area = svg.querySelector('polygon');
    if (!line) return;
    if (!arr.length) {
      line.setAttribute('points', '');
      if (area) area.setAttribute('points', '');
      return;
    }
    var h = 26;
    var w = 100;
    var peak = Math.max.apply(null, arr.concat([1]));
    var points = arr.map(function (v, i) {
      var x = arr.length === 1 ? 0 : (i / (arr.length - 1)) * w;
      return x.toFixed(2) + ',' + (h - (Math.max(0, v) / peak) * h * 0.9).toFixed(2);
    });
    if (arr.length === 1) points.push('100,' + (h - (Math.max(0, arr[0]) / peak) * h * 0.9).toFixed(2));
    line.setAttribute('points', points.join(' '));
    if (area) area.setAttribute('points', points.concat(['100,' + h, '0,' + h]).join(' '));
  }

  function pushRateSample(arr, value) {
    if (value === null || value === undefined || isNaN(Number(value))) return;
    arr.push(Math.max(0, Number(value)));
    if (arr.length > SAMPLE_MAX) arr.shift();
  }

  // Real scheduler throughput: executed runs per minute over the sampled window.
  function computeRatePerMinute(total) {
    if (total === null || total === undefined || isNaN(Number(total))) return null;
    var value = Number(total);
    var list = samples.exec;
    var last = list[list.length - 1];
    if (!last || last.exec !== value) list.push({ t: Date.now(), exec: value });
    while (list.length > 40) list.shift();
    if (list.length < 2) return null;
    var span = (list[list.length - 1].t - list[0].t) / 60000;
    if (span < 0.05) return null;
    return Math.max(0, (list[list.length - 1].exec - list[0].exec) / span);
  }

  function learningState(mods) {
    var learningIds = ['neural_evolution', 'deep_void', 'forbidden_vault'];
    for (var i = 0; i < mods.length; i++) {
      if (learningIds.indexOf(mods[i].id) !== -1 && mods[i].state === 'PROCESSING') return 'Folyamatban';
    }
    return 'Készenlét';
  }

  function renderDensePanels() {
    var d = state.data;
    var online = Boolean(state.online && d);
    var health = online ? (d.health || {}) : {};
    var engine = online ? (d.engine || {}) : {};
    var sched = online ? (d.scheduler || {}) : {};
    var mods = online ? (d.modules || []) : [];
    var counts = online ? (d.module_counts || {}) : {};

    // Neural entity badge: green only with a real online backend.
    var entityBadge = document.getElementById('bgEntityBadge');
    var entityState = !online ? 'OFFLINE' : (isDegradedPayload(d) ? 'DEGRADED' : 'ONLINE');
    if (entityBadge) entityBadge.setAttribute('data-state', entityState.toLowerCase());
    setText('bgEntityState', entityState);

    // System status rail: derived from real engine and module state.
    var moduleErrors = mods.filter(function (m) { return m.state === 'ERROR'; }).length;
    var statusKind = !online ? 'offline' : (isDegradedPayload(d) || moduleErrors > 0 ? 'degraded' : 'stable');
    var badge = document.getElementById('bgSystemStatus');
    if (badge) badge.setAttribute('data-status', statusKind);
    setText('bgSystemStatusText', !online ? 'OFFLINE' : (statusKind === 'degraded' ? 'FIGYELMEZTETÉS' : 'STABIL'));
    setText('bgStatProcess', sched.active_count !== null && sched.active_count !== undefined ? sched.active_count : 'N/A');
    setText('bgStatErrors', sched.total_failed !== null && sched.total_failed !== undefined ? sched.total_failed : 'N/A');
    setText('bgStatModules', moduleErrors + ' hiba');

    // Module section title count.
    var total = mods.length || 9;
    var operational = mods.filter(function (m) { return m.state === 'OPERATIONAL' || m.state === 'PROCESSING'; }).length;
    setText('bgModuleCountTitle', online ? (operational + '/' + total) : ('— / —'));

    // Mode, learning and real throughput.
    var rawMode = String(engine.state || '').toLowerCase();
    var modeLabel = {
      operational: 'Operational', degraded: 'Degraded', starting: 'Indítás',
      stopping: 'Leállítás', stopped: 'Leállítva', failed: 'Hiba', shutting_down: 'Leállítás'
    }[rawMode] || (rawMode ? rawMode.toUpperCase() : 'N/A');
    setText('bgCoreMode', online ? modeLabel : 'N/A');
    setText('bgLearningState', online ? learningState(mods) : 'N/A');

    var rate = online ? computeRatePerMinute(sched.total_executed) : null;
    setText('bgProcessingRate', rate === null ? 'N/A' : rate.toFixed(1) + ' / perc');

    // CPU / RAM history: real samples only, cleared when the backend goes away.
    if (!online) {
      samples.cpu.length = 0;
      samples.ram.length = 0;
      samples.exec.length = 0;
      samples.disk.length = 0;
      samples.net.length = 0;
    } else {
      pushPercentSample(samples.cpu, health.cpu_percent);
      pushPercentSample(samples.ram, health.memory_used_percent);
      pushPercentSample(samples.disk, health.disk_used_percent);
      pushRateSample(samples.net, health.net_io_mb_s);
    }
    renderSpark('bgCpuSpark', samples.cpu);
    renderSpark('bgSysCpuSpark', samples.cpu);
    renderSpark('bgRamSpark', samples.ram);
    renderSpark('bgMxCpuSpark', samples.cpu);
    renderSpark('bgMxRamSpark', samples.ram);
    renderSpark('bgMxDiskSpark', samples.disk);
    renderSparkMbps('bgMxNetSpark', samples.net);

    var cpu = health.cpu_percent;
    var ram = health.memory_used_percent;
    var diskPct = health.disk_used_percent;
    var netIo = health.net_io_mb_s;
    setText('bgSysCpu', (cpu === null || cpu === undefined) ? 'N/A' : Number(cpu).toFixed(1) + ' %');
    setText('bgMxCpuVal', (cpu === null || cpu === undefined) ? 'N/A' : Number(cpu).toFixed(1) + ' %');
    setText('bgMxRamVal', (ram === null || ram === undefined) ? 'N/A' : Number(ram).toFixed(1) + ' %');
    // Real OS counters only; missing counters stay N/A.
    setText('bgMxDiskVal', (diskPct === null || diskPct === undefined) ? 'N/A' : Number(diskPct).toFixed(1) + ' %');
    setText('bgMxNetVal', (netIo === null || netIo === undefined) ? 'N/A' : Number(netIo).toFixed(2) + ' MB/s');
  }

  function renderModules() {
    var grid = document.getElementById('bgModuleGrid');
    if (!grid) return;
    var urls = window.BG_MODULE_URLS || {};
    var mods = (state.online && state.data && state.data.modules) || [];
    var sig = JSON.stringify(mods.map(function (m) {
      return [m.id, m.state, m.activity, m.raw_state, m.phase, m.category, m.implemented, m.detail, m.last_error, m.error_count];
    })) + (state.online ? '|online' : '|offline');
    if (sig === state.moduleSignature && grid.children.length) return;
    state.moduleSignature = sig;
    grid.innerHTML = '';

    if (!mods.length) {
      // Backend offline or module list unavailable: render honest UNKNOWN placeholders
      var fallback = [
        ['black_core', 'BLACK CORE', 'Neurális mag', 'Neurális mag (core)', 'neural_core', 'neural'],
        ['shadow_archive', 'SHADOW ARCHIVE', 'Árnyékmemória', 'Árnyékmemória (storage)', 'shadow_memory', 'memory'],
        ['codex_engine', 'CODEX ENGINE', 'Kódintelligencia', 'Kódintelligencia (cognition)', 'code_intelligence', 'code'],
        ['obsidian_shield', 'OBSIDIAN SHIELD', 'Sötét pajzs', 'Sötét pajzs (security)', 'dark_shield', 'shield'],
        ['deep_void', 'DEEP VOID', 'Mély olvasó', 'Mély olvasó (analysis)', 'deep_reader', 'reader'],
        ['phantom_matrix', 'PHANTOM MATRIX', 'Szimulációs motor', 'Szimulációs motor (simulation)', 'simulation_engine_page', 'sim'],
        ['neural_evolution', 'NEURAL EVOLUTION', 'Automatikus tanulás', 'Automatikus tanulás (evolution)', 'auto_learn', 'autolearn'],
        ['forbidden_vault', 'FORBIDDEN VAULT', 'Tudástároló', 'Tudástároló (knowledge)', 'knowledge_vault', 'vault'],
        ['black_box', 'BLACK BOX', 'Rendszernaplók', 'Rendszernaplók (logs)', 'system_logs', 'logs']
      ];
      fallback.forEach(function (row) {
        grid.appendChild(buildModuleCard({
          id: row[0], name: row[1], subtitle: row[2], description: row[3], state: 'UNKNOWN',
          raw_state: 'unavailable', endpoint: row[4], iconKey: row[5],
          detail: 'Backend állapot nem elérhető.', activity: 'idle', last_error: null, error_count: 0
        }, urls));
      });
      return;
    }

    var iconMap = {
      black_core: 'neural',
      shadow_archive: 'memory',
      codex_engine: 'code',
      obsidian_shield: 'shield',
      deep_void: 'reader',
      phantom_matrix: 'sim',
      neural_evolution: 'autolearn',
      forbidden_vault: 'vault',
      black_box: 'logs'
    };
    mods.forEach(function (m) {
      grid.appendChild(buildModuleCard(m, urls, iconMap[m.id]));
    });
  }

  function iconSvg(name) {
    // Small inline icon set matching components/icons.html
    var paths = {
      neural: '<circle cx="12" cy="12" r="3"/><circle cx="5" cy="6" r="2"/><circle cx="19" cy="6" r="2"/><circle cx="5" cy="18" r="2"/><circle cx="19" cy="18" r="2"/><path d="M6.7 7.3L9.8 10M17.3 7.3L14.2 10M6.7 16.7L9.8 14M17.3 16.7L14.2 14"/>',
      memory: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9L12 3z"/><path d="M12 12l8-4.5M12 12v9M12 12L4 7.5"/>',
      code: '<path d="M8 8l-5 4 5 4M16 8l5 4-5 4M14 5l-4 14"/>',
      shield: '<path d="M12 3l7.5 3v5.5c0 4.6-3.2 8.2-7.5 9.5-4.3-1.3-7.5-4.9-7.5-9.5V6L12 3z"/><path d="M9.5 12.2l1.8 1.8 3.6-3.6"/>',
      reader: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21.5z"/><path d="M4 19.5V5.5M9 8h7M9 12h5"/>',
      sim: '<path d="M3 20h18"/><path d="M5 20V10M10 20V5M15 20v-9M20 20V7"/><path d="M4 7l6-4 5 5 5-4"/>',
      autolearn: '<path d="M21 12a9 9 0 0 1-15.4 6.4L3 16"/><path d="M3 12A9 9 0 0 1 18.4 5.6L21 8"/><path d="M21 3v5h-5M3 21v-5h5"/>',
      vault: '<ellipse cx="12" cy="6" rx="8" ry="3"/><path d="M4 6v6c0 1.66 3.58 3 8 3s8-1.34 8-3V6M4 12v6c0 1.66 3.58 3 8 3s8-1.34 8-3v-6"/>',
      logs: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M12 15h5"/>'
    };
    var body = paths[name] || paths.neural;
    return '<svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + body + '</svg>';
  }

  function buildModuleCard(m, urls, iconKey) {
    var card = document.createElement('button');
    card.type = 'button';
    var hasError = m.state === 'ERROR' || Boolean(m.last_error) || Boolean(m.has_error);
    var activity = m.activity || 'idle';
    card.className = 'bg-module-card' + (hasError ? ' has-error' : '');
    card.setAttribute('data-codex-id', m.id);
    card.setAttribute('data-module', m.id);
    card.setAttribute('data-state', m.state);
    card.setAttribute('data-activity', activity);
    card.setAttribute('aria-label', m.name + ' — ' + m.state + ' — részletek megnyitása');
    card.setAttribute('aria-haspopup', 'dialog');
    var key = iconKey || ({ black_core: 'neural', shadow_archive: 'memory', codex_engine: 'code', obsidian_shield: 'shield', deep_void: 'reader', phantom_matrix: 'sim', neural_evolution: 'autolearn', forbidden_vault: 'vault', black_box: 'logs' })[m.id] || 'neural';
    var url = urls[m.endpoint] || '';
    var errorText = m.last_error || (m.state === 'ERROR' ? (m.detail || 'Modulhiba') : '');
    var active = activity === 'active' || activity === 'busy';

    card.innerHTML =
      '<div class="bg-module-head">' +
        '<span class="bg-module-icon" data-module="' + esc(m.id) + '">' + iconSvg(key) + '</span>' +
        '<span class="bg-module-indicators">' +
          '<span class="bg-mod-activity" data-active="' + (active ? 'true' : 'false') + '" title="Aktivitás: ' + esc(activity) + '" aria-label="Aktivitás: ' + esc(activity) + '"><span class="bg-activity-dot"></span></span>' +
          '<span class="bg-mod-state" data-state="' + esc(m.state) + '">' + esc(m.state) + '</span>' +
        '</span>' +
      '</div>' +
      '<span class="bg-mod-statusbar" data-state="' + esc(m.state) + '" aria-hidden="true"><span></span></span>' +
      '<div class="bg-module-name">' + esc(m.name) + '</div>' +
      (errorText
        ? '<div class="bg-mod-error" title="' + esc(errorText) + '"><span class="bg-mod-error-mark" aria-hidden="true">!</span><span class="bg-mod-error-text">' + esc(errorText) + '</span></div>'
        : '') +
      '<p class="bg-module-desc">' + esc(m.description || m.detail || 'Valós modulállapot a központi motortól.') + '</p>' +
      '<div class="bg-module-foot">' +
        '<span>Phase ' + esc(m.phase || '—') + (m.error_count ? ' · ' + esc(m.error_count) + ' hiba' : '') + '</span>' +
        '<span class="bg-open">Részletek →</span>' +
      '</div>';

    card.addEventListener('click', function () {
      openModuleDrawer(m, url);
    });
    return card;
  }

  function openModuleDrawer(m, url) {
    var drawer = document.getElementById('detailDrawer');
    if (!drawer || !window.DNC) return;
    document.getElementById('drawerEyebrow').textContent = 'DARK CODEX · ' + m.state;
    document.getElementById('drawerTitle').textContent = m.name;
    var body = document.getElementById('drawerBody');
    body.innerHTML = '';

    var sub = document.createElement('p');
    sub.style.cssText = 'margin:0; font-size:0.82rem; color:var(--text-secondary);';
    sub.textContent = m.subtitle + ' — belső azonosító: ' + (m.internal_name || '—');
    body.appendChild(sub);

    var grid = document.createElement('div');
    grid.className = 'bg-detail-grid';
    var rows = [
      ['Állapot', m.state + ' (' + (m.raw_state || '—') + ')'],
      ['Aktivitás', m.activity || 'idle'],
      ['Fázis', 'Phase ' + (m.phase || '—')],
      ['Kategória', m.category || '—'],
      ['Implementált', m.implemented ? 'IGEN' : 'NEM'],
      ['Hibák száma', String(m.error_count || 0)],
      ['Részlet', m.last_error || m.detail || 'Nincs hibaüzenet']
    ];
    rows.forEach(function (row) {
      var item = document.createElement('div');
      item.className = 'bg-detail-item';
      var k = document.createElement('span');
      k.className = 'k';
      k.textContent = row[0];
      var v = document.createElement('span');
      v.className = 'v';
      v.textContent = row[1];
      item.appendChild(k);
      item.appendChild(v);
      grid.appendChild(item);
    });
    body.appendChild(grid);

    if (url) {
      var link = document.createElement('a');
      link.href = url;
      link.className = 'btn btn-primary';
      link.textContent = 'Modulnézet megnyitása';
      body.appendChild(link);
    } else {
      var note = document.createElement('p');
      note.style.cssText = 'margin:0; font-size:0.76rem; color:var(--text-muted);';
      note.textContent = 'Ehhez a modulhoz nincs külön nézet az alkalmazásban.';
      body.appendChild(note);
    }

    drawer.classList.add('open');
  }

  /* ---------------------------------------------------------------------
   * Genesis Terminal (read-only real logs)
   * ------------------------------------------------------------------- */

  function sysContainer() {
    return document.getElementById('bgTermSysLines') || document.getElementById('bgTerminalOutput');
  }

  function logContainer() {
    return document.getElementById('bgTermLogLines') || document.getElementById('bgTerminalOutput');
  }

  function termLineHtml(entry) {
    var lvl = String(entry.level || 'INFO').toUpperCase();
    var src = entry.source || '';
    var msg = entry.message || '';
    if (entry.error_message) msg += ' [' + entry.error_message + ']';
    return '<div class="bg-term-line level-' + esc(lvl) + '">' +
      '<span class="t-time">' + esc(timeShort(entry.timestamp)) + '</span> ' +
      '<span class="t-src">[' + esc(src) + ']</span> ' +
      '<span class="t-msg">' + esc(msg) + '</span>' +
      '</div>';
  }

  function renderLogs() {
    var out = document.getElementById('bgTerminalOutput');
    var logBox = logContainer();
    if (!out || !logBox) return;
    logBox.innerHTML = '';

    var items = state.logs || [];
    var q = state.logSearch.trim().toLowerCase();
    var shown = 0;
    items.forEach(function (entry) {
      var lvl = String(entry.level || 'INFO').toUpperCase();
      if (state.logLevel !== 'all' && lvl !== state.logLevel) return;
      if (q) {
        var hay = (String(entry.source || '') + ' ' + String(entry.message || '') + ' ' + String(entry.error_message || '')).toLowerCase();
        if (hay.indexOf(q) === -1) return;
      }
      var wrap = document.createElement('div');
      wrap.innerHTML = termLineHtml(entry);
      logBox.appendChild(wrap.firstChild);
      shown++;
    });

    if (!shown) {
      var empty = document.createElement('div');
      empty.className = 'bg-term-line sys-dim';
      empty.textContent = state.online
        ? 'Nincs a szűrésnek megfelelő valós naplóbejegyzés.'
        : 'Backend offline — nincs elérhető napló.';
      logBox.appendChild(empty);
    }
    if (state.autoscroll) out.scrollTop = out.scrollHeight;
  }

  function fetchLogs() {
    if (!window.fetch) return Promise.resolve();
    if (document.hidden) return Promise.resolve(); // Pause log polling in background tabs.
    var params = new URLSearchParams();
    params.set('limit', '150');
    if (state.logLevel !== 'all') params.set('level', state.logLevel);
    if (state.logSearch.trim()) params.set('q', state.logSearch.trim());
    return fetch('/api/engine/logs?' + params.toString(), { cache: 'no-store' })
      .then(function (r) { if (!r.ok) throw new Error('HTTP ' + r.status); return r.json(); })
      .then(function (data) {
        if (!state.online) return;
        state.logs = data.items || [];
        renderLogs();
      })
      .catch(function () { /* offline state is handled by status poll */ });
  }

  function bootTerminalSequence() {
    var out = document.getElementById('bgTerminalOutput');
    var sysBox = sysContainer();
    if (!out || !sysBox) return;
    sysBox.innerHTML = '';
    var lines = [
      'INITIALIZING BLACK GENESIS...',
      'CONNECTING TO NEURAL CORE...',
      'LOADING SHADOW ARCHIVE...',
      'ACTIVATING CODEX ENGINE...'
    ];
    var reduced = document.documentElement.getAttribute('data-motion') === 'reduced';
    var low = document.documentElement.getAttribute('data-perf') === 'low';
    lines.forEach(function (text, idx) {
      var el = document.createElement('div');
      el.className = 'bg-term-line sys-boot';
      el.setAttribute('data-sys', '1');
      el.textContent = text;
      if (!reduced && !low) el.style.animationDelay = (idx * 240) + 'ms';
      sysBox.appendChild(el);
    });
    // The status line is printed only after a real backend result in setOnline().
    var waitEl = document.createElement('div');
    waitEl.className = 'bg-term-line sys-dim';
    waitEl.setAttribute('data-sys', '1');
    waitEl.setAttribute('data-wait-line', '1');
    waitEl.textContent = 'WAITING FOR BACKEND CONFIRMATION...';
    sysBox.appendChild(waitEl);
    out.scrollTop = out.scrollHeight;
  }

  function clearStatusLines(sysBox) {
    Array.prototype.slice.call(sysBox.querySelectorAll('[data-sys="1"]')).forEach(function (el) {
      if (el.getAttribute('data-status-line') === '1' || el.getAttribute('data-await-line') === '1' || el.getAttribute('data-wait-line') === '1') {
        el.remove();
      }
    });
  }

  // statusKind: 'ONLINE' | 'DEGRADED' | 'OFFLINE' — driven only by real backend data.
  function setTerminalStatus(statusKind) {
    var out = document.getElementById('bgTerminalOutput');
    var sysBox = sysContainer();
    if (!out || !sysBox) return;
    clearStatusLines(sysBox);

    if (statusKind !== 'ONLINE') {
      // Remove any old AWAITING COMMAND line from a previous online state.
      Array.prototype.slice.call(sysBox.querySelectorAll('[data-await-line="1"]')).forEach(function (el) { el.remove(); });
    }

    var line = document.createElement('div');
    line.setAttribute('data-sys', '1');
    line.setAttribute('data-status-line', '1');
    line.setAttribute('data-status-kind', statusKind);
    if (statusKind === 'ONLINE') {
      line.className = 'bg-term-line sys-online';
      line.textContent = 'SYSTEM STATUS: ONLINE';
    } else if (statusKind === 'DEGRADED') {
      line.className = 'bg-term-line sys-degraded';
      line.textContent = 'SYSTEM STATUS: DEGRADED';
    } else {
      line.className = 'bg-term-line sys-offline';
      line.textContent = 'SYSTEM STATUS: OFFLINE';
    }
    sysBox.appendChild(line);

    if (statusKind === 'ONLINE') {
      var awaitLine = document.createElement('div');
      awaitLine.className = 'bg-term-line sys-await';
      awaitLine.setAttribute('data-sys', '1');
      awaitLine.setAttribute('data-await-line', '1');
      awaitLine.textContent = 'AWAITING COMMAND...';
      sysBox.appendChild(awaitLine);
    }
    if (state.autoscroll) out.scrollTop = out.scrollHeight;
  }

  /* ---------------------------------------------------------------------
   * Backend polling + reconnect
   * ------------------------------------------------------------------- */

  function isDegradedPayload(snap) {
    if (!snap) return false;
    var raw = (snap.ai_core && snap.ai_core.raw_state) || (snap.engine && snap.engine.state) || '';
    return raw === 'failed' || raw === 'degraded';
  }

  function setOnline(online, degraded) {
    var was = state.online;
    state.online = online;
    var statusKind = !online ? 'OFFLINE' : (degraded ? 'DEGRADED' : 'ONLINE');
    if (statusKind !== state.termStatus) {
      state.termStatus = statusKind;
      setTerminalStatus(statusKind);
    }
    if (online && !was) {
      state.reconnectDelay = RECONNECT_MIN_MS;
    } else if (!online && was) {
      state.logs = [];
      renderLogs();
    }
    applyEyeState();
    renderDensePanels();
  }

  /* Central state store bridge: the store polls /api/system-status and we render its snapshots. */
  function handleStoreUpdate(snap, storeState) {
    if (!storeState) return;
    if (storeState.connection === 'online' && snap) {
      state.data = snap;
      setOnline(true, isDegradedPayload(snap));
      renderCoreMetrics();
      renderModules();
      applyEyeState();
      fetchLogs();
    } else {
      state.data = snap || null;
      setOnline(false);
      renderCoreMetrics();
      renderModules();
      applyEyeState();
    }
  }

  function pollStatus() {
    if (!window.fetch) { setOnline(false); return Promise.resolve(); }
    return fetch('/api/system-status', { cache: 'no-store' })
      .then(function (r) {
        if (!r.ok) throw new Error('HTTP ' + r.status);
        return r.json();
      })
      .then(function (data) {
        if (!data || data.ok !== true) throw new Error('Bad payload');
        state.data = data;
        setOnline(true, isDegradedPayload(data));
        renderCoreMetrics();
        renderModules();
        applyEyeState();
        fetchLogs();
      })
      .catch(function () {
        setOnline(false);
        renderCoreMetrics();
        renderModules();
        applyEyeState();
      })
      .then(function () {
        window.clearTimeout(state.pollTimer);
        var delay = state.online ? POLL_MS : state.reconnectDelay;
        if (!state.online) {
          state.reconnectDelay = Math.min(RECONNECT_MAX_MS, Math.round(state.reconnectDelay * 1.6));
        }
        state.pollTimer = window.setTimeout(pollStatus, delay);
      });
  }

  /* ---------------------------------------------------------------------
   * Theme wiring + events
   * ------------------------------------------------------------------- */

  function initThemeToggle() {
    var btn = document.getElementById('themeGenesisBtn');
    if (!btn) return;
    var label = document.getElementById('themeGenesisLabel');
    function sync() {
      var isGenesis = document.documentElement.getAttribute('data-theme') === 'black-genesis';
      btn.classList.toggle('is-genesis', isGenesis);
      btn.setAttribute('aria-pressed', String(isGenesis));
      if (label) label.textContent = isGenesis ? 'BLACK GENESIS' : 'CLASSIC DARK';
      btn.title = isGenesis ? 'Téma: BLACK GENESIS (kattints a CLASSIC DARK témához)' : 'Téma: CLASSIC DARK (kattints a BLACK GENESIS témához)';
    }
    sync();
    document.addEventListener('dnc:prefs-change', sync);
    btn.addEventListener('click', function () {
      if (!window.DNC) return;
      var current = window.DNC.loadPrefs().theme;
      var next = current === 'black-genesis' ? 'violet' : 'black-genesis';
      window.DNC.setPref('theme', next);
      if (window.DNC.toast) {
        window.DNC.toast(next === 'black-genesis'
          ? 'BLACK GENESIS téma aktiválva — THE VOID IS AWAKE.'
          : 'CLASSIC DARK téma visszaállítva.');
      }
    });
  }

  function initTerminalControls() {
    var filterWrap = document.getElementById('bgTermLevelFilter');
    if (filterWrap) {
      filterWrap.querySelectorAll('.chip').forEach(function (chip) {
        chip.addEventListener('click', function () {
          filterWrap.querySelectorAll('.chip').forEach(function (c) { c.classList.remove('active'); });
          chip.classList.add('active');
          state.logLevel = chip.getAttribute('data-level') || 'all';
          fetchLogs();
        });
      });
    }
    var search = document.getElementById('bgTermSearch');
    if (search) {
      var timer = null;
      search.addEventListener('input', function () {
        // Frontend input validation: strip control characters and cap length.
        var cleaned = String(search.value || '').replace(/[\u0000-\u001f\u007f]/g, '').slice(0, 120);
        if (cleaned !== search.value) search.value = cleaned;
        state.logSearch = cleaned;
        window.clearTimeout(timer);
        timer = window.setTimeout(fetchLogs, 250);
      });
    }
    var auto = document.getElementById('bgTermAutoscroll');
    if (auto) {
      auto.checked = state.autoscroll;
      auto.addEventListener('change', function () {
        state.autoscroll = auto.checked;
        lsSet('bg_term_autoscroll', auto.checked ? '1' : '0');
        if (state.autoscroll) {
          var out = document.getElementById('bgTerminalOutput');
          if (out) out.scrollTop = out.scrollHeight;
        }
      });
    }
    var refresh = document.getElementById('bgTermRefresh');
    if (refresh) {
      refresh.addEventListener('click', function () {
        if (window.DNCState) window.DNCState.refresh();
        else pollStatus();
      });
    }
  }

  function onChatActivity(ev) {
    var phase = ev && ev.detail && ev.detail.phase;
    if (!phase) return;
    if (phase === 'processing') {
      triggerTransient('PROCESSING', 60000);
    } else if (phase === 'success') {
      triggerTransient('SUCCESS', 2400);
    } else if (phase === 'error') {
      triggerTransient('ERROR', 3200);
    } else if (phase === 'idle') {
      state.transient = null;
      state.transientUntil = 0;
      applyEyeState();
    }
  }

  function init() {
    if (state.started) return;
    state.started = true;

    initThemeToggle();

    var isGenesis = document.documentElement.getAttribute('data-theme') === 'black-genesis';
    var canvas = document.getElementById('bgEyeCanvas');
    if (canvas) {
      eye = new EyeRenderer(canvas);
      eye.syncLoop();
    }
    if (!document.getElementById('bgEyeCanvas') && !document.getElementById('bgCorePanel')) {
      // Other pages: still keep theme toggle, but no polling needed for the eye.
      return;
    }

    if (lsGet('bg_term_autoscroll', '1') === '0') state.autoscroll = false;

    initTerminalControls();
    bootTerminalSequence();
    document.addEventListener('dnc:ai-activity', onChatActivity);
    applyEyeState();
    if (window.DNCState) {
      window.DNCState.subscribe(handleStoreUpdate);
    } else {
      pollStatus();
    }
    window.setInterval(function () {
      if (document.hidden) return; // Pause state refresh in background tabs.
      applyEyeState();
      if (state.online && !window.DNCState) fetchLogs();
    }, 2000);
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', init);
  } else {
    init();
  }
})();
