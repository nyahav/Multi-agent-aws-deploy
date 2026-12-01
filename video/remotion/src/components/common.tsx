import React from "react";
import { AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame } from "remotion";
import { C, FONT, MONO } from "../theme";
import type { CaptionCue } from "../timings";
import manifest from "../manifest.json";

export const ease = Easing.bezier(0.22, 1, 0.36, 1);

export const fade = (frame: number, start: number, len = 12) =>
  interpolate(frame, [start, start + len], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp", easing: ease });

// Background used by every scene: dark base, faint grid, soft glow.
export const Backdrop: React.FC<{ glow?: string }> = ({ glow = C.cyan }) => (
  <AbsoluteFill style={{ background: C.bg }}>
    <AbsoluteFill
      style={{
        backgroundImage: `linear-gradient(${C.border}55 1px, transparent 1px), linear-gradient(90deg, ${C.border}55 1px, transparent 1px)`,
        backgroundSize: "40px 40px",
        maskImage: "radial-gradient(ellipse at center, black 30%, transparent 75%)",
        WebkitMaskImage: "radial-gradient(ellipse at center, black 30%, transparent 75%)",
      }}
    />
    <AbsoluteFill style={{ background: `radial-gradient(circle at 50% 40%, ${glow}14, transparent 55%)` }} />
  </AbsoluteFill>
);

// Scene wrapper: fades + de-blurs in over the first XFADE frames (skipped for the first scene).
export const SceneIn: React.FC<{ children: React.ReactNode; first?: boolean }> = ({ children, first }) => {
  const f = useCurrentFrame();
  const p = first ? 1 : fade(f, 0, 12);
  return <AbsoluteFill style={{ opacity: p, filter: p < 1 ? `blur(${(1 - p) * 6}px)` : undefined }}>{children}</AbsoluteFill>;
};

// Renders "**accent**" segments in the given colour.
export const Rich: React.FC<{ text: string; accent?: string }> = ({ text, accent = C.cyan }) => (
  <>
    {text.split(/(\*\*[^*]+\*\*)/g).map((seg, i) =>
      seg.startsWith("**") ? (
        <span key={i} style={{ color: accent, fontWeight: 600 }}>
          {seg.slice(2, -2)}
        </span>
      ) : (
        <span key={i}>{seg}</span>
      ),
    )}
  </>
);

// Lower-third caption track.
export const Captions: React.FC<{ cues: CaptionCue[]; y?: number; accent?: string }> = ({ cues, y = 678, accent }) => {
  const f = useCurrentFrame();
  return (
    <>
      {cues.map((c, i) => {
        if (f < c.from - 2 || f > c.to + 8) return null;
        const pin = fade(f, c.from, 8);
        const pout = 1 - fade(f, c.to - 6, 6);
        const o = Math.min(pin, pout);
        return (
          <div
            key={i}
            style={{
              position: "absolute", left: 0, right: 0, top: y, display: "flex", justifyContent: "center",
              transform: `translateY(calc(-50% + ${(1 - pin) * 12}px))`, opacity: o,
            }}
          >
            <div
              style={{
                fontFamily: FONT, fontWeight: 500, fontSize: 23, color: C.text, padding: "10px 22px",
                borderRadius: 999, background: "rgba(18,24,38,.78)", border: `1px solid ${C.border}`,
                boxShadow: "0 8px 30px rgba(0,0,0,.35)", whiteSpace: "nowrap", letterSpacing: "-0.005em",
              }}
            >
              <Rich text={c.text} accent={accent} />
            </div>
          </div>
        );
      })}
    </>
  );
};

type ShotId = keyof typeof manifest;

// Playwright-captured frame sequence, frame-locked to the composition.
export const ClipFrames: React.FC<{ shot: ShotId }> = ({ shot }) => {
  const f = useCurrentFrame();
  const n = (manifest[shot] as { frames: number }).frames;
  const idx = Math.max(0, Math.min(n - 1, f));
  return (
    <Img
      src={staticFile(`frames/${shot}/${String(idx).padStart(5, "0")}.jpg`)}
      style={{ width: 1200, height: 620, display: "block" }}
    />
  );
};

// The demo page in a clean window frame (native pixels, no scaling → crisp text).
export const DemoWindow: React.FC<{ shot: ShotId }> = ({ shot }) => (
  <div
    style={{
      position: "absolute", left: 40, top: 16, width: 1200, height: 620, borderRadius: 12, overflow: "hidden",
      border: `1px solid ${C.border}`, boxShadow: "0 24px 60px rgba(0,0,0,.55), 0 0 0 1px rgba(255,255,255,.02)",
    }}
  >
    <ClipFrames shot={shot} />
  </div>
);

export const Mono: React.FC<{ children: React.ReactNode; style?: React.CSSProperties }> = ({ children, style }) => (
  <span style={{ fontFamily: MONO, ...style }}>{children}</span>
);
