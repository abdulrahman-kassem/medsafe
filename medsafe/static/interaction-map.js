/* Interaction map: active medications as nodes, interaction findings as edges.
   Plain SVG + a small deterministic force layout, no external libraries. */
(function () {
  var dataEl = document.getElementById("ixmap-data");
  var svg = document.getElementById("ixmap");
  if (!dataEl || !svg) return;

  var data;
  try { data = JSON.parse(dataEl.textContent); } catch (e) { return; }
  var nodes = (data.nodes || []).slice();
  var edges = (data.edges || []).slice();
  var W = 1160;
  var H = nodes.length <= 6 ? 300 : 420;
  svg.setAttribute("viewBox", "0 0 " + W + " " + H);
  var R = 30;

  var COLORS = {
    contraindicated: "#b91c1c",
    major: "#e0726e",
    moderate: "#e0a44a",
    minor: "#94a3b8",
    none: "#e2e8f0"
  };
  var TEXT = { contraindicated: "#fff", major: "#3f0d0c", moderate: "#3d2404", minor: "#1f2937", none: "#334155" };
  var RANK = { contraindicated: 4, major: 3, moderate: 2, minor: 1, none: 0 };

  function el(name, attrs) {
    var n = document.createElementNS("http://www.w3.org/2000/svg", name);
    for (var k in attrs) { if (attrs.hasOwnProperty(k)) n.setAttribute(k, attrs[k]); }
    return n;
  }

  // deterministic pseudo-random so the layout is stable between reloads
  var seed = 20260101;
  function rnd() { seed = (seed * 1103515245 + 12345) % 2147483648; return seed / 2147483648; }

  var index = {};
  nodes.forEach(function (n, i) {
    index[n.id] = n;
    var angle = (2 * Math.PI * i) / Math.max(nodes.length, 1) - Math.PI / 2;
    var rad = Math.min(W, H) * 0.34 + (rnd() - 0.5) * 30;
    n.x = W / 2 + Math.cos(angle) * rad * 1.5;
    n.y = H / 2 + Math.sin(angle) * rad;
    n.vx = 0; n.vy = 0;
  });

  edges = edges.filter(function (e) { return index[e.a] && index[e.b]; });

  // force layout: repulsion between nodes, springs along edges, pull to centre
  var ITER = 360, LINK = 168;
  for (var step = 0; step < ITER; step++) {
    var i, j, a, b, dx, dy, d2, d, force;
    for (i = 0; i < nodes.length; i++) {
      a = nodes[i];
      for (j = i + 1; j < nodes.length; j++) {
        b = nodes[j];
        dx = a.x - b.x; dy = a.y - b.y;
        d2 = dx * dx + dy * dy || 0.01;
        d = Math.sqrt(d2);
        force = 24000 / d2;
        a.vx += (dx / d) * force; a.vy += (dy / d) * force;
        b.vx -= (dx / d) * force; b.vy -= (dy / d) * force;
      }
    }
    edges.forEach(function (e) {
      var p = index[e.a], q = index[e.b];
      dx = q.x - p.x; dy = q.y - p.y;
      d = Math.sqrt(dx * dx + dy * dy) || 0.01;
      force = (d - LINK) * 0.045;
      p.vx += (dx / d) * force; p.vy += (dy / d) * force;
      q.vx -= (dx / d) * force; q.vy -= (dy / d) * force;
    });
    nodes.forEach(function (n) {
      n.vx += (W / 2 - n.x) * 0.0025;
      n.vy += (H / 2 - n.y) * 0.004;
      n.vx *= 0.82; n.vy *= 0.82;
      n.x = Math.max(R + 8, Math.min(W - R - 8, n.x + n.vx));
      n.y = Math.max(R + 8, Math.min(H - R - 8, n.y + n.vy));
    });
  }

  var gEdges = el("g", {});
  var gNodes = el("g", {});
  svg.appendChild(gEdges);
  svg.appendChild(gNodes);

  var tip = document.getElementById("ixmap-tip");
  var wrap = document.getElementById("ixmap-wrap");

  function showTip(html, evt) {
    if (!tip || !wrap) return;
    tip.innerHTML = html;
    tip.hidden = false;
    var box = wrap.getBoundingClientRect();
    tip.style.left = Math.min(evt.clientX - box.left + 14, box.width - 260) + "px";
    tip.style.top = Math.max(evt.clientY - box.top - 10, 0) + "px";
  }
  function hideTip() { if (tip) tip.hidden = true; }

  var edgeEls = [];
  edges.forEach(function (e) {
    var p = index[e.a], q = index[e.b];
    var line = el("line", {
      x1: p.x, y1: p.y, x2: q.x, y2: q.y,
      stroke: COLORS[e.sev] || COLORS.minor,
      "stroke-width": RANK[e.sev] >= 3 ? 3.2 : 2.2,
      "stroke-linecap": "round",
      opacity: 0.85
    });
    line.setAttribute("data-a", e.a);
    line.setAttribute("data-b", e.b);
    line.style.cursor = "pointer";
    line.addEventListener("mouseenter", function (evt) {
      showTip("<strong>" + e.title + "</strong><br><span class='small'>" + e.sev +
              " · " + e.rule + "<br>click to read the finding</span>", evt);
    });
    line.addEventListener("mousemove", function (evt) { showTip(tip.innerHTML, evt); });
    line.addEventListener("mouseleave", hideTip);
    line.addEventListener("click", function () {
      var target = document.getElementById(e.anchor);
      if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
    });
    gEdges.appendChild(line);
    edgeEls.push(line);
  });

  var nodeEls = [];
  nodes.forEach(function (n) {
    var g = el("g", {});
    g.style.cursor = "pointer";
    var fill = COLORS[n.worst || "none"];
    var circle = el("circle", { cx: n.x, cy: n.y, r: R, fill: fill, stroke: "#ffffff", "stroke-width": 3 });
    if (n.worst === "contraindicated") circle.setAttribute("stroke", "#7f1d1d");
    var label = el("text", {
      x: n.x, y: n.y + 6, "text-anchor": "middle",
      "font-size": 17, "font-weight": 700, fill: TEXT[n.worst || "none"],
      "font-family": "-apple-system, Segoe UI, Noto Sans Arabic, sans-serif"
    });
    label.textContent = n.label;
    g.appendChild(circle); g.appendChild(label);

    g.addEventListener("mouseenter", function (evt) {
      showTip("<strong>" + n.brand + " " + n.dose + "</strong><br><span class='small'>" +
              n.name + (n.findings ? " · " + n.findings + " finding(s)" : " · no findings") + "</span>", evt);
      edgeEls.forEach(function (line) {
        var on = line.getAttribute("data-a") === n.id || line.getAttribute("data-b") === n.id;
        line.setAttribute("opacity", on ? 1 : 0.12);
      });
    });
    g.addEventListener("mouseleave", function () {
      hideTip();
      edgeEls.forEach(function (line) { line.setAttribute("opacity", 0.85); });
    });
    g.addEventListener("click", function () {
      if (!n.findings) return;
      var first = edges.filter(function (e) { return e.a === n.id || e.b === n.id; })[0];
      if (first) {
        var target = document.getElementById(first.anchor);
        if (target) target.scrollIntoView({ behavior: "smooth", block: "center" });
      }
    });
    gNodes.appendChild(g);
    nodeEls.push(g);
  });

  var note = document.getElementById("ixmap-note");
  if (note) {
    var meds = data.med_count || nodes.length;
    var head = nodes.length + " substances across " + meds + " active medication" + (meds === 1 ? "" : "s");
    note.textContent = (edges.length
      ? edges.length + " interaction edge(s) between them. "
      : "No interactions between them. ") +
      "Circle colour is the worst finding for that drug across every check; lines are interactions only. " +
      "Hover a drug to isolate its edges, click to jump to the finding.";
  }
})();
