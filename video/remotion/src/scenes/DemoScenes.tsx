import React from "react";
import { AbsoluteFill, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { Backdrop, Captions, DemoWindow, fade } from "../components/common";
import { C, FONT, MONO } from "../theme";
import { CAPTIONS } from "../timings";

export const DemoScene: React.FC<{ shot: "grounded" | "out_of_domain" | "feedback"; cues: keyof typeof CAPTIONS; glow?: string; accent?: string }> = ({
  shot, cues, glow, accent,
}) => (
  <AbsoluteFill>
    <Backdrop glow={glow} />
    <DemoWindow shot={shot} />
    <Captions cues={CAPTIONS[cues]} accent={accent} />
  </AbsoluteFill>
);

// Scene 6: Grafana dashboard + CI quality gates.
export const ProofScene: React.FC = () => {
  const f = useCurrentFrame();
  const grafOut = 1 - fade(f, 132, 14);
  const ciIn = fade(f, 140, 14);
  const zoom = interpolate(f, [0, 150], [1, 1.06]);
  // Cropped screenshot (sidebar removed): panels as % of the cropped image.
  const panels = [
    { x: 1.4, y: 15.9, w: 46.2, h: 40.5, label: "http_requests_total", at: 30 },
    { x: 48.3, y: 15.9, w: 46.2, h: 40.5, label: "http_request_duration_seconds", at: 52 },
  ];
  const IMG_W = 1040, CROP_L = 0.186; // fraction of original width hidden on the left
  const fullW = IMG_W / (1 - CROP_L);
  const imgH = (fullW * 1632) / 3826;

  const gates = [
    { t: "Python smoke tests", s: "pytest · health + config" },
    { t: "Secret scan", s: "check_for_secrets.py" },
    { t: "Docker build", s: "docker build" },
    { t: "Terraform", s: "fmt · init · validate" },
    { t: "Helm lint", s: "helm lint (app chart)" },
  ];
  return (
    <AbsoluteFill>
      <Backdrop glow={C.green} />
      {/* Grafana */}
      <AbsoluteFill style={{ opacity: grafOut, alignItems: "center", paddingTop: 34 }}>
        <div style={{ fontFamily: MONO, fontSize: 13, letterSpacing: ".16em", color: C.cyan, marginBottom: 14 }}>OBSERVABILITY · VERIFIED LOCALLY</div>
        <div style={{ width: IMG_W, height: imgH, borderRadius: 12, overflow: "hidden", border: `1px solid ${C.border}`, boxShadow: "0 24px 60px rgba(0,0,0,.55)", position: "relative" }}>
          <div style={{ position: "absolute", inset: 0, transform: `scale(${zoom})`, transformOrigin: "30% 35%" }}>
            <Img src={staticFile("img/grafana-dashboard-overview.png")} style={{ position: "absolute", left: -fullW * CROP_L, top: 0, width: fullW, height: imgH }} />
            {panels.map((p, i) => {
              const o = fade(f, p.at, 12);
              return (
                <div key={i} style={{ position: "absolute", left: `${p.x}%`, top: `${p.y}%`, width: `${p.w}%`, height: `${p.h}%`, border: `2px solid ${C.cyan}`, borderRadius: 8, opacity: o, boxShadow: `0 0 22px ${C.cyan}55` }}>
                  <div style={{ position: "absolute", left: 10, bottom: 10, fontFamily: MONO, fontSize: 13, color: C.bg, background: C.cyan, padding: "3px 9px", borderRadius: 6 }}>{p.label}</div>
                </div>
              );
            })}
          </div>
        </div>
      </AbsoluteFill>

      {/* CI gates */}
      <AbsoluteFill style={{ opacity: ciIn, alignItems: "center", justifyContent: "center", flexDirection: "column", fontFamily: FONT, marginTop: -40 }}>
        <div style={{ fontFamily: MONO, fontSize: 13, letterSpacing: ".16em", color: C.cyan, marginBottom: 8 }}>GITHUB ACTIONS</div>
        <div style={{ fontFamily: MONO, fontSize: 15, color: C.muted, marginBottom: 26 }}>.github/workflows/ci.yml</div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 16, justifyContent: "center", width: 3 * 330 + 2 * 16 }}>
          {gates.map((g, i) => {
            const p = fade(f, 150 + i * 10, 12);
            return (
              <div key={i} style={{ width: 330, transform: `translateY(${(1 - p) * 10}px)`,
                opacity: p, display: "flex", gap: 14, alignItems: "center", padding: "16px 18px", borderRadius: 12, background: C.surface, border: `1px solid ${C.border}` }}>
                <div style={{ width: 32, height: 32, flex: "none", borderRadius: 9, display: "grid", placeItems: "center", color: C.green, background: `${C.green}18`, border: `1px solid ${C.green}66`, fontSize: 17, fontWeight: 700 }}>✓</div>
                <div>
                  <div style={{ fontSize: 17, fontWeight: 600, color: C.text }}>{g.t}</div>
                  <div style={{ fontFamily: MONO, fontSize: 11.5, color: C.muted, marginTop: 3 }}>{g.s}</div>
                </div>
              </div>
            );
          })}
        </div>
        <div style={{ marginTop: 28, opacity: fade(f, 206, 14), fontSize: 16, color: C.muted, display: "flex", gap: 10, alignItems: "center" }}>
          <span style={{ color: C.cyan, fontFamily: MONO }}>+ locally</span>
          Helm install on Kubernetes · server-side manifest validation · Prometheus + Grafana
        </div>
      </AbsoluteFill>
      <Captions cues={CAPTIONS.proof} accent={C.green} />
    </AbsoluteFill>
  );
};
