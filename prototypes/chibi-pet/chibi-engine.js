/**
 * KuroChibi Engine (format: "kuro-chibi", formatVersion: 1)
 * 100% generic data-driven Canvas 2D layered desktop pet renderer & physics runtime.
 * Zero character-specific logic: all geometry, parallax, desk styling, layers,
 * expressions, and optional accessories come from characters/<slug>/rig.json.
 */
(function (global) {
  'use strict';

  const FORMAT_NAME = 'kuro-chibi';
  const FORMAT_VERSION = 1;

  const DEFAULT_DESK = {
    mousePlacement: 'left',
    outline: '#3A3E4A',
    caseTop: '#F4F2EC',
    caseSide: '#CCC7BA',
    plate: '#E1DDD1',
    keyTop: '#FFFFFF',
    keySide: '#D5D0C3',
    accentTop: '#F7B733',
    accentSide: '#CC8B12',
    pressTop: '#89BDF6',
    pressSide: '#4E82CA',
    pressGlow: 'rgba(247, 183, 51, 0.5)',
    mouseTop: '#FFFFFF',
    mouseSide: '#D4CFC4',
    mouseClick: '#F7C948',
    mouseWheel: '#8A8D9A',
    shadow: 'rgba(22, 26, 36, 0.14)',
  };

  // Mechanical keyboard layout (facing-viewer perspective matching KuroCat:
  // mouse on viewer's left, keyboard to the right of the mouse).
  const DEFAULT_KB_GEOM = {
    x: 144,
    y: 252,
    w: 182,
    h: 54,
    radius: 10,
    depth: 7,
  };

  const DEFAULT_MOUSE_GEOM = {
    cx: 112,
    cy: 276,
    rx: 23,
    ry: 21,
  };

  // Facing-viewer 180-deg rotated keyboard layout (matching KuroCat):
  // - Row 0 (TOP, closest to character's belly/hands): Spacebar row
  // - Row 3 (BOTTOM, closest to viewer): ESC / Number row
  // - Viewer-LEFT half (hand: 'left')  = character's anatomical right hand (Enter/Backspace/Y-P/H-L/N-M)
  // - Viewer-RIGHT half (hand: 'right') = character's anatomical left hand  (ESC/Tab/Q-T/A-G/Z-B/Space)
  const KEY_ROWS = [
    // Row 0 (TOP — Spacebar row closest to character)
    [
      { label: '⇧', w: 1.7, hand: 'left', codes: ['ShiftRight', 'ControlRight', 'AltRight', 'MetaRight', 'ArrowUp', 'ArrowDown', 'ArrowLeft', 'ArrowRight'] },
      { label: 'M', w: 1, hand: 'left', codes: ['KeyM', 'Comma', 'Period', 'Slash'] },
      { label: 'N', w: 1, hand: 'left', codes: ['KeyN'] },
      { label: 'SPACE', w: 3.1, hand: 'right', accent: true, codes: ['Space', 'KeyB'] },
      { label: 'V', w: 1, hand: 'right', codes: ['KeyV'] },
      { label: 'C', w: 1, hand: 'right', codes: ['KeyC'] },
      { label: 'X', w: 1, hand: 'right', codes: ['KeyX'] },
      { label: 'Z', w: 1, hand: 'right', codes: ['KeyZ'] },
      { label: '⇧', w: 1.8, hand: 'right', codes: ['ShiftLeft', 'ControlLeft', 'AltLeft', 'MetaLeft'] },
    ],
    // Row 1 (ASDF / Enter)
    [
      { label: '⏎', w: 2.05, hand: 'left', accent: true, codes: ['Enter'] },
      { label: 'L', w: 1, hand: 'left', codes: ['KeyL', 'Semicolon', 'Quote'] },
      { label: 'K', w: 1, hand: 'left', codes: ['KeyK'] },
      { label: 'J', w: 1, hand: 'left', codes: ['KeyJ'] },
      { label: 'H', w: 1, hand: 'left', codes: ['KeyH'] },
      { label: 'G', w: 1, hand: 'right', codes: ['KeyG'] },
      { label: 'F', w: 1, hand: 'right', codes: ['KeyF'] },
      { label: 'D', w: 1, hand: 'right', codes: ['KeyD'] },
      { label: 'S', w: 1, hand: 'right', codes: ['KeyS'] },
      { label: 'A', w: 1, hand: 'right', codes: ['KeyA'] },
      { label: 'CAPS', w: 1.55, hand: 'right', codes: ['CapsLock'] },
    ],
    // Row 2 (QWERTY)
    [
      { label: '', w: 1.25, hand: 'left', codes: [] },
      { label: 'P', w: 1, hand: 'left', codes: ['KeyP', 'BracketLeft', 'BracketRight', 'Backslash'] },
      { label: 'O', w: 1, hand: 'left', codes: ['KeyO'] },
      { label: 'I', w: 1, hand: 'left', codes: ['KeyI'] },
      { label: 'U', w: 1, hand: 'left', codes: ['KeyU'] },
      { label: 'Y', w: 1, hand: 'left', codes: ['KeyY'] },
      { label: 'T', w: 1, hand: 'right', codes: ['KeyT'] },
      { label: 'R', w: 1, hand: 'right', codes: ['KeyR'] },
      { label: 'E', w: 1, hand: 'right', codes: ['KeyE'] },
      { label: 'W', w: 1, hand: 'right', codes: ['KeyW'] },
      { label: 'Q', w: 1, hand: 'right', codes: ['KeyQ'] },
      { label: 'TAB', w: 1.35, hand: 'right', codes: ['Tab'] },
    ],
    // Row 3 (BOTTOM — ESC / Number row closest to viewer)
    [
      { label: '⌫', w: 1.45, hand: 'left', codes: ['Backspace', 'Delete'] },
      { label: '0', w: 1, hand: 'left', codes: ['Digit0', 'Minus', 'Equal'] },
      { label: '9', w: 1, hand: 'left', codes: ['Digit9'] },
      { label: '8', w: 1, hand: 'left', codes: ['Digit8'] },
      { label: '7', w: 1, hand: 'left', codes: ['Digit7'] },
      { label: '6', w: 1, hand: 'left', codes: ['Digit6'] },
      { label: '5', w: 1, hand: 'right', codes: ['Digit5'] },
      { label: '4', w: 1, hand: 'right', codes: ['Digit4'] },
      { label: '3', w: 1, hand: 'right', codes: ['Digit3'] },
      { label: '2', w: 1, hand: 'right', codes: ['Digit2'] },
      { label: '1', w: 1, hand: 'right', codes: ['Digit1'] },
      { label: 'ESC', w: 1.15, hand: 'right', accent: true, codes: ['Escape', 'Backquote'] },
    ],
  ];

  // Build keycap rectangles for any rig's keyboard geometry (called once on init, zero per-frame allocation)
  function buildKeycapLayout(kb) {
    const keys = [];
    const codeToIdx = new Map();
    const padX = 6;
    const padY = 5;
    const gapX = 2.0;
    const gapY = 2.2;
    const innerW = kb.w - padX * 2;
    const innerH = kb.h - padY * 2 - 2;
    const rowH = (innerH - gapY * (KEY_ROWS.length - 1)) / KEY_ROWS.length;
    const kbCenterX = kb.x + kb.w * 0.5;

    KEY_ROWS.forEach((row, rowIdx) => {
      const totalUnits = row.reduce((sum, k) => sum + k.w, 0);
      const unitW = (innerW - gapX * (row.length - 1)) / totalUnits;
      let cursorX = kb.x + padX;
      const y = kb.y + padY + rowIdx * (rowH + gapY);

      row.forEach((k) => {
        const w = k.w * unitW;
        const idx = keys.length;
        const cx = cursorX + w * 0.5;
        const cy = y + rowH * 0.5;
        const isSpace = k.codes.indexOf('Space') !== -1;
        // Route each keycap cleanly by actual canvas X position; Space routes to viewer-right arm
        const hand = isSpace ? 'right' : (cx < kbCenterX ? 'left' : 'right');
        keys.push({
          idx,
          x: cursorX,
          y,
          w,
          h: rowH,
          cx,
          cy,
          hand,
          accent: Boolean(k.accent),
          label: k.label,
          codes: k.codes,
        });
        k.codes.forEach((c) => codeToIdx.set(c, idx));
        cursorX += w + gapX;
      });
    });
    return { keys, codeToIdx };
  }

  function clamp(v, lo, hi) {
    return v < lo ? lo : v > hi ? hi : v;
  }

  function lerp(a, b, t) {
    return a + (b - a) * t;
  }

  function expApproach(current, target, tauSec, dt) {
    if (tauSec <= 1e-4) return target;
    const alpha = 1 - Math.exp(-dt / tauSec);
    return current + (target - current) * alpha;
  }

  /**
   * Exact 2D Shoulder-to-Target arm reach solver.
   * Maps the layer's resting hand tip onto (targetX, targetY + 2 * press01)
   * using subtle shoulder follow, along-arm stretch with width preservation,
   * and residual reach offset so the hand lands dead-center across the entire desk.
   */
  function solveArmTransform(shoulder, handTip, targetX, targetY, press01 = 0, shoulderBobY = 0) {
    const v0x = handTip.x - shoulder.x;
    const v0y = handTip.y - shoulder.y;
    const L0 = Math.max(1e-3, Math.hypot(v0x, v0y));
    const a0 = Math.atan2(v0y, v0x);

    const effTargetX = targetX;
    const effTargetY = targetY + 2.0 * clamp(press01, 0, 1);

    const baseSx = shoulder.x;
    const baseSy = shoulder.y + shoulderBobY;

    // Subtle natural shoulder follow so reaching far keys feels organic and stays attached to torso
    const followX = clamp((effTargetX - baseSx) * 0.16, -10, 10);
    const followY = clamp((effTargetY - baseSy) * 0.16, -4, 8);
    const shiftSx = baseSx + followX;
    const shiftSy = baseSy + followY;

    const vx = effTargetX - shiftSx;
    const vy = effTargetY - shiftSy;
    const Lt = Math.hypot(vx, vy);
    const at = Lt > 1e-4 ? Math.atan2(vy, vx) : a0;
    const dAngle = at - a0;

    // Along-arm stretch with perpendicular width preservation so puffy sleeves stay plump
    const sLen = clamp(Lt / L0, 0.78, 1.48);
    const sPerp = clamp(1 / Math.sqrt(sLen), 0.85, 1.12);

    // Add any remaining offset as residual shift so hand tip lands exact on target
    const rem = Lt - L0 * sLen;
    const ux = Lt > 1e-4 ? vx / Lt : Math.cos(a0);
    const uy = Lt > 1e-4 ? vy / Lt : Math.sin(a0);
    const finalSx = shiftSx + rem * ux;
    const finalSy = shiftSy + rem * uy;

    const actualHandX = finalSx + L0 * sLen * ux;
    const actualHandY = finalSy + L0 * sLen * uy;

    return {
      baseShoulderX: shoulder.x,
      baseShoulderY: shoulder.y,
      finalShoulderX: finalSx,
      finalShoulderY: finalSy,
      a0,
      at,
      dAngle,
      sLen,
      sPerp,
      actualHandX,
      actualHandY,
      targetX: effTargetX,
      targetY: effTargetY,
    };
  }

  function sanitizeSlug(raw, fallback) {
    if (typeof raw !== 'string') return fallback;
    const trimmed = raw.trim();
    return /^[a-z0-9_-]{1,48}$/i.test(trimmed) ? trimmed : fallback;
  }

  function stepSpring(spring, target, stiffness, damping, dt) {
    const force = (target - spring.v) * stiffness;
    spring.vel += force * dt;
    spring.vel *= Math.exp(-damping * dt);
    spring.v += spring.vel * dt;
    return spring.v;
  }

  function loadImage(url) {
    return new Promise((resolve, reject) => {
      const img = new Image();
      img.decoding = 'async';
      img.onload = () => resolve(img);
      img.onerror = () => reject(new Error(`Failed to load layer image: ${url}`));
      img.src = url;
    });
  }

  function roundedRectPath(ctx, x, y, w, h, r) {
    const rad = Math.min(r, w * 0.5, h * 0.5);
    ctx.beginPath();
    ctx.moveTo(x + rad, y);
    ctx.arcTo(x + w, y, x + w, y + h, rad);
    ctx.arcTo(x + w, y + h, x, y + h, rad);
    ctx.arcTo(x, y + h, x, y, rad);
    ctx.arcTo(x, y, x + w, y, rad);
    ctx.closePath();
  }

  function formatKeyLabel(e) {
    if (!e) return '';
    if (e.code === 'Space') return 'SPACE';
    if (e.code === 'Enter') return 'ENTER';
    if (e.code === 'Backspace') return '⌫';
    if (e.code === 'Tab') return 'TAB';
    if (e.code === 'Escape') return 'ESC';
    if (e.code && e.code.startsWith('Shift')) return 'SHIFT';
    if (e.code && e.code.startsWith('Arrow')) {
      const map = { ArrowUp: '↑', ArrowDown: '↓', ArrowLeft: '←', ArrowRight: '→' };
      return map[e.code] || '•';
    }
    if (typeof e.key === 'string' && e.key.length === 1) {
      return e.key.toUpperCase();
    }
    return '';
  }

  class ChibiEngine {
    constructor(canvas, options = {}) {
      if (!canvas || typeof canvas.getContext !== 'function') {
        throw new Error('ChibiEngine requires a valid HTMLCanvasElement.');
      }
      this.canvas = canvas;
      this.ctx = canvas.getContext('2d', { alpha: true });
      this.options = options;

      const params = typeof window !== 'undefined' ? new URLSearchParams(window.location.search) : null;
      this.slug = sanitizeSlug(
        options.character || (params ? params.get('char') : null),
        'xhs-gold-oc'
      );
      this.charactersBase = (options.charactersBase || 'characters').replace(/\/+$/, '');

      this.rig = null;
      this.desk = { ...DEFAULT_DESK };
      this.kbGeom = { ...DEFAULT_KB_GEOM };
      this.mouseGeom = { ...DEFAULT_MOUSE_GEOM };
      const initialLayout = buildKeycapLayout(this.kbGeom);
      this.keys = initialLayout.keys;
      this.codeToKeyIndex = initialLayout.codeToIdx;
      this.images = {
        layers: Object.create(null),
        expressions: Object.create(null),
        accessories: Object.create(null),
      };
      this.accessoryState = new Map();
      this.loaded = false;
      this.destroyed = false;

      // Reduced motion media query
      this.reducedMotion = false;
      if (typeof window !== 'undefined' && window.matchMedia) {
        this._motionMql = window.matchMedia('(prefers-reduced-motion: reduce)');
        this.reducedMotion = this._motionMql.matches;
        this._onMotionChange = (ev) => {
          this.reducedMotion = ev.matches;
        };
        if (this._motionMql.addEventListener) {
          this._motionMql.addEventListener('change', this._onMotionChange);
        }
      }

      // Physics springs
      this.springs = {
        headYaw: { v: 0, vel: 0 },
        headPitch: { v: 0, vel: 0 },
        eyeX: { v: 0, vel: 0 },
        eyeY: { v: 0, vel: 0 },
        hairSway: { v: 0, vel: 0 },
        leftArmDown: { v: 0, vel: 0 },
        rightArmDown: { v: 0, vel: 0 },
        leftArmToKb: { v: 0, vel: 0 },
        rightArmToKb: { v: 0, vel: 0 },
        bodySquash: { v: 0, vel: 0 },
        mouseX: { v: 0, vel: 0 },
        mouseY: { v: 0, vel: 0 },
        dizzy: { v: 0, vel: 0 },
        happyBounce: { v: 0, vel: 0 },
      };

      // Targets & interaction state
      this.targets = {
        headYaw: 0,
        headPitch: 0,
        eyeX: 0,
        eyeY: 0,
        mouseX: 0,
        mouseY: 0,
        leftKeyX: 182,
        leftKeyY: 270,
        rightKeyX: 235,
        rightKeyY: 270,
      };

      // Smooth arm-reach state (fast ~45ms attack, ~160ms release, ~280ms mouse return)
      this.handTips = {
        left: { x: 122.9, y: 261.9 },
        right: { x: 235.1, y: 263.2 },
      };
      this.armState = {
        leftPress01: 0,
        rightPress01: 0,
        leftToKb: 0,
        rightToKb: 0,
        leftKbX: 182,
        leftKbY: 270,
        rightKbX: 235,
        rightKbY: 270,
        lastSolvedLeft: null,
        lastSolvedRight: null,
        lastMousePalm: { x: 107, y: 268 },
      };

      this.mousePressed = false;
      this.leftHoldUntil = 0;
      this.rightHoldUntil = 0;
      this.leftKbUntil = 0;
      this.rightKbUntil = 0;
      this.activeKeyIndices = new Map(); // keyIdx -> expireTimeMs
      this.lastKeyLabel = '';
      this.lastKeyTime = 0;
      this.lastKeySide = 'left';
      this.lastKeyX = 182;
      this.lastKeyY = 270;

      // Expression state machine
      this.expressionLock = null; // null = live auto mode
      this.currentExpression = 'normal';
      this.dizzyUntil = 0;
      this.happyUntil = 0;
      this.blinkEndAt = 0;
      this.nextBlinkAt = performance.now() + 2600 + Math.random() * 2200;
      this.breathPhase = 0;

      // Shake (dizzy) & head-pet trackers
      this._shake = {
        lastX: null,
        lastDir: 0,
        accumDx: 0,
        flips: [],
      };
      this._pet = {
        lastX: null,
        lastY: null,
        strokeDist: 0,
        lastStrokeAt: 0,
      };

      // Demo typing burst state
      this._demoTimers = [];
      this._demoActiveUntil = 0;

      // Idle power-saving & telemetry
      this.lastActivityAt = performance.now();
      this._rafId = 0;
      this._lastTickAt = performance.now();
      this._lastDrawAt = 0;
      this._renderTimes = [];
      this._frameTimestamps = [];
      this.stats = {
        fps: 60,
        avgRenderMs: 0,
        idleThrottled: false,
      };

      this._bindHandlers();
    }

    async init() {
      const charDir = `${this.charactersBase}/${this.slug}`;
      const resp = await fetch(`${charDir}/rig.json`, { cache: 'no-cache' });
      if (!resp.ok) {
        throw new Error(`Unable to load rig.json for "${this.slug}" (HTTP ${resp.status})`);
      }
      const rig = await resp.json();
      if (rig.format !== FORMAT_NAME || rig.formatVersion !== FORMAT_VERSION) {
        throw new Error(`Unsupported rig format: ${rig.format} v${rig.formatVersion}`);
      }
      this.rig = rig;
      this.desk = { ...DEFAULT_DESK, ...(rig.desk || {}) };
      this.kbGeom = { ...DEFAULT_KB_GEOM, ...((rig.desk && rig.desk.keyboard) || {}) };
      this.mouseGeom = { ...DEFAULT_MOUSE_GEOM, ...((rig.desk && rig.desk.mouse) || {}) };
      const builtLayout = buildKeycapLayout(this.kbGeom);
      this.keys = builtLayout.keys;
      this.codeToKeyIndex = builtLayout.codeToIdx;

      // Resolve resting hand-tip anchors from rig.json with graceful fallback for v1 packs
      const anc = rig.anchors || {};
      const ls = anc.leftShoulder || { x: 152, y: 220 };
      const rs = anc.rightShoulder || { x: 206, y: 220 };
      this.handTips = {
        left: anc.leftHandTip
          ? { x: anc.leftHandTip.x, y: anc.leftHandTip.y }
          : { x: ls.x - 29.2, y: ls.y + 42.4 },
        right: anc.rightHandTip
          ? { x: anc.rightHandTip.x, y: anc.rightHandTip.y }
          : { x: rs.x + 29.6, y: rs.y + 43.7 },
      };
      this.armState.leftKbX = this.kbGeom.x + this.kbGeom.w * 0.28;
      this.armState.leftKbY = this.kbGeom.y + this.kbGeom.h * 0.5;
      this.armState.rightKbX = this.handTips.right.x;
      this.armState.rightKbY = this.handTips.right.y;
      this.armState.lastMousePalm = { x: this.mouseGeom.cx, y: this.mouseGeom.cy - 4 };

      // Preload all layers, expressions, and accessories in parallel
      const tasks = [];
      for (const [key, relPath] of Object.entries(rig.layers || {})) {
        tasks.push(
          loadImage(`${charDir}/${relPath}`).then((img) => {
            this.images.layers[key] = img;
          })
        );
      }
      for (const [key, relPath] of Object.entries(rig.expressions || {})) {
        tasks.push(
          loadImage(`${charDir}/${relPath}`).then((img) => {
            this.images.expressions[key] = img;
          })
        );
      }
      for (const acc of rig.accessories || []) {
        this.accessoryState.set(acc.id, Boolean(acc.defaultEnabled));
        tasks.push(
          loadImage(`${charDir}/${acc.file}`).then((img) => {
            this.images.accessories[acc.id] = img;
          })
        );
      }

      await Promise.all(tasks);
      this.loaded = true;
      this.resize();
      this.render(performance.now());
      this.start();
      return this;
    }

    resize() {
      if (!this.rig) return;
      const dpr = Math.min(window.devicePixelRatio || 1, 3);
      const rect = this.canvas.getBoundingClientRect();
      const logicalW = this.rig.canvas.width;
      const logicalH = this.rig.canvas.height;
      const cssW = rect.width > 10 ? rect.width : logicalW;
      const cssH = rect.height > 10 ? rect.height : logicalH;
      const targetW = Math.max(1, Math.round(cssW * dpr));
      const targetH = Math.max(1, Math.round(cssH * dpr));
      if (this.canvas.width !== targetW || this.canvas.height !== targetH) {
        this.canvas.width = targetW;
        this.canvas.height = targetH;
      }
      this._scaleX = this.canvas.width / logicalW;
      this._scaleY = this.canvas.height / logicalH;
    }

    start() {
      if (this._rafId || this.destroyed) return;
      this._lastTickAt = performance.now();
      const loop = (now) => {
        if (this.destroyed) return;
        this._rafId = requestAnimationFrame(loop);

        const rawDt = (now - this._lastTickAt) / 1000;
        const dt = clamp(rawDt, 0.001, 0.05);
        this._lastTickAt = now;

        const isIdle = this._isIdle(now);
        this.stats.idleThrottled = isIdle;

        // Idle power saving: drop to <= 15 fps after 2.0s of inactivity
        if (isIdle && now - this._lastDrawAt < 67) {
          return;
        }

        this.step(dt, now);
        const t0 = performance.now();
        this.render(now);
        const t1 = performance.now();

        this._lastDrawAt = now;
        this._recordTelemetry(now, t1 - t0);
      };
      this._rafId = requestAnimationFrame(loop);
    }

    destroy() {
      this.destroyed = true;
      if (this._rafId) cancelAnimationFrame(this._rafId);
      this._clearDemoTimers();
      this._unbindHandlers();
      if (this._motionMql && this._motionMql.removeEventListener) {
        this._motionMql.removeEventListener('change', this._onMotionChange);
      }
    }

    // --- Public generic API ---

    getRig() {
      return this.rig;
    }

    getAccessories() {
      if (!this.rig || !Array.isArray(this.rig.accessories)) return [];
      return this.rig.accessories.map((a) => ({
        ...a,
        enabled: Boolean(this.accessoryState.get(a.id)),
      }));
    }

    setAccessoryEnabled(id, enabled) {
      if (!this.accessoryState.has(id)) return false;
      this.accessoryState.set(id, Boolean(enabled));
      this._markActive();
      if (this.options.onStateChange) this.options.onStateChange();
      return true;
    }

    toggleAccessory(id) {
      const next = !this.accessoryState.get(id);
      this.setAccessoryEnabled(id, next);
      return next;
    }

    getExpressions() {
      if (!this.rig || !this.rig.expressions) return [];
      const labels = this.rig.expressionLabels || {};
      return Object.keys(this.rig.expressions).map((id) => ({
        id,
        label: labels[id] || id,
      }));
    }

    setExpressionLock(exprId) {
      if (exprId === null || exprId === '' || exprId === 'auto') {
        this.expressionLock = null;
      } else if (this.rig && this.rig.expressions && this.rig.expressions[exprId]) {
        this.expressionLock = exprId;
      }
      this._markActive();
      if (this.options.onStateChange) this.options.onStateChange();
    }

    getExpressionLock() {
      return this.expressionLock;
    }

    triggerKeyPress(code, label = '') {
      const now = performance.now();
      this._markActive(now);
      let idx = this.codeToKeyIndex.get(code);
      if (idx === undefined) {
        // Fallback deterministically by code hash
        idx = Math.abs(String(code || 'A').charCodeAt(0)) % this.keys.length;
      }
      const key = this.keys[idx];
      this.activeKeyIndices.set(idx, now + 170);

      if (key.hand === 'left') {
        this.targets.leftKeyX = key.cx;
        this.targets.leftKeyY = key.cy;
        // Snap keyboard aim directly to the new keycap if arm is already in flight or starting a fresh press
        if (this.armState.leftToKb < 0.25) {
          this.armState.leftKbX = key.cx;
          this.armState.leftKbY = key.cy;
        }
        this.leftHoldUntil = now + 150;
        this.leftKbUntil = now + 280;
        this.springs.leftArmDown.vel += 14;
        this.springs.hairSway.vel -= 2.4;
        this.lastKeySide = 'left';
      } else {
        this.targets.rightKeyX = key.cx;
        this.targets.rightKeyY = key.cy;
        if (this.armState.rightToKb < 0.25) {
          this.armState.rightKbX = key.cx;
          this.armState.rightKbY = key.cy;
        }
        this.rightHoldUntil = now + 150;
        this.rightKbUntil = now + 280;
        this.springs.rightArmDown.vel += 14;
        this.springs.hairSway.vel += 2.4;
        this.lastKeySide = 'right';
      }

      // Lively micro-squash on body + floating keycap bubble right over pressed key
      this.springs.bodySquash.vel += 4.6;
      this.lastKeyLabel = label || key.label || '';
      this.lastKeyTime = now;
      this.lastKeyX = key.cx;
      this.lastKeyY = key.cy;
    }

    triggerTypingDemo(durationMs = 2600) {
      this._clearDemoTimers();
      const now = performance.now();
      this._markActive(now);
      this._demoActiveUntil = now + durationMs;

      const sequence = [
        ['KeyK', 'K'], ['KeyU', 'U'], ['KeyR', 'R'], ['KeyO', 'O'],
        ['KeyC', 'C'], ['KeyA', 'A'], ['KeyT', 'T'], ['Space', 'SPACE'],
        ['KeyD', 'D'], ['KeyE', 'E'], ['KeyS', 'S'], ['KeyK', 'K'],
        ['KeyP', 'P'], ['KeyE', 'E'], ['KeyT', 'T'], ['Enter', '⏎'],
      ];
      const stepMs = Math.max(95, Math.floor(durationMs / sequence.length));
      sequence.forEach(([code, lbl], i) => {
        const timer = setTimeout(() => {
          if (this.destroyed) return;
          this.triggerKeyPress(code, lbl);
        }, i * stepMs);
        this._demoTimers.push(timer);
      });
    }

    triggerDizzy(durationMs = 2100) {
      const now = performance.now();
      this._markActive(now);
      this.dizzyUntil = Math.max(this.dizzyUntil, now + durationMs);
      this.springs.hairSway.vel += 7.5;
    }

    triggerPet(durationMs = 1700) {
      const now = performance.now();
      this._markActive(now);
      this.happyUntil = Math.max(this.happyUntil, now + durationMs);
      this.springs.happyBounce.vel += 8.0;
      this.springs.bodySquash.vel += 3.5;
    }

    setPointerNormalized(nx, ny) {
      const now = performance.now();
      this._markActive(now);
      const x = clamp(nx, -1, 1);
      const y = clamp(ny, -1, 1);
      this.targets.headYaw = x;
      this.targets.headPitch = y;
      this.targets.eyeX = x;
      this.targets.eyeY = y;
      this.targets.mouseX = x;
      this.targets.mouseY = y;
    }

    getFrameState() {
      const activeKeys = [];
      for (const idx of this.activeKeyIndices.keys()) {
        const k = this.keys[idx];
        if (k) {
          activeKeys.push({
            idx: k.idx,
            label: k.label,
            hand: k.hand,
            cx: k.cx,
            cy: k.cy,
            codes: k.codes ? k.codes.slice() : [],
          });
        }
      }
      const sl = this.armState.lastSolvedLeft;
      const sr = this.armState.lastSolvedRight;
      return Object.freeze({
        headYaw: this.springs.headYaw.v,
        headPitch: this.springs.headPitch.v,
        eyeX: this.springs.eyeX.v,
        eyeY: this.springs.eyeY.v,
        leftArmDown: clamp(this.armState.leftPress01, 0, 1),
        rightArmDown: clamp(this.armState.rightPress01, 0, 1),
        leftHand: sl ? { x: sl.actualHandX, y: sl.actualHandY, targetX: sl.targetX, targetY: sl.targetY, sLen: sl.sLen } : null,
        rightHand: sr ? { x: sr.actualHandX, y: sr.actualHandY, targetX: sr.targetX, targetY: sr.targetY, sLen: sr.sLen } : null,
        mousePalmRest: { ...this.armState.lastMousePalm },
        activeKeys,
        mouseX: this.springs.mouseX.v,
        mouseY: this.springs.mouseY.v,
        mousePressed: this.mousePressed,
        expression: this.currentExpression,
        dizzyIntensity: clamp(this.springs.dizzy.v, 0, 1),
        hairSway: clamp(this.springs.hairSway.v, -1, 1),
        breathPhase: this.breathPhase,
        lastKeyLabel: performance.now() - this.lastKeyTime < 680 ? this.lastKeyLabel : '',
      });
    }

    getStats() {
      return { ...this.stats };
    }

    // --- Internal input handling ---

    _bindHandlers() {
      this._onPointerMove = (e) => this._handlePointerMove(e);
      this._onPointerDown = (e) => this._handlePointerDown(e);
      this._onPointerUp = () => this._handlePointerUp();
      this._onKeyDown = (e) => this._handleKeyDown(e);
      this._onResize = () => this.resize();

      window.addEventListener('pointermove', this._onPointerMove, { passive: true });
      window.addEventListener('pointerdown', this._onPointerDown, { passive: true });
      window.addEventListener('pointerup', this._onPointerUp, { passive: true });
      window.addEventListener('pointercancel', this._onPointerUp, { passive: true });
      window.addEventListener('keydown', this._onKeyDown);
      window.addEventListener('resize', this._onResize, { passive: true });
    }

    _unbindHandlers() {
      window.removeEventListener('pointermove', this._onPointerMove);
      window.removeEventListener('pointerdown', this._onPointerDown);
      window.removeEventListener('pointerup', this._onPointerUp);
      window.removeEventListener('pointercancel', this._onPointerUp);
      window.removeEventListener('keydown', this._onKeyDown);
      window.removeEventListener('resize', this._onResize);
    }

    _clearDemoTimers() {
      while (this._demoTimers.length) {
        clearTimeout(this._demoTimers.pop());
      }
    }

    _markActive(now = performance.now()) {
      this.lastActivityAt = now;
    }

    _isIdle(now) {
      if (now - this.lastActivityAt < 2000) return false;
      if (now < this.dizzyUntil || now < this.happyUntil || now < this._demoActiveUntil) return false;
      if (this.mousePressed || this.activeKeyIndices.size > 0) return false;
      if (now < this.blinkEndAt) return false;
      return true;
    }

    _clientToLogical(clientX, clientY) {
      const rect = this.canvas.getBoundingClientRect();
      if (rect.width <= 0 || rect.height <= 0 || !this.rig) return null;
      return {
        x: ((clientX - rect.left) / rect.width) * this.rig.canvas.width,
        y: ((clientY - rect.top) / rect.height) * this.rig.canvas.height,
        rect,
      };
    }

    _isInPetZone(pt) {
      if (!pt || !this.rig) return false;
      const z = this.rig.petZone || { cx: 180, cy: 118, rx: 76, ry: 66 };
      const dx = (pt.x - z.cx) / z.rx;
      const dy = (pt.y - z.cy) / z.ry;
      return dx * dx + dy * dy <= 1.0;
    }

    _handlePointerMove(e) {
      if (!this.rig) return;
      const now = performance.now();
      this._markActive(now);

      const rect = this.canvas.getBoundingClientRect();
      const centerX = rect.left + rect.width * 0.5;
      const centerY = rect.top + rect.height * 0.44;
      const normSpanX = Math.max(rect.width * 0.85, 220);
      const normSpanY = Math.max(rect.height * 0.85, 200);

      const nx = clamp((e.clientX - centerX) / normSpanX, -1, 1);
      const ny = clamp((e.clientY - centerY) / normSpanY, -1, 1);

      // Gentle hair sway velocity proportional to horizontal pointer speed
      if (this._shake.lastX !== null) {
        const dx = e.clientX - this._shake.lastX;
        this.springs.hairSway.vel += clamp(dx * 0.045, -2.2, 2.2);
        this._trackShake(dx, now);
      }
      this._shake.lastX = e.clientX;

      this.targets.headYaw = nx;
      this.targets.headPitch = ny;
      this.targets.eyeX = nx;
      this.targets.eyeY = ny;
      this.targets.mouseX = nx;
      this.targets.mouseY = ny;

      // Head petting detection (stroking gently over the petZone)
      const pt = this._clientToLogical(e.clientX, e.clientY);
      if (this._isInPetZone(pt)) {
        if (this._pet.lastX !== null && now - this._pet.lastStrokeAt < 350) {
          const dist = Math.hypot(pt.x - this._pet.lastX, pt.y - this._pet.lastY);
          if (dist < 42) {
            this._pet.strokeDist += dist;
          }
          if (this._pet.strokeDist > 75 && now > this.dizzyUntil) {
            this.triggerPet(1500);
            this._pet.strokeDist = 0;
          }
        } else {
          this._pet.strokeDist = 0;
        }
        this._pet.lastX = pt.x;
        this._pet.lastY = pt.y;
        this._pet.lastStrokeAt = now;
      } else {
        this._pet.lastX = null;
        this._pet.strokeDist = 0;
      }
    }

    _trackShake(dx, now) {
      if (Math.abs(dx) < 3) return;
      const dir = dx > 0 ? 1 : -1;
      if (this._shake.lastDir === 0) {
        this._shake.lastDir = dir;
        this._shake.accumDx = dx;
        return;
      }
      if (dir === this._shake.lastDir) {
        this._shake.accumDx += dx;
      } else {
        if (Math.abs(this._shake.accumDx) >= 42) {
          this._shake.flips.push(now);
          // Prune flips older than 900ms
          while (this._shake.flips.length && now - this._shake.flips[0] > 900) {
            this._shake.flips.shift();
          }
          if (this._shake.flips.length >= 4) {
            this.triggerDizzy(1900);
            this._shake.flips.length = 0;
          }
        }
        this._shake.lastDir = dir;
        this._shake.accumDx = dx;
      }
    }

    _handlePointerDown(e) {
      if (!this.rig) return;
      const now = performance.now();
      this._markActive(now);

      // Ignore clicks on UI buttons so clicking pills doesn't confuse pet zone
      if (e.target && e.target.closest && e.target.closest('button, a, input, select')) {
        return;
      }

      const pt = this._clientToLogical(e.clientX, e.clientY);
      if (pt && e.target === this.canvas && this._isInPetZone(pt)) {
        this.triggerPet(1600);
        return;
      }

      this.mousePressed = true;
      if (this._isMouseLeft()) {
        this.springs.leftArmDown.vel += 10;
      } else {
        this.springs.rightArmDown.vel += 10;
      }
      this.springs.bodySquash.vel += 2.2;
    }

    _isMouseLeft() {
      const mp = this.desk.mousePlacement;
      return mp !== 'right';
    }

    _handlePointerUp() {
      this.mousePressed = false;
    }

    _handleKeyDown(e) {
      if (!this.rig) return;
      // Don't hijack shortcuts with Cmd/Ctrl+R, etc., but still animate regular typing
      if (e.metaKey || e.ctrlKey) return;
      const label = formatKeyLabel(e);
      this.triggerKeyPress(e.code, label);
    }

    // --- Physics step ---

    step(dt, now) {
      if (!this.rig) return;

      const motionScale = this.reducedMotion ? 0.25 : 1.0;

      // Breathing phase
      this.breathPhase = (this.breathPhase + dt * (this.reducedMotion ? 0.9 : 2.2)) % (Math.PI * 2);

      // Prune expired keycaps
      for (const [idx, exp] of this.activeKeyIndices) {
        if (now >= exp) this.activeKeyIndices.delete(idx);
      }

      // Compute active expression (respecting lock or natural priority: dizzy > happy > blink > normal)
      const isDizzy = this.expressionLock === 'dizzy' || (!this.expressionLock && now < this.dizzyUntil);
      const isHappy = this.expressionLock === 'happy' || (!this.expressionLock && now < this.happyUntil);

      if (this.expressionLock) {
        this.currentExpression = this.expressionLock;
      } else if (isDizzy && this.images.expressions.dizzy) {
        this.currentExpression = 'dizzy';
      } else if (isHappy && this.images.expressions.happy) {
        this.currentExpression = 'happy';
      } else {
        // Periodic natural blink (every 2.8s - 5.5s, 140ms closed)
        if (now >= this.nextBlinkAt) {
          this.blinkEndAt = now + 140;
          this.nextBlinkAt = now + 2800 + Math.random() * 2700;
        }
        if (now < this.blinkEndAt && this.images.expressions.blink) {
          this.currentExpression = 'blink';
        } else {
          this.currentExpression = 'normal';
        }
      }

      // Springs update
      const targetDizzy = isDizzy ? 1 : 0;
      stepSpring(this.springs.dizzy, targetDizzy, 90, 12, dt);

      const dizzyWobbleX = this.springs.dizzy.v * Math.sin(now * 0.015) * 0.42 * motionScale;
      const dizzyWobbleY = this.springs.dizzy.v * Math.cos(now * 0.019) * 0.22 * motionScale;

      stepSpring(this.springs.headYaw, clamp(this.targets.headYaw + dizzyWobbleX, -1.1, 1.1), 115, 16, dt);
      stepSpring(this.springs.headPitch, clamp(this.targets.headPitch + dizzyWobbleY, -1.1, 1.1), 115, 16, dt);
      stepSpring(this.springs.eyeX, this.targets.eyeX, 240, 22, dt);
      stepSpring(this.springs.eyeY, this.targets.eyeY, 240, 22, dt);

      // Secondary hair sway chases head yaw velocity with softer spring lag
      const targetSway = clamp(-this.springs.headYaw.vel * 0.14 + dizzyWobbleX * 0.85, -1, 1);
      stepSpring(this.springs.hairSway, targetSway, 55, 7.5, dt);

      // Left & right arm reach & press envelope (generic for mousePlacement: "left" or "right")
      const mouseOnLeft = this._isMouseLeft();
      const leftHoldingKey = now < this.leftHoldUntil;
      const rightHoldingKey = now < this.rightHoldUntil;
      const targetLeftToKb = mouseOnLeft ? (now < this.leftKbUntil ? 1 : 0) : (now < this.leftKbUntil ? 1 : 0);
      const targetRightToKb = mouseOnLeft ? (now < this.rightKbUntil ? 1 : 0) : (now < this.rightKbUntil ? 1 : 0);
      const targetLeftPress = (leftHoldingKey || (mouseOnLeft && this.mousePressed && !targetLeftToKb)) ? 1 : 0;
      const targetRightPress = (rightHoldingKey || (!mouseOnLeft && this.mousePressed && !targetRightToKb)) ? 1 : 0;

      // Fast ~45ms attack (tau=0.014s), smooth ~160ms release (tau=0.055s)
      this.armState.leftPress01 = expApproach(
        this.armState.leftPress01,
        targetLeftPress,
        targetLeftPress > this.armState.leftPress01 ? 0.014 : 0.055,
        dt
      );
      this.armState.rightPress01 = expApproach(
        this.armState.rightPress01,
        targetRightPress,
        targetRightPress > this.armState.rightPress01 ? 0.014 : 0.055,
        dt
      );

      // Fast reach onto keyboard (~42ms attack) and smooth glide back to rest/mouse (~280ms return)
      this.armState.leftToKb = expApproach(
        this.armState.leftToKb,
        targetLeftToKb,
        targetLeftToKb > this.armState.leftToKb ? 0.013 : 0.085,
        dt
      );
      this.armState.rightToKb = expApproach(
        this.armState.rightToKb,
        targetRightToKb,
        targetRightToKb > this.armState.rightToKb ? 0.013 : 0.075,
        dt
      );

      // Fast keycap-to-keycap tracking (~40ms) so rapid consecutive keys hit dead-center
      this.armState.leftKbX = expApproach(this.armState.leftKbX, this.targets.leftKeyX, 0.013, dt);
      this.armState.leftKbY = expApproach(this.armState.leftKbY, this.targets.leftKeyY, 0.013, dt);
      this.armState.rightKbX = expApproach(this.armState.rightKbX, this.targets.rightKeyX, 0.013, dt);
      this.armState.rightKbY = expApproach(this.armState.rightKbY, this.targets.rightKeyY, 0.013, dt);

      stepSpring(this.springs.leftArmDown, targetLeftPress, 320, 22, dt);
      stepSpring(this.springs.rightArmDown, targetRightPress, 320, 22, dt);
      stepSpring(this.springs.leftArmToKb, targetLeftToKb, 160, 18, dt);
      stepSpring(this.springs.rightArmToKb, targetRightToKb, 160, 18, dt);

      // Body squash & happy bounce settle back to 0
      stepSpring(this.springs.bodySquash, 0, 190, 15, dt);
      stepSpring(this.springs.happyBounce, isHappy && !this.reducedMotion ? Math.sin(now * 0.014) * 0.35 : 0, 130, 13, dt);

      // Mouse smooth glide
      stepSpring(this.springs.mouseX, this.targets.mouseX, 160, 18, dt);
      stepSpring(this.springs.mouseY, this.targets.mouseY, 160, 18, dt);
    }

    // --- Fast Canvas 2D Render Pipeline (<= 4 ms/frame) ---

    render(now) {
      if (!this.loaded || !this.rig) return;
      const ctx = this.ctx;
      const W = this.rig.canvas.width;
      const H = this.rig.canvas.height;
      const p = this.rig.parallax;
      const anchors = this.rig.anchors;
      const motionScale = this.reducedMotion ? 0.25 : 1.0;

      ctx.setTransform(1, 0, 0, 1, 0, 0);
      ctx.clearRect(0, 0, this.canvas.width, this.canvas.height);
      ctx.setTransform(this._scaleX, 0, 0, this._scaleY, 0, 0);
      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = 'high';

      const yaw = this.springs.headYaw.v * motionScale;
      const pitch = this.springs.headPitch.v * motionScale;
      const shiftX = yaw * p.maxHeadShiftX;
      const shiftY = pitch * p.maxHeadShiftY;
      const tiltRad = (yaw * p.maxHeadTiltDeg + this.springs.dizzy.v * Math.sin(now * 0.014) * 6.5 * motionScale) * Math.PI / 180;
      const hairSwayPx = this.springs.hairSway.v * 5.2 * motionScale;

      const breathY = Math.sin(this.breathPhase) * 1.45 * motionScale;
      const squash = clamp(this.springs.bodySquash.v, -0.35, 0.45) * motionScale;
      const happyHop = this.springs.happyBounce.v * 3.8 * motionScale;
      const bodySy = 1 - squash * 0.045 + Math.sin(this.breathPhase) * 0.009 * motionScale;
      const bodySx = 1 + squash * 0.032;
      const headOffsetY = breathY * 1.15 - happyHop + squash * 3.6;

      // Helper: draw full-canvas 720x640 layer transformed around neck anchor
      const drawHeadLayer = (img, parallaxFactor, extraX = 0, extraY = 0, extraTilt = 0) => {
        if (!img) return;
        ctx.save();
        ctx.translate(
          anchors.neck.x + shiftX * parallaxFactor + extraX,
          anchors.neck.y + shiftY * parallaxFactor + headOffsetY + extraY
        );
        ctx.rotate(tiltRad + extraTilt);
        ctx.translate(-anchors.neck.x, -anchors.neck.y);
        ctx.drawImage(img, 0, 0, W, H);
        ctx.restore();
      };

      // 1. Optional accessories behind back hair (e.g. wings)
      this._drawAccessories(ctx, 'behindBackHair', now, {
        W, H, anchors, shiftX, shiftY, tiltRad, hairSwayPx, breathY, headOffsetY, motionScale,
      });

      // 2. Back hair (reverse parallax -0.45x + soft sway lag)
      drawHeadLayer(
        this.images.layers.backHair,
        p.backHair,
        hairSwayPx * 0.75,
        0,
        this.springs.hairSway.v * 0.028 * motionScale
      );

      // 3. Body (breathing + typing squash)
      if (this.images.layers.body) {
        ctx.save();
        ctx.translate(anchors.neck.x, 250);
        ctx.scale(bodySx, bodySy);
        ctx.translate(-anchors.neck.x, -250 + breathY - happyHop * 0.5);
        ctx.drawImage(this.images.layers.body, 0, 0, W, H);
        ctx.restore();
      }

      // 4. Desk: Mechanical Keyboard & Rounded Mouse (generic vector props driven by rig.desk)
      this._drawDesk(ctx, now);

      // 5 & 6. Exact 2D Reach-Solved Arms drawn cleanly ON TOP of the desk
      const mouseOnLeft = this._isMouseLeft();
      const shoulderBobY = breathY - happyHop * 0.4;
      const mx = this.mouseGeom.cx + this.springs.mouseX.v * 7.5;
      const my = this.mouseGeom.cy + this.springs.mouseY.v * 4.5;
      const mousePalmX = mx;
      const mousePalmY = my - 4;
      this.armState.lastMousePalm = { x: mousePalmX, y: mousePalmY };

      // Helper to render one arm with exact 2D shoulder-to-target transform
      const drawSolvedArm = (img, tx) => {
        if (!img || !tx) return;
        ctx.save();
        ctx.translate(tx.finalShoulderX, tx.finalShoulderY);
        ctx.rotate(tx.at);
        ctx.scale(tx.sLen, tx.sPerp);
        ctx.rotate(-tx.a0);
        ctx.translate(-tx.baseShoulderX, -tx.baseShoulderY);
        ctx.drawImage(img, 0, 0, W, H);
        ctx.restore();
      };

      // Solve viewer-LEFT arm target (mouse palm rest <-> viewer-left keyboard keycaps)
      const leftToKb = clamp(this.armState.leftToKb, 0, 1);
      const leftPress = clamp(this.armState.leftPress01, 0, 1);
      const leftRestX = mouseOnLeft ? mousePalmX : this.handTips.left.x;
      const leftRestY = mouseOnLeft ? mousePalmY : this.handTips.left.y;
      const leftTargetX = lerp(leftRestX, this.armState.leftKbX, leftToKb);
      // Slight gentle hover (-3.5px) when releasing above keyboard, snapping dead-center onto (keyX, keyY + 2) on press
      const leftKbHoverY = this.armState.leftKbY - 3.5 * (1 - leftPress);
      const leftTargetY = lerp(leftRestY, leftKbHoverY, leftToKb);
      const solvedLeft = solveArmTransform(
        anchors.leftShoulder,
        this.handTips.left,
        leftTargetX,
        leftTargetY,
        leftPress,
        shoulderBobY
      );
      this.armState.lastSolvedLeft = solvedLeft;

      // Solve viewer-RIGHT arm target (resting hand / mouse palm rest <-> viewer-right keyboard keycaps)
      const rightToKb = clamp(this.armState.rightToKb, 0, 1);
      const rightPress = clamp(this.armState.rightPress01, 0, 1);
      const rightRestX = mouseOnLeft ? this.handTips.right.x : mousePalmX;
      const rightRestY = mouseOnLeft ? this.handTips.right.y : mousePalmY;
      const rightTargetX = lerp(rightRestX, this.armState.rightKbX, rightToKb);
      const rightKbHoverY = this.armState.rightKbY - 3.5 * (1 - rightPress);
      const rightTargetY = lerp(rightRestY, rightKbHoverY, rightToKb);
      const solvedRight = solveArmTransform(
        anchors.rightShoulder,
        this.handTips.right,
        rightTargetX,
        rightTargetY,
        rightPress,
        shoulderBobY
      );
      this.armState.lastSolvedRight = solvedRight;

      // Draw active pressing arm on top if both arms are near keyboard center
      if (this.lastKeySide === 'left' && leftPress > rightPress) {
        drawSolvedArm(this.images.layers.rightArm, solvedRight);
        drawSolvedArm(this.images.layers.leftArm, solvedLeft);
      } else {
        drawSolvedArm(this.images.layers.leftArm, solvedLeft);
        drawSolvedArm(this.images.layers.rightArm, solvedRight);
      }

      // 7. Head Base (+0.40x parallax + tilt)
      drawHeadLayer(this.images.layers.headBase, p.headBase);

      // 8. Active Expression (+1.00x parallax) + Independent Pupils (only when expression === 'normal')
      const exprImg = this.images.expressions[this.currentExpression] || this.images.expressions.normal;
      if (exprImg) {
        ctx.save();
        ctx.translate(
          anchors.neck.x + shiftX * p.face,
          anchors.neck.y + shiftY * p.face + headOffsetY
        );
        ctx.rotate(tiltRad);
        ctx.translate(-anchors.neck.x, -anchors.neck.y);

        ctx.drawImage(exprImg, 0, 0, W, H);

        // Draw cursor-tracking pupils cleanly clipped inside eye sockets (if rig defines eyeSockets)
        if (this.currentExpression === 'normal' && this.images.layers.pupils) {
          const px = this.springs.eyeX.v * p.pupils.x * motionScale;
          const py = this.springs.eyeY.v * p.pupils.y * motionScale;

          if (Array.isArray(this.rig.eyeSockets) && this.rig.eyeSockets.length > 0) {
            ctx.save();
            ctx.beginPath();
            for (const s of this.rig.eyeSockets) {
              ctx.moveTo(s.cx + s.rx, s.cy);
              ctx.ellipse(s.cx, s.cy, s.rx, s.ry, ((s.rotDeg || 0) * Math.PI) / 180, 0, Math.PI * 2);
            }
            ctx.clip();
            ctx.drawImage(this.images.layers.pupils, px, py, W, H);
            ctx.restore();
          } else {
            ctx.drawImage(this.images.layers.pupils, px, py, W, H);
          }
        }
        ctx.restore();
      }

      // 9. Front Hair (+1.25x parallax + secondary hairSway spring lag)
      drawHeadLayer(
        this.images.layers.frontHair,
        p.frontHair,
        hairSwayPx,
        0,
        this.springs.hairSway.v * 0.022 * motionScale
      );

      // 10. Optional accessories above front hair (e.g. flower crown)
      this._drawAccessories(ctx, 'aboveFrontHair', now, {
        W, H, anchors, shiftX, shiftY, tiltRad, hairSwayPx, breathY, headOffsetY, motionScale,
      });

      // 11. Subtle lightweight overlay FX (dizzy orbiting stars + transient keycap pill)
      if (this.springs.dizzy.v > 0.12) {
        this._drawDizzyStars(ctx, now, anchors, shiftX, shiftY + headOffsetY, this.springs.dizzy.v);
      }
      if (this.lastKeyLabel && now - this.lastKeyTime < 680) {
        this._drawKeyBubble(ctx, now);
      }
    }

    _drawAccessories(ctx, slot, now, t) {
      if (!Array.isArray(this.rig.accessories)) return;
      for (const acc of this.rig.accessories) {
        if (acc.zSlot !== slot) continue;
        if (!this.accessoryState.get(acc.id)) continue;
        const img = this.images.accessories[acc.id];
        if (!img) continue;

        const pf = typeof acc.parallaxFactor === 'number' ? acc.parallaxFactor : 1.0;
        const sf = typeof acc.swayFactor === 'number' ? acc.swayFactor : 0.3;

        ctx.save();
        if (slot === 'behindBackHair') {
          // Gentle wing flutter synced to breathing phase
          const flutter = Math.sin(this.breathPhase * 1.5) * 0.03 * sf * t.motionScale;
          ctx.translate(t.anchors.neck.x + t.shiftX * pf, t.anchors.neck.y + 12 + t.breathY * 1.1);
          ctx.scale(1 + Math.sin(this.breathPhase * 1.5) * 0.022 * t.motionScale, 1 - flutter);
          ctx.rotate(t.tiltRad * 0.28);
          ctx.translate(-t.anchors.neck.x, -(t.anchors.neck.y + 12));
          ctx.drawImage(img, 0, 0, t.W, t.H);
        } else {
          // Lock aboveFrontHair accessories (e.g. flower crown) directly to the exact frontHair
          // neck-pivoted tilt, parallax shift, hair sway, and breath bob so they never drift off!
          const frontPf = typeof acc.parallaxFactor === 'number' ? acc.parallaxFactor : this.rig.parallax.frontHair;
          const swayWeight = typeof acc.swayFactor === 'number' ? acc.swayFactor : 1.0;
          ctx.translate(
            t.anchors.neck.x + t.shiftX * frontPf + t.hairSwayPx * swayWeight,
            t.anchors.neck.y + t.shiftY * frontPf + t.headOffsetY
          );
          ctx.rotate(t.tiltRad + this.springs.hairSway.v * 0.022 * swayWeight * t.motionScale);
          ctx.translate(-t.anchors.neck.x, -t.anchors.neck.y);
          ctx.drawImage(img, 0, 0, t.W, t.H);
        }
        ctx.restore();
      }
    }

    _drawDesk(ctx, now) {
      const d = this.desk;
      const kb = this.kbGeom;
      const mg = this.mouseGeom;

      // Soft contact shadows under keyboard and mouse
      ctx.fillStyle = d.shadow;
      roundedRectPath(ctx, kb.x - 4, kb.y + kb.h - 2, kb.w + 8, 13, 8);
      ctx.fill();

      const mx = mg.cx + this.springs.mouseX.v * 7.5;
      const my = mg.cy + this.springs.mouseY.v * 4.5;
      ctx.beginPath();
      ctx.ellipse(mx, my + mg.ry - 3, mg.rx + 3, 8.5, 0, 0, Math.PI * 2);
      ctx.fill();

      // Mechanical keyboard 3D outer shell (side lip + top body)
      roundedRectPath(ctx, kb.x, kb.y + 4, kb.w, kb.h + 3, kb.radius);
      ctx.fillStyle = d.caseSide;
      ctx.fill();
      ctx.strokeStyle = d.outline;
      ctx.lineWidth = 2.0;
      ctx.stroke();

      roundedRectPath(ctx, kb.x, kb.y, kb.w, kb.h, kb.radius);
      ctx.fillStyle = d.caseTop;
      ctx.fill();
      ctx.stroke();

      // Recessed inner switch plate
      roundedRectPath(ctx, kb.x + 5, kb.y + 4, kb.w - 10, kb.h - 10, 6);
      ctx.fillStyle = d.plate;
      ctx.fill();

      // 3D beveled keycaps
      for (let i = 0; i < this.keys.length; i++) {
        const k = this.keys[i];
        const pressed = this.activeKeyIndices.has(i);
        const dip = pressed ? 1.8 : 0;

        // Crisp warm + sky glow halo on pressed keycap so the lit key visibly radiates around the chibi hand
        if (pressed) {
          ctx.fillStyle = d.pressGlow;
          roundedRectPath(ctx, k.x - 4.5, k.y - 4.5, k.w + 9, k.h + 9, 6);
          ctx.fill();
          ctx.fillStyle = d.pressTop;
          ctx.globalAlpha = 0.35;
          roundedRectPath(ctx, k.x - 2.5, k.y - 2.5, k.w + 5, k.h + 5, 4.5);
          ctx.fill();
          ctx.globalAlpha = 1;
        }

        // Keycap skirt (3D bottom edge)
        roundedRectPath(ctx, k.x, k.y + 1.4, k.w, k.h, 2.8);
        ctx.fillStyle = pressed ? d.pressSide : k.accent ? d.accentSide : d.keySide;
        ctx.fill();

        // Keycap top surface
        roundedRectPath(ctx, k.x, k.y + dip, k.w, k.h - 1.2, 2.5);
        ctx.fillStyle = pressed ? d.pressTop : k.accent ? d.accentTop : d.keyTop;
        ctx.fill();
      }

      // Cute rounded desktop mouse (facing-viewer 180-deg perspective matching KuroCat:
      // smooth rounded palm back faces UPWARD under the wrist; left/right click buttons
      // divider + scroll wheel point DOWNWARD toward the viewer!)
      ctx.save();
      ctx.translate(mx, my);

      // Mouse 3D side base
      ctx.beginPath();
      ctx.ellipse(0, 4, mg.rx, mg.ry - 2, 0, 0, Math.PI * 2);
      ctx.fillStyle = d.mouseSide;
      ctx.fill();
      ctx.strokeStyle = d.outline;
      ctx.lineWidth = 2.0;
      ctx.stroke();

      // Mouse top shell
      ctx.beginPath();
      ctx.ellipse(0, 0, mg.rx, mg.ry - 2, 0, 0, Math.PI * 2);
      ctx.fillStyle = d.mouseTop;
      ctx.fill();
      ctx.stroke();

      // Primary-click highlight lobe pointing DOWNWARD (index finger side:
      // viewer's right-lower lobe when mouse is under character's anatomical right hand on viewer's left!)
      if (this.mousePressed) {
        ctx.save();
        ctx.beginPath();
        ctx.ellipse(0, 0, mg.rx - 1, mg.ry - 3, 0, 0, Math.PI * 2);
        ctx.clip();
        ctx.fillStyle = d.mouseClick;
        if (this._isMouseLeft()) {
          ctx.fillRect(0, 1, mg.rx, mg.ry);
        } else {
          ctx.fillRect(-mg.rx, 1, mg.rx, mg.ry);
        }
        ctx.restore();
      }

      // Facing-viewer button divider (smooth palm back on top y < 2, click buttons below y > 2!)
      ctx.beginPath();
      ctx.moveTo(-mg.rx + 2, 2);
      ctx.lineTo(mg.rx - 2, 2);
      ctx.moveTo(0, 2);
      ctx.lineTo(0, mg.ry - 3);
      ctx.strokeStyle = d.outline;
      ctx.lineWidth = 1.4;
      ctx.stroke();

      // Scroll wheel pointing DOWNWARD toward the viewer
      roundedRectPath(ctx, -2.6, 4.5, 5.2, 8.0, 2.5);
      ctx.fillStyle = this.mousePressed ? d.accentTop : d.mouseWheel;
      ctx.fill();
      ctx.strokeStyle = d.outline;
      ctx.lineWidth = 1.2;
      ctx.stroke();

      ctx.restore();
    }

    _drawDizzyStars(ctx, now, anchors, ox, oy, intensity) {
      const cx = anchors.faceCenter.x + ox * 0.9;
      const cy = 44 + oy * 0.5;
      const t = now * 0.0052;
      ctx.save();
      ctx.globalAlpha = clamp(intensity, 0, 1);
      for (let i = 0; i < 3; i++) {
        const ang = t + (i * Math.PI * 2) / 3;
        const sx = cx + Math.cos(ang) * 44;
        const sy = cy + Math.sin(ang) * 11;
        const r = 5.4 + Math.sin(ang) * 1.4;
        ctx.save();
        ctx.translate(sx, sy);
        ctx.rotate(ang * 0.8);
        ctx.beginPath();
        for (let p = 0; p < 8; p++) {
          const rad = p % 2 === 0 ? r : r * 0.42;
          const a = (p * Math.PI) / 4;
          if (p === 0) ctx.moveTo(Math.cos(a) * rad, Math.sin(a) * rad);
          else ctx.lineTo(Math.cos(a) * rad, Math.sin(a) * rad);
        }
        ctx.closePath();
        ctx.fillStyle = '#FFE468';
        ctx.strokeStyle = '#9C711C';
        ctx.lineWidth = 1.2;
        ctx.fill();
        ctx.stroke();
        ctx.restore();
      }
      ctx.restore();
    }

    _drawKeyBubble(ctx, now) {
      const age = (now - this.lastKeyTime) / 680;
      if (age >= 1) return;
      const alpha = age < 0.15 ? age / 0.15 : 1 - (age - 0.15) / 0.85;
      const W = this.rig ? this.rig.canvas.width : 360;
      const bx = clamp(this.lastKeyX, 24, W - 24);
      const by = Math.min(this.kbGeom.y - 12, this.lastKeyY - 24) - age * 14;
      const text = this.lastKeyLabel;

      ctx.save();
      ctx.globalAlpha = clamp(alpha, 0, 1);
      ctx.font = '700 10.5px -apple-system, BlinkMacSystemFont, "SF Pro Text", sans-serif';
      const tw = Math.max(18, ctx.measureText(text).width + 12);
      const th = 19;
      roundedRectPath(ctx, bx - tw * 0.5, by - th * 0.5, tw, th, 6);
      ctx.fillStyle = '#FFFFFF';
      ctx.strokeStyle = this.desk.outline;
      ctx.lineWidth = 1.6;
      ctx.fill();
      ctx.stroke();

      ctx.fillStyle = this.desk.outline;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText(text, bx, by + 0.5);
      ctx.restore();
    }

    _recordTelemetry(now, renderMs) {
      this._renderTimes.push(renderMs);
      if (this._renderTimes.length > 60) this._renderTimes.shift();
      let sum = 0;
      for (let i = 0; i < this._renderTimes.length; i++) sum += this._renderTimes[i];
      this.stats.avgRenderMs = sum / this._renderTimes.length;

      this._frameTimestamps.push(now);
      while (this._frameTimestamps.length > 1 && now - this._frameTimestamps[0] > 1000) {
        this._frameTimestamps.shift();
      }
      this.stats.fps = this._frameTimestamps.length;
    }
  }

  global.KuroChibiEngine = ChibiEngine;
})(typeof window !== 'undefined' ? window : globalThis);
