import React from "react";
import { AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { Backdrop, Captions, fade } from "../components/common";
import { C, FONT, MONO } from "../theme";
import { CAPTIONS } from "../timings";

// Animated runtime flow, matching app/api.py + app/main.py.
const NW = 116, NH = 54;
type N = { x: number; y: number; title: string; sub: string; at: number; color?: string; aws?: boolean };
const NODES: Record<string, N> = {
  client: { x: 92, y: 300, title: "Client", sub: "user question", at: 0 },
  api: { x: 236, y: 300, title: "FastAPI", sub: "POST /ask", at: 8 },
  gate: { x: 392, y: 300, title: "Domain gate", sub: "converse() YES/NO", at: 16, aws: true },
  sup: { x: 575, y: 300, title: "Supervisor", sub: "orchestrator", at: 34 },
  kb: { x: 715, y: 220, title: "KB Agent", sub: "Bedrock KB", at: 44, aws: true },
  sent: { x: 715, y: 380, title: "Sentiment", sub: "Comprehend", at: 44, aws: true },
  join: { x: 855, y: 300, title: "Join", sub: "join_results", at: 54 },
  gen: { x: 1112, y: 220, title: "Generator", sub: "Bedrock + Guardrail", at: 70, aws: true },
  human: { x: 1112, y: 380, title: "Human", sub: "SageMaker A2I", at: 70, aws: true, color: C.violet },
};
const RT = { x: 975, y: 300 };
const LANE_Y = 540;
const LANE = [
  { x: 1112, label: "A2I output", at: 95 },
  { x: 962, label: "EventBridge", at: 103 },
  { x: 812, label: "Lambda", at: 111 },
  { x: 662, label: "KB re-index", at: 119 },
];

const l = (n: N) => n.x - NW / 2, r = (n: N) => n.x + NW / 2;
const curve = (x1: number, y1: number, x2: number, y2: number) => {
  const dx = (x2 - x1) / 2;
  return `M${x1},${y1} C${x1 + dx},${y1} ${x2 - dx},${y2} ${x2},${y2}`;
};
const n = NODES;
const EDGES: { d: string; at: number; color?: string; dash?: boolean }[] = [
  { d: `M${r(n.client)},300 L${l(n.api)},300`, at: 6 },
  { d: `M${r(n.api)},300 L${l(n.gate)},300`, at: 14 },
  { d: `M${r(n.gate)},300 L${l(n.sup)},300`, at: 30, color: C.green },
  { d: curve(r(n.sup), 292, l(n.kb), 220), at: 40 },
  { d: curve(r(n.sup), 308, l(n.sent), 380), at: 40 },
  { d: curve(r(n.kb), 220, l(n.join), 292), at: 50 },
  { d: curve(r(n.sent), 380, l(n.join), 308), at: 50 },
  { d: `M${r(n.join)},300 L${RT.x - 22},300`, at: 58 },
  { d: curve(RT.x, 278, l(n.gen), 220), at: 66, color: C.green },
  { d: curve(RT.x, 322, l(n.human), 380), at: 66, color: C.amber },
  { d: `M${n.gate.x},${300 + NH / 2} L${n.gate.x},418`, at: 78, color: C.red },
  { d: `M${n.human.x},${380 + NH / 2} L${n.human.x},${LANE_Y - 15}`, at: 92, color: C.violet, dash: true },
  { d: `M${LANE[0].x - 56},${LANE_Y} L${LANE[1].x + 56},${LANE_Y}`, at: 100, color: C.violet, dash: true },
  { d: `M${LANE[1].x - 56},${LANE_Y} L${LANE[2].x + 56},${LANE_Y}`, at: 108, color: C.violet, dash: true },
  { d: `M${LANE[2].x - 56},${LANE_Y} L${LANE[3].x + 56},${LANE_Y}`, at: 116, color: C.violet, dash: true },
  { d: `M${LANE[3].x - 56},${LANE_Y} L645,${LANE_Y} L645,232 Q645,220 ${l(n.kb)},220`, at: 124, color: C.violet, dash: true },
];

// Path a "request" particle travels during the sweep.
const SWEEP: [number, number][] = [
  [n.client.x, 300], [n.api.x, 300], [n.gate.x, 300], [n.sup.x, 300], [n.kb.x, 220], [n.join.x, 300], [RT.x, 300], [n.gen.x, 220],
];

export const ArchitectureScene: React.FC = () => {
  const f = useCurrentFrame();
  const boxP = fade(f, 24, 14);
  // Particle sweep 132 → 188
  const sp = interpolate(f, [132, 188], [0, SWEEP.length - 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });
  const si = Math.min(SWEEP.length - 2, Math.floor(sp)), st = sp - si;
  const px = SWEEP[si][0] + (SWEEP[si + 1][0] - SWEEP[si][0]) * st;
  const py = SWEEP[si][1] + (SWEEP[si + 1][1] - SWEEP[si][1]) * st;
  const sweepOn = f >= 132 && f <= 192;
  const lit = (x: number) => sweepOn && Math.abs(px - x) < 40;

  // Real diagram reveal at the end
  const imgP = fade(f, 196, 14);

  return (
    <AbsoluteFill>
      <Backdrop />
      <div style={{ position: "absolute", top: 40, left: 0, right: 0, textAlign: "center", fontFamily: MONO, fontSize: 14, letterSpacing: ".16em", color: C.cyan, opacity: fade(f, 0, 12) }}>
        RUNTIME FLOW
      </div>
      <svg width={1280} height={720} style={{ position: "absolute", fontFamily: FONT }}>
        <defs>
          <filter id="g" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation="6" result="b" />
            <feMerge><feMergeNode in="b" /><feMergeNode in="SourceGraphic" /></feMerge>
          </filter>
        </defs>
        {/* LangGraph container */}
        <g opacity={boxP}>
          <rect x={500} y={130} width={730} height={340} rx={16} fill={`${C.surface}88`} stroke={C.border} strokeDasharray="4 5" />
          <text x={518} y={156} fill={C.muted} fontFamily={MONO} fontSize={13}>LangGraph StateGraph · 6 nodes</text>
        </g>
        {/* Edges */}
        {EDGES.map((e, i) => {
          const p = fade(f, e.at, 14);
          return (
            e.dash ? (
              <path key={i} d={e.d} fill="none" stroke={e.color} strokeWidth={1.6} strokeDasharray="5 5" opacity={p * 0.85} />
            ) : (
              <path key={i} d={e.d} fill="none" stroke={e.color ?? "#3B4558"} strokeWidth={2} pathLength={1} strokeDasharray={`${p} 1`} />
            )
          );
        })}
        {/* Router diamond */}
        <g opacity={fade(f, 60, 12)}>
          <path d={`M${RT.x},${RT.y - 22} L${RT.x + 22},${RT.y} L${RT.x},${RT.y + 22} L${RT.x - 22},${RT.y} Z`} fill={C.surface} stroke={lit(RT.x) ? C.cyan : C.amber} strokeWidth={2} />
          <text x={RT.x} y={RT.y + 44} textAnchor="middle" fill={C.muted} fontFamily={MONO} fontSize={11}>confidence ≥ 0.75?</text>
          <text x={1000} y={236} textAnchor="end" fill={C.green} fontFamily={MONO} fontSize={11} opacity={fade(f, 72, 10)}>yes</text>
          <text x={1000} y={374} textAnchor="end" fill={C.amber} fontFamily={MONO} fontSize={11} opacity={fade(f, 72, 10)}>no</text>
        </g>
        {/* Rejected branch */}
        <g opacity={fade(f, 84, 12)}>
          <rect x={n.gate.x - 62} y={418} width={124} height={30} rx={15} fill={`${C.red}14`} stroke={`${C.red}88`} />
          <text x={n.gate.x} y={438} textAnchor="middle" fill={C.red} fontSize={12} fontWeight={600}>NO → rejected</text>
        </g>
        {/* Nodes */}
        {Object.entries(NODES).map(([id, d]) => {
          const p = fade(f, d.at, 12);
          const on = lit(d.x) && Math.abs(py - d.y) < 30;
          const stroke = on ? C.cyan : d.color ?? (id === "gate" ? C.cyan : "#2A3446");
          return (
            <g key={id} opacity={p} transform={`translate(0 ${(1 - p) * 8})`}>
              {on && <rect x={l(d) - 4} y={d.y - NH / 2 - 4} width={NW + 8} height={NH + 8} rx={14} fill="none" stroke={C.cyan} strokeWidth={2} filter="url(#g)" opacity={0.8} />}
              <rect x={l(d)} y={d.y - NH / 2} width={NW} height={NH} rx={11} fill={C.surface} stroke={stroke} strokeWidth={on ? 2 : 1.5}
                strokeDasharray={id === "gate" ? "5 3" : undefined} />
              <text x={d.x} y={d.y - 3} textAnchor="middle" fill={C.text} fontSize={14} fontWeight={600}>{d.title}</text>
              <text x={d.x} y={d.y + 15} textAnchor="middle" fill={d.aws ? C.aws : C.muted} fontFamily={MONO} fontSize={9.5}>{d.sub}</text>
            </g>
          );
        })}
        {/* Feedback lane */}
        <text x={1168} y={LANE_Y - 26} textAnchor="end" fill={C.violet} fontFamily={MONO} fontSize={11} opacity={fade(f, 95, 12)}>self-improving loop</text>
        {LANE.map((c, i) => {
          const p = fade(f, c.at, 12);
          return (
            <g key={i} opacity={p}>
              <rect x={c.x - 56} y={LANE_Y - 15} width={112} height={30} rx={15} fill="#1A1630" stroke={C.violet} strokeWidth={1.3} />
              <text x={c.x} y={LANE_Y + 5} textAnchor="middle" fill="#EDE9FE" fontSize={12} fontWeight={500}>{c.label}</text>
            </g>
          );
        })}
        {/* Sweep particle */}
        {sweepOn && <circle cx={px} cy={py} r={6} fill={C.cyan} filter="url(#g)" />}
      </svg>

      {/* Real diagram from the repo, shown briefly as proof */}
      {imgP > 0 && (
        <AbsoluteFill style={{ background: `rgba(11,15,23,${0.75 * imgP})`, alignItems: "center", justifyContent: "center" }}>
          <div style={{ opacity: imgP, transform: `scale(${0.94 + 0.06 * imgP})`, display: "flex", flexDirection: "column", alignItems: "center", gap: 10, marginTop: -40 }}>
            <div style={{ borderRadius: 12, overflow: "hidden", border: `1px solid ${C.border}`, boxShadow: "0 24px 60px rgba(0,0,0,.6)", background: "#fff" }}>
              <Img src={staticFile("img/architecture.png")} style={{ width: 1000, display: "block" }} />
            </div>
            <div style={{ fontFamily: MONO, fontSize: 13, color: C.muted }}>docs/architecture.png</div>
          </div>
        </AbsoluteFill>
      )}
      <Captions cues={CAPTIONS.architecture} />
    </AbsoluteFill>
  );
};
