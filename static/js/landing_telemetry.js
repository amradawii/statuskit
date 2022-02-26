(function () {
  "use strict";

  var container = document.getElementById("sk-telemetry-stage");
  if (!container) return;

  var glCanvas = document.getElementById("sk-telemetry-webgl");
  var hudCanvas = document.getElementById("sk-telemetry-hud");
  if (!glCanvas || !hudCanvas) return;

  var statusEl = document.getElementById("sk-telemetry-status");
  var latencyEl = document.getElementById("sk-telemetry-latency");
  var modeButtons = container.querySelectorAll("[data-telemetry-mode]");
  var stepCards = document.querySelectorAll("[data-telemetry-step]");

  var reducedMotion =
    window.matchMedia &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  var state = {
    mode: "outage", // "outage" | "glitch"
    cycleTime: reducedMotion ? 7.4 : 6.6,
    manualHoldUntil: 0,
    width: 960,
    height: 290,
    dpr: Math.min(window.devicePixelRatio || 1, 2),
    lastTs: 0,
    activeStep: 1,
    visible: true,
  };

  var CYCLE_DURATION = 13.5;

  // Color palette matching StatusKit light theme (normalized 0..1 for GLSL)
  var COLORS = {
    violet: [0.427, 0.157, 0.851],
    amber: [0.792, 0.541, 0.016],
    red: [0.863, 0.149, 0.149],
    green: [0.086, 0.639, 0.290],
  };

  // --- WebGL 1 Perspective Telemetry Field Shader ---
  var gl = null;
  var glProgram = null;
  var glUniforms = {};

  var VERT_SRC = [
    "attribute vec2 a_pos;",
    "varying vec2 v_uv;",
    "void main() {",
    "  v_uv = a_pos * 0.5 + 0.5;",
    "  gl_Position = vec4(a_pos, 0.0, 1.0);",
    "}",
  ].join("\n");

  var FRAG_SRC = [
    "precision mediump float;",
    "varying vec2 v_uv;",
    "uniform vec2 u_res;",
    "uniform float u_time;",
    "uniform float u_progress;",
    "uniform vec3 u_accent;",
    "uniform float u_alert;",
    "",
    "float gridLine(vec2 p, float spacing, float thickness) {",
    "  vec2 g = abs(fract(p / spacing - 0.5) - 0.5) / (thickness / spacing);",
    "  float line = min(g.x, g.y);",
    "  return 1.0 - clamp(line, 0.0, 1.0);",
    "}",
    "",
    "void main() {",
    "  vec2 uv = v_uv;",
    "  vec2 px = uv * u_res;",
    "  // Studio warm light ground (#ffffff -> #fafaf9)",
    "  vec3 base = mix(vec3(0.984, 0.984, 0.980), vec3(1.0, 1.0, 1.0), uv.y);",
    "",
    "  // Fine architectural coordinate mesh",
    "  float minorGrid = gridLine(px, 28.0, 1.0) * 0.045;",
    "  float majorGrid = gridLine(px, 112.0, 1.15) * 0.065;",
    "  vec3 col = mix(base, vec3(0.76, 0.75, 0.73), minorGrid + majorGrid);",
    "",
    "  // Subtle 3D perspective telemetry horizon floor in lower half",
    "  if (uv.y < 0.52) {",
    "    float depth = clamp((0.52 - uv.y) / 0.52, 0.02, 1.0);",
    "    float z = 1.0 / (depth + 0.14);",
    "    float xPersp = (uv.x - 0.5) * z * 1.45;",
    "    float zScroll = z * 0.55 - u_time * 0.42;",
    "    float pGrid = gridLine(vec2(xPersp, zScroll), 0.45, 0.014);",
    "    float fade = smoothstep(0.0, 0.35, depth) * (1.0 - smoothstep(0.65, 1.0, depth));",
    "    col = mix(col, u_accent, pGrid * fade * 0.11);",
    "  }",
    "",
    "  // Harmonic WebGL carrier waves synced to probe state",
    "  float waveY1 = 0.32 + 0.045 * sin(uv.x * 13.0 - u_time * 2.4)",
    "                      + 0.020 * sin(uv.x * 29.0 + u_time * 1.5);",
    "  float waveY2 = 0.32 + 0.032 * cos(uv.x * 9.5 - u_time * 1.7 + 1.1);",
    "  float dist1 = abs(uv.y - waveY1);",
    "  float dist2 = abs(uv.y - waveY2);",
    "  float halo1 = exp(-dist1 * 34.0) * 0.13;",
    "  float line1 = smoothstep(0.006, 0.001, dist1) * 0.24;",
    "  float line2 = smoothstep(0.005, 0.001, dist2) * 0.12;",
    "  col = mix(col, u_accent, clamp(halo1 + line1 + line2, 0.0, 0.35));",
    "",
    "  // Sweeping confirmation radar scan beam along x",
    "  float scanX = fract(u_progress);",
    "  float scanDist = abs(uv.x - scanX);",
    "  float scanGlow = exp(-scanDist * 18.0) * 0.085;",
    "  float scanLine = smoothstep(0.003, 0.0, scanDist) * 0.22;",
    "  col = mix(col, u_accent, clamp(scanGlow + scanLine, 0.0, 0.28));",
    "",
    "  // Concentric telemetry ripple at active probe focal point",
    "  vec2 focus = vec2(mix(0.14, 0.86, clamp(u_progress, 0.0, 1.0)), 0.68);",
    "  vec2 dVec = (uv - focus) * vec2(u_res.x / u_res.y, 1.0);",
    "  float r = length(dVec);",
    "  float ring = sin(r * 34.0 - u_time * 4.5) * 0.5 + 0.5;",
    "  float ringMask = exp(-r * 6.5) * smoothstep(0.02, 0.08, r);",
    "  col = mix(col, u_accent, ring * ringMask * (0.10 + 0.08 * u_alert));",
    "",
    "  gl_FragColor = vec4(col, 1.0);",
    "}",
  ].join("\n");

  function compileShader(context, type, src) {
    var sh = context.createShader(type);
    if (!sh) return null;
    context.shaderSource(sh, src);
    context.compileShader(sh);
    if (!context.getShaderParameter(sh, context.COMPILE_STATUS)) {
      context.deleteShader(sh);
      return null;
    }
    return sh;
  }

  function initWebGL() {
    try {
      var opts = {
        alpha: false,
        antialias: true,
        preserveDrawingBuffer: true,
        powerPreference: "low-power",
      };
      gl =
        glCanvas.getContext("webgl", opts) ||
        glCanvas.getContext("experimental-webgl", opts);
      if (!gl) return false;

      var vs = compileShader(gl, gl.VERTEX_SHADER, VERT_SRC);
      var fs = compileShader(gl, gl.FRAGMENT_SHADER, FRAG_SRC);
      if (!vs || !fs) {
        gl = null;
        return false;
      }

      glProgram = gl.createProgram();
      gl.attachShader(glProgram, vs);
      gl.attachShader(glProgram, fs);
      gl.linkProgram(glProgram);
      if (!gl.getProgramParameter(glProgram, gl.LINK_STATUS)) {
        gl = null;
        glProgram = null;
        return false;
      }

      gl.useProgram(glProgram);
      var buf = gl.createBuffer();
      gl.bindBuffer(gl.ARRAY_BUFFER, buf);
      gl.bufferData(
        gl.ARRAY_BUFFER,
        new Float32Array([-1, -1, 1, -1, -1, 1, -1, 1, 1, -1, 1, 1]),
        gl.STATIC_DRAW
      );
      var posLoc = gl.getAttribLocation(glProgram, "a_pos");
      gl.enableVertexAttribArray(posLoc);
      gl.vertexAttribPointer(posLoc, 2, gl.FLOAT, false, 0, 0);

      glUniforms = {
        res: gl.getUniformLocation(glProgram, "u_res"),
        time: gl.getUniformLocation(glProgram, "u_time"),
        progress: gl.getUniformLocation(glProgram, "u_progress"),
        accent: gl.getUniformLocation(glProgram, "u_accent"),
        alert: gl.getUniformLocation(glProgram, "u_alert"),
      };
      return true;
    } catch (_err) {
      gl = null;
      return false;
    }
  }

  var hasWebGL = initWebGL();
  var hudCtx = hudCanvas.getContext("2d");

  function resize() {
    var rect = glCanvas.getBoundingClientRect();
    var w = Math.max(320, Math.round(rect.width));
    var h = Math.max(240, Math.round(rect.height));
    state.width = w;
    state.height = h;
    state.dpr = Math.min(window.devicePixelRatio || 1, 2);

    glCanvas.width = Math.round(w * state.dpr);
    glCanvas.height = Math.round(h * state.dpr);
    hudCanvas.width = Math.round(w * state.dpr);
    hudCanvas.height = Math.round(h * state.dpr);
    if (gl) {
      gl.viewport(0, 0, glCanvas.width, glCanvas.height);
    }
  }

  function getPhaseSnapshot(t) {
    // Normalize into [0, CYCLE_DURATION)
    var ct = ((t % CYCLE_DURATION) + CYCLE_DURATION) % CYCLE_DURATION;

    if (state.mode === "glitch") {
      // Transient drop scenario: steady -> Failure #1 (amber, silent) -> 20s re-check passes (green, 0 alerts)
      if (ct < 3.0) {
        return {
          step: 0,
          activeNode: 1,
          progress: 0.14 + (ct / 3.0) * 0.24,
          color: COLORS.violet,
          hex: "#6d28d9",
          alert: 0.0,
          status: "Steady probes · HTTP 200 across all monitors",
          latency: "138 ms · 0 alerts",
          countdown: "",
        };
      }
      if (ct < 7.5) {
        var frac1 = (ct - 3.0) / 4.5;
        var secsLeft = Math.max(1, Math.ceil((1 - frac1) * 20));
        return {
          step: 1,
          activeNode: 2,
          progress: 0.38 + frac1 * 0.26,
          color: COLORS.amber,
          hex: "#ca8a04",
          alert: 0.6,
          status: "1st check timed out · holding alerts, re-checking in " + secsLeft + " s",
          latency: "TIMEOUT · silent re-check",
          countdown: "+" + secsLeft + "s",
        };
      }
      var fracRec = (ct - 7.5) / 6.0;
      return {
        step: 3,
        activeNode: 3,
        progress: 0.64 + fracRec * 0.34,
        color: COLORS.green,
        hex: "#16a34a",
        alert: 0.0,
        status: "Confirmation probe passed · transient drop ignored, 0 alerts sent",
        latency: "141 ms · false alarm avoided",
        countdown: "OK",
      };
    }

    // Real outage scenario:
    // 0.0 - 2.4: Steady operational probes
    // 2.4 - 6.2: STEP 01 — 1st failure detected, holding alerts, +20s re-check queued
    // 6.2 - 10.2: STEP 02 — 2nd failure confirmed -> incident opened & 1 alert dispatched
    // 10.2 - 13.5: STEP 03 — Recovery probe passes -> auto-resolved with outage duration
    if (ct < 2.4) {
      return {
        step: 0,
        activeNode: 1,
        progress: 0.14 + (ct / 2.4) * 0.22,
        color: COLORS.violet,
        hex: "#6d28d9",
        alert: 0.0,
        status: "Steady probes · HTTP 200 every 60 s",
        latency: "138 ms · operational",
        countdown: "",
      };
    }
    if (ct < 6.2) {
      var f1 = (ct - 2.4) / 3.8;
      var rem = Math.max(1, Math.ceil((1 - f1) * 20));
      return {
        step: 1,
        activeNode: 2,
        progress: 0.36 + f1 * 0.26,
        color: COLORS.amber,
        hex: "#ca8a04",
        alert: 0.55,
        status: "STEP 01 · 1st failure detected — silent re-check queued (+" + rem + " s)",
        latency: "10,002 ms timeout · 0 alerts",
        countdown: "+" + rem + "s",
      };
    }
    if (ct < 10.2) {
      var f2 = (ct - 6.2) / 4.0;
      return {
        step: 2,
        activeNode: 3,
        progress: 0.62 + f2 * 0.24,
        color: COLORS.red,
        hex: "#dc2626",
        alert: 1.0,
        status: "STEP 02 · 2nd failure confirmed — incident opened, 1 team alert sent",
        latency: "DOWN · deduplicated alert",
        countdown: "2/2 FAIL",
      };
    }
    var f3 = (ct - 10.2) / 3.3;
    return {
      step: 3,
      activeNode: 3,
      progress: 0.86 + f3 * 0.12,
      color: COLORS.green,
      hex: "#16a34a",
      alert: 0.15,
      status: "STEP 03 · Checks passing again — incident auto-resolved (duration 4 m)",
      latency: "144 ms · recovery sent",
      countdown: "RESOLVED",
    };
  }

  function syncStepUI(snap) {
    if (statusEl && statusEl.textContent !== snap.status) {
      statusEl.textContent = snap.status;
    }
    if (latencyEl && latencyEl.textContent !== snap.latency) {
      latencyEl.textContent = snap.latency;
      latencyEl.style.color = snap.hex;
    }
    if (state.activeStep !== snap.step) {
      state.activeStep = snap.step;
      stepCards.forEach(function (card) {
        var stepNum = parseInt(card.getAttribute("data-telemetry-step"), 10);
        if (stepNum === snap.step) {
          card.classList.add("sk-step-active");
          card.setAttribute("aria-pressed", "true");
        } else {
          card.classList.remove("sk-step-active");
          card.setAttribute("aria-pressed", "false");
        }
      });
    }
  }

  function drawFallbackField(ctx, w, h, snap, time) {
    // Graceful high-DPI 2D field if WebGL context is unavailable
    ctx.fillStyle = "#fcfcfb";
    ctx.fillRect(0, 0, w, h);

    ctx.strokeStyle = "rgba(214, 211, 209, 0.36)";
    ctx.lineWidth = 1;
    for (var x = 28; x < w; x += 28) {
      ctx.beginPath();
      ctx.moveTo(x + 0.5, 0);
      ctx.lineTo(x + 0.5, h);
      ctx.stroke();
    }
    for (var y = 28; y < h; y += 28) {
      ctx.beginPath();
      ctx.moveTo(0, y + 0.5);
      ctx.lineTo(w, y + 0.5);
      ctx.stroke();
    }

    // Perspective grid lines in lower band
    var horizon = h * 0.52;
    ctx.strokeStyle = snap.hex;
    ctx.globalAlpha = 0.08;
    for (var i = -6; i <= 6; i++) {
      ctx.beginPath();
      ctx.moveTo(w * 0.5 + i * 36, horizon);
      ctx.lineTo(w * 0.5 + i * 160, h);
      ctx.stroke();
    }
    for (var row = 0; row < 5; row++) {
      var p = ((row / 5 + (time * 0.14) % 0.2) % 1);
      var ry = horizon + p * p * (h - horizon);
      ctx.beginPath();
      ctx.moveTo(0, ry);
      ctx.lineTo(w, ry);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }

  function drawRoundedRect(ctx, x, y, w, h, r) {
    ctx.beginPath();
    ctx.moveTo(x + r, y);
    ctx.lineTo(x + w - r, y);
    ctx.quadraticCurveTo(x + w, y, x + w, y + r);
    ctx.lineTo(x + w, y + h - r);
    ctx.quadraticCurveTo(x + w, y + h, x + w - r, y + h);
    ctx.lineTo(x + r, y + h);
    ctx.quadraticCurveTo(x, y + h, x, y + h - r);
    ctx.lineTo(x, y + r);
    ctx.quadraticCurveTo(x, y, x + r, y);
    ctx.closePath();
  }

  function drawHud(snap, t) {
    var ctx = hudCtx;
    var w = state.width;
    var h = state.height;
    var dpr = state.dpr;

    ctx.save();
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, w, h);

    if (!hasWebGL) {
      drawFallbackField(ctx, w, h, snap, t);
    }

    var compact = w < 640;
    var padX = compact ? 18 : 42;
    var busY = compact ? 74 : 84;

    var nodes = [
      { id: 0, tag: "00", label: compact ? "SCHEDULER" : "SCHEDULER · SKIP LOCKED", x: padX + (w - padX * 2) * 0.08 },
      { id: 1, tag: "01", label: compact ? "PROBE #1" : "1ST FAILURE · RE-CHECK", x: padX + (w - padX * 2) * 0.36 },
      { id: 2, tag: "02", label: compact ? "CONFIRM +20s" : "2ND CHECK · CONFIRM", x: padX + (w - padX * 2) * 0.64 },
      { id: 3, tag: "03", label: compact ? "ALERT / OK" : "INCIDENT & RECOVERY", x: padX + (w - padX * 2) * 0.92 },
    ];

    // Signal bus rail connecting the 4 pipeline nodes
    ctx.strokeStyle = "#e7e5e4";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.moveTo(nodes[0].x, busY);
    ctx.lineTo(nodes[3].x, busY);
    ctx.stroke();

    // Active illuminated bus span
    var activeX = nodes[0].x + (nodes[3].x - nodes[0].x) * Math.min(1, Math.max(0, (snap.progress - 0.14) / 0.84));
    ctx.strokeStyle = snap.hex;
    ctx.lineWidth = 2.25;
    ctx.beginPath();
    ctx.moveTo(nodes[0].x, busY);
    ctx.lineTo(activeX, busY);
    ctx.stroke();

    // Traveling signal pulse packet on the active bus
    var packetX = nodes[0].x + ((t * 155) % Math.max(40, activeX - nodes[0].x + 1));
    ctx.fillStyle = snap.hex;
    ctx.beginPath();
    ctx.arc(packetX, busY, 3.5, 0, Math.PI * 2);
    ctx.fill();

    // Draw nodes
    nodes.forEach(function (node, idx) {
      var reached = activeX >= node.x - 4;
      var isCurrent =
        (snap.step === 0 && idx === 0) ||
        (snap.step === 1 && idx === 1) ||
        (snap.step === 2 && idx === 2) ||
        (snap.step === 3 && idx === 3);

      // Subtle concentric pulse ring around active node
      if (isCurrent) {
        var pulse = (t * 1.35) % 1;
        ctx.strokeStyle = snap.hex;
        ctx.globalAlpha = (1 - pulse) * 0.35;
        ctx.lineWidth = 1.5;
        ctx.beginPath();
        ctx.arc(node.x, busY, 12 + pulse * 18, 0, Math.PI * 2);
        ctx.stroke();
        ctx.globalAlpha = 1;
      }

      // Crisp light circular node bezel
      ctx.fillStyle = "#ffffff";
      ctx.strokeStyle = isCurrent ? snap.hex : reached ? "#a8a29e" : "#d6d3d1";
      ctx.lineWidth = isCurrent ? 2 : 1.25;
      ctx.beginPath();
      ctx.arc(node.x, busY, 13, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();

      // Inner dot / index
      ctx.fillStyle = isCurrent ? snap.hex : reached ? "#44403c" : "#a8a29e";
      ctx.font = '600 10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      ctx.fillText(node.tag, node.x, busY + 0.5);

      // Label above node
      ctx.fillStyle = isCurrent ? "#1c1917" : "#78716c";
      ctx.font = (isCurrent ? "600 " : "500 ") + (compact ? "10px" : "11px") + ' Inter, ui-sans-serif, system-ui, sans-serif';
      ctx.textAlign = "center";
      ctx.fillText(node.label, node.x, busY - 26);

      // Micro status pill beneath active node
      if (isCurrent && snap.countdown) {
        var tw = ctx.measureText(snap.countdown).width + 16;
        drawRoundedRect(ctx, node.x - tw / 2, busY + 20, tw, 20, 10);
        ctx.fillStyle = "#ffffff";
        ctx.fill();
        ctx.strokeStyle = snap.hex;
        ctx.lineWidth = 1;
        ctx.stroke();
        ctx.fillStyle = snap.hex;
        ctx.font = '600 10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
        ctx.fillText(snap.countdown, node.x, busY + 30.5);
      }
    });

    // --- Oscilloscope Live Telemetry Waveform Band ---
    var waveTop = compact ? 148 : 154;
    var waveBottom = h - 30;
    var waveHeight = Math.max(54, waveBottom - waveTop);
    var waveLeft = padX;
    var waveRight = w - padX;
    var waveW = waveRight - waveLeft;

    // Horizontal calibrated guide rails
    ctx.strokeStyle = "rgba(214, 211, 209, 0.7)";
    ctx.lineWidth = 1;
    ctx.setLineDash([3, 4]);
    [0.0, 0.5, 1.0].forEach(function (ratio) {
      var gy = Math.round(waveTop + ratio * waveHeight) + 0.5;
      ctx.beginPath();
      ctx.moveTo(waveLeft, gy);
      ctx.lineTo(waveRight, gy);
      ctx.stroke();
    });
    ctx.setLineDash([]);

    // Axis ticks
    ctx.fillStyle = "#78716c";
    ctx.font = '500 10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
    ctx.textAlign = "left";
    ctx.fillText("TIMEOUT", waveLeft, waveTop - 7);
    ctx.textAlign = "right";
    ctx.fillText("LATENCY TELEMETRY · 60S CADENCE", waveRight, waveTop - 7);

    // Draw real-time scrolling probe waveform with deterministic anomaly events
    var samples = compact ? 52 : 96;
    var baselineY = waveTop + waveHeight * 0.72;
    var scrollOffset = t * 1.45;

    ctx.lineWidth = 2;
    ctx.lineJoin = "round";
    ctx.lineCap = "round";

    for (var s = 0; s < samples; s++) {
      var u0 = s / samples;
      var u1 = (s + 1) / samples;
      var x0 = waveLeft + u0 * waveW;
      var x1 = waveLeft + u1 * waveW;

      function samplePoint(u) {
        var jitter =
          Math.sin(u * 26 - scrollOffset * 2.2) * 5.5 +
          Math.cos(u * 53 + scrollOffset * 1.1) * 2.8;
        var y = baselineY + jitter;
        var segColor = "#6d28d9";

        // Failure #1 amber spike window
        if (u > 0.34 && u < 0.42 && snap.step >= 1) {
          var spike1 = Math.sin(((u - 0.34) / 0.08) * Math.PI);
          y = baselineY - spike1 * (waveHeight * 0.64);
          segColor = "#ca8a04";
        }
        // Confirmation 20s hold plateau
        if (u >= 0.42 && u < 0.60 && snap.step >= 1) {
          y = baselineY - waveHeight * 0.16 + Math.sin(u * 40 - scrollOffset) * 2.2;
          segColor = state.mode === "glitch" && snap.step === 3 ? "#16a34a" : "#ca8a04";
        }
        // Failure #2 confirmed red spike (only in real outage mode)
        if (state.mode === "outage" && u >= 0.60 && u < 0.74 && snap.step >= 2) {
          var spike2 = Math.sin(((u - 0.60) / 0.14) * Math.PI);
          y = baselineY - (0.38 + spike2 * 0.32) * waveHeight;
          segColor = "#dc2626";
        }
        // Recovery green stabilization
        if (u >= 0.74 && snap.step === 3) {
          y = baselineY + Math.sin(u * 22 - scrollOffset * 2.0) * 3.5;
          segColor = "#16a34a";
        }

        return { y: Math.max(waveTop + 4, Math.min(waveBottom - 4, y)), color: segColor };
      }

      var p0 = samplePoint(u0);
      var p1 = samplePoint(u1);
      ctx.strokeStyle = p1.color;
      ctx.beginPath();
      ctx.moveTo(x0, p0.y);
      ctx.lineTo(x1, p1.y);
      ctx.stroke();
    }

    // Event callout markers along waveform
    function drawMarker(u, text, color) {
      var mx = waveLeft + u * waveW;
      ctx.strokeStyle = color;
      ctx.globalAlpha = 0.35;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(mx, waveTop + 2);
      ctx.lineTo(mx, waveBottom);
      ctx.stroke();
      ctx.globalAlpha = 1;

      ctx.fillStyle = color;
      ctx.font = '600 10px ui-monospace, SFMono-Regular, Menlo, Consolas, monospace';
      ctx.textAlign = "center";
      ctx.fillText(text, mx, waveBottom + 14);
    }

    if (snap.step >= 1) {
      drawMarker(0.38, "F1 · RE-CHECK", "#ca8a04");
    }
    if (state.mode === "outage" && snap.step >= 2) {
      drawMarker(0.67, "F2 · 1 ALERT", "#dc2626");
    }
    if (snap.step === 3) {
      drawMarker(0.84, state.mode === "glitch" ? "PASSED · 0 ALERTS" : "RECOVERED", "#16a34a");
    }

    ctx.restore();
  }

  function drawCurrent(ts) {
    var snap = getPhaseSnapshot(state.cycleTime);
    syncStepUI(snap);

    if (gl && glProgram) {
      gl.uniform2f(glUniforms.res, glCanvas.width, glCanvas.height);
      gl.uniform1f(glUniforms.time, ts * 0.001);
      gl.uniform1f(glUniforms.progress, snap.progress);
      gl.uniform3f(
        glUniforms.accent,
        snap.color[0],
        snap.color[1],
        snap.color[2]
      );
      gl.uniform1f(glUniforms.alert, snap.alert);
      gl.drawArrays(gl.TRIANGLES, 0, 6);
    }

    drawHud(snap, reducedMotion ? 2.4 : ts * 0.001);
  }

  function renderFrame(ts) {
    if (!state.lastTs) state.lastTs = ts;
    var dt = Math.min(0.05, Math.max(0, (ts - state.lastTs) / 1000));
    state.lastTs = ts;

    if (!reducedMotion && ts > state.manualHoldUntil) {
      state.cycleTime = (state.cycleTime + dt) % CYCLE_DURATION;
    }

    drawCurrent(ts);

    if (!reducedMotion && state.visible) {
      window.requestAnimationFrame(renderFrame);
    }
  }

  // Interactive scenario toggles ("Real outage" vs "Transient drop")
  modeButtons.forEach(function (btn) {
    btn.addEventListener("click", function () {
      var mode = btn.getAttribute("data-telemetry-mode");
      state.mode = mode === "glitch" ? "glitch" : "outage";
      state.cycleTime = state.mode === "glitch" ? 3.4 : 2.8;
      state.manualHoldUntil = 0;

      modeButtons.forEach(function (other) {
        var active = other === btn;
        other.setAttribute("aria-pressed", active ? "true" : "false");
        if (active) {
          other.classList.add("bg-stone-900", "text-white", "border-stone-900");
          other.classList.remove("bg-white", "text-stone-700", "border-stone-200");
        } else {
          other.classList.remove("bg-stone-900", "text-white", "border-stone-900");
          other.classList.add("bg-white", "text-stone-700", "border-stone-200");
        }
      });

      drawCurrent(performance.now());
    });
  });

  // Clicking a Step card focuses the live WebGL simulation on that phase
  stepCards.forEach(function (card) {
    card.addEventListener("click", function () {
      var stepNum = parseInt(card.getAttribute("data-telemetry-step"), 10);
      state.mode = "outage";
      modeButtons.forEach(function (btn) {
        var isOutage = btn.getAttribute("data-telemetry-mode") === "outage";
        btn.setAttribute("aria-pressed", isOutage ? "true" : "false");
        if (isOutage) {
          btn.classList.add("bg-stone-900", "text-white", "border-stone-900");
          btn.classList.remove("bg-white", "text-stone-700", "border-stone-200");
        } else {
          btn.classList.remove("bg-stone-900", "text-white", "border-stone-900");
          btn.classList.add("bg-white", "text-stone-700", "border-stone-200");
        }
      });
      if (stepNum === 1) state.cycleTime = 3.8;
      if (stepNum === 2) state.cycleTime = 7.4;
      if (stepNum === 3) state.cycleTime = 11.2;
      state.manualHoldUntil = performance.now() + 4500;
      drawCurrent(performance.now());
    });
  });

  resize();
  window.addEventListener("resize", function () {
    resize();
    drawCurrent(performance.now());
  });

  if ("IntersectionObserver" in window && !reducedMotion) {
    var visObserver = new IntersectionObserver(
      function (entries) {
        entries.forEach(function (entry) {
          var wasVisible = state.visible;
          state.visible = entry.isIntersecting;
          if (!wasVisible && state.visible) {
            state.lastTs = 0;
            window.requestAnimationFrame(renderFrame);
          }
        });
      },
      { threshold: 0.05 }
    );
    visObserver.observe(container);
  }

  renderFrame(performance.now());
})();
