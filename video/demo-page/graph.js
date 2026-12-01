// Agent graph: mirrors app/main.py — supervisor → (kb ∥ sentiment) → join_results
// → confidence_router (conditional edge, threshold 0.75) → generator | human.
// Plus the A2I feedback loop: A2I output → EventBridge → Lambda → KB write-back → re-index.
(function () {
  const NS = "http://www.w3.org/2000/svg";
  const C = {
    border: "#1F2937", surface: "#121826", text: "#E6EAF2", muted: "#8B95A7",
    cyan: "#22D3EE", green: "#22C55E", amber: "#F59E0B", red: "#EF4444", violet: "#A78BFA", aws: "#FF9900",
  };
  const W = 104, H = 46;

  const NODES = {
    supervisor: { x: 66, y: 150, title: "Supervisor", sub: "supervisor_router" },
    kb: { x: 196, y: 92, title: "KB Agent", sub: "Bedrock KB retrieve", aws: true },
    sentiment: { x: 196, y: 208, title: "Sentiment", sub: "Comprehend", aws: true },
    join: { x: 322, y: 150, title: "Join", sub: "join_results" },
    generator: { x: 530, y: 92, title: "Generator", sub: "Bedrock + Guardrail", aws: true },
    human: { x: 530, y: 208, title: "Human", sub: "SageMaker A2I", aws: true },
  };
  const ROUTER = { x: 418, y: 150, r: 19 };
  const LANE_Y = 306;
  const LANE = [
    { id: "a2i", x: 530, label: "A2I output" },
    { id: "eventbridge", x: 422, label: "EventBridge" },
    { id: "lambda", x: 314, label: "Lambda" },
    { id: "kbwrite", x: 206, label: "KB write-back" },
  ];

  function el(tag, attrs, parent) {
    const e = document.createElementNS(NS, tag);
    for (const k in attrs) e.setAttribute(k, attrs[k]);
    if (parent) parent.appendChild(e);
    return e;
  }
  const R = (n) => ({ l: n.x - W / 2, r: n.x + W / 2, t: n.y - H / 2, b: n.y + H / 2 });

  function curve(x1, y1, x2, y2) {
    const dx = (x2 - x1) * 0.5;
    return `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`;
  }

  const svg = document.getElementById("graph");
  const defs = el("defs", {}, svg);
  defs.innerHTML = `
    <filter id="glow" x="-50%" y="-50%" width="200%" height="200%">
      <feGaussianBlur stdDeviation="5" result="b"/>
      <feMerge><feMergeNode in="b"/><feMergeNode in="SourceGraphic"/></feMerge>
    </filter>
    <marker id="arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="6" markerHeight="6" orient="auto-start-reverse">
      <path d="M0,1 L9,5 L0,9 z" fill="#3B4558"/>
    </marker>`;

  // Frame label
  el("rect", { x: 4, y: 4, width: 602, height: 262, rx: 12, fill: "none", stroke: C.border, "stroke-dasharray": "3 4" }, svg);
  const lbl = el("text", { x: 16, y: 24, fill: C.muted, "font-size": 10.5, "font-family": "JetBrains Mono", "letter-spacing": ".02em" }, svg);
  lbl.textContent = "LangGraph StateGraph · 6 nodes";

  // Edges
  const edgeLayer = el("g", {}, svg);
  const EDGES = {};
  function addEdge(id, d, opts = {}) {
    const base = el("path", { d, fill: "none", stroke: opts.color || "#2A3446", "stroke-width": 1.6, "marker-end": opts.noArrow ? "" : "url(#arrow)", "stroke-dasharray": opts.dash || "" }, edgeLayer);
    const lit = el("path", { d, fill: "none", stroke: C.cyan, "stroke-width": 2, opacity: 0 }, edgeLayer);
    const dot = el("circle", { r: 4, fill: C.cyan, opacity: 0, filter: "url(#glow)" }, edgeLayer);
    EDGES[id] = { base, lit, dot, len: base.getTotalLength(), flowStart: -1, flowDur: 0, color: C.cyan, litAt: -1 };
  }
  const n = NODES;
  addEdge("sup-kb", curve(R(n.supervisor).r, n.supervisor.y - 8, R(n.kb).l, n.kb.y));
  addEdge("sup-sent", curve(R(n.supervisor).r, n.supervisor.y + 8, R(n.sentiment).l, n.sentiment.y));
  addEdge("kb-join", curve(R(n.kb).r, n.kb.y, R(n.join).l, n.join.y - 8));
  addEdge("sent-join", curve(R(n.sentiment).r, n.sentiment.y, R(n.join).l, n.join.y + 8));
  addEdge("join-router", `M${R(n.join).r},${n.join.y} L${ROUTER.x - ROUTER.r - 2},${ROUTER.y}`);
  addEdge("router-gen", curve(ROUTER.x, ROUTER.y - ROUTER.r, R(n.generator).l, n.generator.y));
  addEdge("router-human", curve(ROUTER.x, ROUTER.y + ROUTER.r, R(n.human).l, n.human.y));
  // Feedback loop edges (violet, dashed)
  const VIO = { color: "#3A3354", dash: "4 4" };
  addEdge("human-a2i", `M${n.human.x},${R(n.human).b} L${n.human.x},${LANE_Y - 14}`, VIO);
  addEdge("a2i-eb", `M${LANE[0].x - 46},${LANE_Y} L${LANE[1].x + 46},${LANE_Y}`, VIO);
  addEdge("eb-lambda", `M${LANE[1].x - 46},${LANE_Y} L${LANE[2].x + 46},${LANE_Y}`, VIO);
  addEdge("lambda-kbw", `M${LANE[2].x - 46},${LANE_Y} L${LANE[3].x + 46},${LANE_Y}`, VIO);
  addEdge("kbw-kb", `M${LANE[3].x - 46},${LANE_Y} L131,${LANE_Y} L131,${n.kb.y + 12} Q131,${n.kb.y} 143,${n.kb.y}`, VIO);

  // Edge labels on router branches
  function smallText(x, y, t, color, anchor = "middle") {
    const e = el("text", { x, y, fill: color, "font-size": 9.5, "font-family": "JetBrains Mono", "text-anchor": anchor }, svg);
    e.textContent = t; return e;
  }
  smallText(474, 76, "≥ 0.75", C.muted, "end");
  smallText(474, 236, "< 0.75", C.muted, "end");

  // Nodes
  const nodeLayer = el("g", {}, svg);
  const NODE_EL = {};
  for (const id in NODES) {
    const d = NODES[id];
    const g = el("g", {}, nodeLayer);
    const halo = el("rect", { x: d.x - W / 2 - 4, y: d.y - H / 2 - 4, width: W + 8, height: H + 8, rx: 13, fill: "none", stroke: C.cyan, "stroke-width": 2, opacity: 0, filter: "url(#glow)" }, g);
    const box = el("rect", { x: d.x - W / 2, y: d.y - H / 2, width: W, height: H, rx: 10, fill: C.surface, stroke: C.border, "stroke-width": 1.4 }, g);
    const t = el("text", { x: d.x, y: d.y - 3, fill: C.text, "font-size": 12.5, "font-weight": 600, "text-anchor": "middle", "font-family": "Inter" }, g);
    t.textContent = d.title;
    const s = el("text", { x: d.x, y: d.y + 12, fill: d.aws ? C.aws : C.muted, "font-size": 9, "text-anchor": "middle", "font-family": "JetBrains Mono", opacity: 0.9 }, g);
    s.textContent = d.sub;
    const check = el("text", { x: d.x + W / 2 - 9, y: d.y - H / 2 + 12, fill: C.green, "font-size": 10, "text-anchor": "middle", opacity: 0 }, g);
    check.textContent = "✓";
    const strike = el("line", { x1: d.x - W / 2 + 8, y1: d.y + H / 2 - 8, x2: d.x + W / 2 - 8, y2: d.y - H / 2 + 8, stroke: C.amber, "stroke-width": 1.6, opacity: 0 }, g);
    const tag = el("text", { x: d.x, y: d.y - H / 2 - 8, fill: C.amber, "font-size": 10, "font-weight": 600, "text-anchor": "middle", "font-family": "JetBrains Mono", opacity: 0 }, g);
    NODE_EL[id] = { g, halo, box, t, s, check, strike, tag, state: "idle", color: C.cyan, at: -1 };
  }

  // Router diamond
  const rg = el("g", {}, svg);
  const rHalo = el("path", { d: diamond(ROUTER.r + 4), fill: "none", stroke: C.cyan, "stroke-width": 2, opacity: 0, filter: "url(#glow)" }, rg);
  const rBox = el("path", { d: diamond(ROUTER.r), fill: C.surface, stroke: C.border, "stroke-width": 1.4 }, rg);
  const rIcon = el("text", { x: ROUTER.x, y: ROUTER.y + 4, fill: C.muted, "font-size": 11, "text-anchor": "middle", "font-family": "JetBrains Mono" }, rg);
  rIcon.textContent = "◆";
  const rLbl = smallText(ROUTER.x, ROUTER.y + 36, "confidence_router", C.muted);
  const rValG = el("g", { opacity: 0 }, rg);
  const rValBox = el("rect", { x: 405 - 40, y: 92, width: 80, height: 20, rx: 10, fill: "#0B0F17", stroke: C.border }, rValG);
  const rVal = el("text", { x: 405, y: 106, fill: C.text, "font-size": 11, "font-weight": 600, "text-anchor": "middle", "font-family": "JetBrains Mono" }, rValG);
  function diamond(r) { return `M${ROUTER.x},${ROUTER.y - r} L${ROUTER.x + r},${ROUTER.y} L${ROUTER.x},${ROUTER.y + r} L${ROUTER.x - r},${ROUTER.y} Z`; }
  const ROUTER_EL = { color: null, at: -1 };

  // Feedback lane
  const laneLbl = el("text", { x: 600, y: LANE_Y - 22, fill: "#5E5680", "font-size": 9.5, "text-anchor": "end", "font-family": "JetBrains Mono" }, svg);
  laneLbl.textContent = "self-improving loop";
  const LANE_EL = {};
  for (const c of LANE) {
    const g = el("g", { opacity: 0.45 }, svg);
    const box = el("rect", { x: c.x - 46, y: LANE_Y - 14, width: 92, height: 28, rx: 14, fill: "#141325", stroke: "#3A3354", "stroke-width": 1.2 }, g);
    const t = el("text", { x: c.x, y: LANE_Y + 4, fill: "#9C95BE", "font-size": 10.5, "text-anchor": "middle", "font-family": "Inter", "font-weight": 500 }, g);
    t.textContent = c.label;
    LANE_EL[c.id] = { g, box, t, at: -1 };
  }
  // Re-index badge on KB
  const reBadge = el("g", { opacity: 0 }, svg);
  el("rect", { x: n.kb.x - 44, y: n.kb.y - H / 2 - 22, width: 88, height: 17, rx: 8.5, fill: "rgba(167,139,250,.15)", stroke: C.violet, "stroke-width": 1 }, reBadge);
  const reT = el("text", { x: n.kb.x, y: n.kb.y - H / 2 - 10, fill: C.violet, "font-size": 9.5, "text-anchor": "middle", "font-family": "JetBrains Mono", "font-weight": 500 }, reBadge);
  reT.textContent = "re-indexed ✓";
  let reBadgeAt = -1;

  const ease = (p) => 1 - Math.pow(1 - Math.min(Math.max(p, 0), 1), 3);
  let dimAt = -1;

  window.Graph = {
    C,
    setNode(id, state, now, color) {
      const ne = NODE_EL[id]; ne.state = state; ne.at = now; if (color) ne.color = color;
    },
    flow(id, now, dur = 450, color = C.cyan) {
      const e = EDGES[id]; e.flowStart = now; e.flowDur = dur; e.color = color; e.litAt = now;
    },
    router(text, color, now) { ROUTER_EL.color = color; ROUTER_EL.at = now; rVal.textContent = text; },
    lane(id, now) { LANE_EL[id].at = now; },
    reindexed(now) { reBadgeAt = now; },
    dim(now) { dimAt = now; },
    resetRun(now) {
      for (const id in NODE_EL) { NODE_EL[id].state = "idle"; NODE_EL[id].at = now; NODE_EL[id].color = C.cyan; }
      for (const id in EDGES) { if (!id.includes("a2i") && !id.includes("eb") && !id.includes("lambda") && !id.includes("kbw")) { EDGES[id].litAt = -1; EDGES[id].flowStart = -1; } }
      ROUTER_EL.at = -1; rVal.textContent = "";
    },
    render(now) {
      const dimP = dimAt >= 0 ? ease((now - dimAt) / 400) : 0;
      nodeLayer.setAttribute("opacity", 1 - 0.7 * dimP);
      edgeLayer.setAttribute("opacity", 1 - 0.7 * dimP);
      rg.setAttribute("opacity", 1 - 0.7 * dimP);

      for (const id in NODE_EL) {
        const ne = NODE_EL[id];
        const p = ne.at >= 0 ? ease((now - ne.at) / 300) : 1;
        const pulse = 0.55 + 0.35 * Math.sin((now - ne.at) / 160);
        let stroke = C.border, halo = 0, sw = 1.4, gOp = 1, check = 0, strike = 0, tag = 0, fill = C.surface;
        if (ne.state === "active") { stroke = ne.color; halo = p * pulse; sw = 2; fill = mix(C.surface, ne.color, 0.08 * p); }
        if (ne.state === "done") { stroke = mix(C.border, ne.color, 0.6); check = p; }
        if (ne.state === "skipped") { gOp = 1 - 0.5 * p; strike = p; tag = p; stroke = C.border; }
        ne.box.setAttribute("stroke", stroke); ne.box.setAttribute("stroke-width", sw); ne.box.setAttribute("fill", fill);
        ne.halo.setAttribute("stroke", ne.color); ne.halo.setAttribute("opacity", halo);
        ne.g.setAttribute("opacity", gOp);
        ne.check.setAttribute("opacity", check);
        ne.check.setAttribute("fill", ne.color === C.violet ? C.violet : C.green);
        ne.strike.setAttribute("opacity", strike);
        ne.tag.setAttribute("opacity", tag);
        if (ne.state === "skipped") ne.tag.textContent = "LLM skipped";
      }
      // Router
      if (ROUTER_EL.at >= 0) {
        const p = ease((now - ROUTER_EL.at) / 300);
        rBox.setAttribute("stroke", ROUTER_EL.color); rBox.setAttribute("stroke-width", 2);
        rHalo.setAttribute("stroke", ROUTER_EL.color); rHalo.setAttribute("opacity", p * (0.5 + 0.3 * Math.sin((now - ROUTER_EL.at) / 160)));
        rIcon.setAttribute("fill", ROUTER_EL.color);
        rVal.setAttribute("fill", ROUTER_EL.color); rValBox.setAttribute("stroke", ROUTER_EL.color); rValG.setAttribute("opacity", p);
      } else {
        rBox.setAttribute("stroke", C.border); rBox.setAttribute("stroke-width", 1.4); rHalo.setAttribute("opacity", 0);
        rIcon.setAttribute("fill", C.muted); rValG.setAttribute("opacity", 0);
      }
      // Edges
      for (const id in EDGES) {
        const e = EDGES[id];
        if (e.litAt < 0) { e.lit.setAttribute("opacity", 0); e.dot.setAttribute("opacity", 0); continue; }
        const fp = (now - e.flowStart) / e.flowDur;
        const drawn = ease(fp);
        e.lit.setAttribute("stroke", e.color);
        e.lit.setAttribute("stroke-dasharray", `${e.len * drawn} ${e.len}`);
        e.lit.setAttribute("opacity", 0.85);
        if (fp >= 0 && fp <= 1) {
          const pt = e.base.getPointAtLength(e.len * drawn);
          e.dot.setAttribute("cx", pt.x); e.dot.setAttribute("cy", pt.y);
          e.dot.setAttribute("fill", e.color); e.dot.setAttribute("opacity", 1);
        } else e.dot.setAttribute("opacity", 0);
      }
      // Lane
      for (const id in LANE_EL) {
        const le = LANE_EL[id];
        if (le.at < 0) continue;
        const p = ease((now - le.at) / 350);
        le.g.setAttribute("opacity", 0.45 + 0.55 * p);
        le.box.setAttribute("stroke", mix("#3A3354", C.violet, p));
        le.box.setAttribute("fill", mix("#141325", "#221C3D", p));
        le.t.setAttribute("fill", mix("#9C95BE", "#EDE9FE", p));
      }
      if (reBadgeAt >= 0) reBadge.setAttribute("opacity", ease((now - reBadgeAt) / 350));
    },
  };

  function mix(a, b, t) {
    const pa = parseInt(a.slice(1), 16), pb = parseInt(b.slice(1), 16);
    const ch = (s) => [(s >> 16) & 255, (s >> 8) & 255, s & 255];
    const A = ch(pa), B = ch(pb);
    return "rgb(" + A.map((v, i) => Math.round(v + (B[i] - v) * t)).join(",") + ")";
  }
})();
