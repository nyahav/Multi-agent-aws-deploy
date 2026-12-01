import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { Backdrop, Rich, fade } from "../components/common";
import { C, FONT, MONO } from "../theme";

// Faint six-node graph that assembles behind the title.
const GraphMotif: React.FC<{ opacity: number }> = ({ opacity }) => {
  const f = useCurrentFrame();
  const nodes = [
    [430, 300], [560, 230], [560, 370], [690, 300], [820, 230], [820, 370],
  ];
  const edges = [[0, 1], [0, 2], [1, 3], [2, 3], [3, 4], [3, 5]];
  return (
    <svg width={1280} height={720} style={{ position: "absolute", opacity }}>
      {edges.map(([a, b], i) => {
        const p = fade(f, 4 + i * 4, 16);
        const [x1, y1] = nodes[a], [x2, y2] = nodes[b];
        return <line key={i} x1={x1} y1={y1} x2={x1 + (x2 - x1) * p} y2={y1 + (y2 - y1) * p} stroke={C.cyan} strokeWidth={1.5} opacity={0.5} />;
      })}
      {nodes.map(([x, y], i) => (
        <circle key={i} cx={x} cy={y} r={7 * fade(f, i * 4, 12)} fill={C.bg} stroke={C.cyan} strokeWidth={2} />
      ))}
    </svg>
  );
};

export const TitleScene: React.FC = () => {
  const f = useCurrentFrame();
  const title = "Multi-Agent Customer Support";
  const shown = Math.round(interpolate(f, [6, 34], [0, title.length], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }));
  const caretOn = f < 44 && Math.floor(f / 8) % 2 === 0;
  return (
    <AbsoluteFill>
      <Backdrop />
      <GraphMotif opacity={0.22} />
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", flexDirection: "column", fontFamily: FONT }}>
        <div style={{ fontFamily: MONO, fontSize: 14, color: C.cyan, letterSpacing: ".18em", opacity: fade(f, 0, 14), marginBottom: 18 }}>
          LANGGRAPH · AWS · KUBERNETES
        </div>
        <div style={{ fontSize: 58, fontWeight: 700, color: C.text, letterSpacing: "-0.025em", height: 70 }}>
          {title.slice(0, shown)}
          <span style={{ display: "inline-block", width: 4, height: 52, marginLeft: 4, background: C.cyan, opacity: caretOn ? 1 : 0, verticalAlign: -6 }} />
        </div>
        <div style={{ fontSize: 20, color: C.muted, marginTop: 14, opacity: fade(f, 34, 16), transform: `translateY(${(1 - fade(f, 34, 16)) * 10}px)` }}>
          LangGraph · Amazon Bedrock · Comprehend · SageMaker A2I
        </div>
        <div
          style={{
            marginTop: 44, fontSize: 26, fontWeight: 500, color: C.text, opacity: fade(f, 58, 16),
            transform: `translateY(${(1 - fade(f, 58, 16)) * 12}px)`, padding: "12px 26px", borderRadius: 999,
            border: `1px solid ${C.border}`, background: "rgba(18,24,38,.7)",
          }}
        >
          <Rich text="Support bots guess. **This one knows when to stop.**" />
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

export const ClosingScene: React.FC = () => {
  const f = useCurrentFrame();
  const lines: { icon: string; color: string; text: string }[] = [
    { icon: "✓", color: C.green, text: "**Verified locally**: Kubernetes, Helm, Prometheus + Grafana" },
    { icon: "✓", color: C.green, text: "**Tested against live AWS services**: Bedrock, Comprehend, A2I" },
    { icon: "◻", color: C.amber, text: "**EKS (Terraform)**: designed and validated in CI, not yet deployed" },
  ];
  return (
    <AbsoluteFill>
      <Backdrop />
      <AbsoluteFill style={{ alignItems: "center", justifyContent: "center", flexDirection: "column", fontFamily: FONT }}>
        <div style={{ fontSize: 42, fontWeight: 700, color: C.text, letterSpacing: "-0.02em", opacity: fade(f, 0, 14) }}>
          Multi-Agent Customer Support
        </div>
        <div style={{ marginTop: 34, display: "flex", flexDirection: "column", gap: 14 }}>
          {lines.map((l, i) => {
            const p = fade(f, 14 + i * 12, 14);
            return (
              <div key={i} style={{ display: "flex", alignItems: "center", gap: 14, fontSize: 21, color: C.muted, opacity: p, transform: `translateX(${(1 - p) * -16}px)` }}>
                <span style={{ width: 28, height: 28, borderRadius: 8, display: "grid", placeItems: "center", color: l.color, border: `1px solid ${l.color}66`, background: `${l.color}14`, fontSize: 15 }}>
                  {l.icon}
                </span>
                <span><Rich text={l.text} accent={C.text} /></span>
              </div>
            );
          })}
        </div>
        <div
          style={{
            marginTop: 44, fontFamily: MONO, fontSize: 22, color: C.cyan, padding: "10px 22px", borderRadius: 10,
            border: `1px solid ${C.cyan}55`, background: `${C.cyan}10`, opacity: fade(f, 58, 16),
          }}
        >
          multi-agent-langgraph-aws
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
