import React from "react";
import { AbsoluteFill, Audio, Sequence, interpolate, staticFile } from "remotion";
import { SceneIn } from "./components/common";
import { ArchitectureScene } from "./scenes/ArchitectureScene";
import { DemoScene, ProofScene } from "./scenes/DemoScenes";
import { ClosingScene, TitleScene } from "./scenes/TitleScenes";
import { C } from "./theme";
import { SCENES, TOTAL, XFADE } from "./timings";
import manifest from "./manifest.json";

// Demo-page events (recorded by Playwright) → sound effects.
const SFX: Record<string, { file: string; volume: number } | null> = {
  key: { file: "key.wav", volume: 0.16 },
  submit: { file: "tick.wav", volume: 0.35 },
  gate_yes: { file: "yes.wav", volume: 0.32 },
  gate_no: { file: "no.wav", volume: 0.55 },
  node: { file: "blip.wav", volume: 0.2 },
  route: { file: "tick.wav", volume: 0.3 },
  route_low: { file: "tick.wav", volume: 0.3 },
  pass: { file: "tick.wav", volume: 0.3 },
  answer: { file: "chime.wav", volume: 0.32 },
  escalate: { file: "escalate.wav", volume: 0.45 },
  review: { file: "tick.wav", volume: 0.35 },
  loop_step: null, // handled with rising pitches below
  reindex: { file: "sparkle.wav", volume: 0.5 },
  learned: null,
  reject: null,
};

const ShotSfx: React.FC<{ shot: keyof typeof manifest; from: number }> = ({ shot, from }) => {
  let loopIdx = 0;
  const events = (manifest[shot] as { events: { frame: number; kind: string }[] }).events;
  return (
    <>
      {events.map((e, i) => {
        const s = e.kind === "loop_step" ? { file: `loop${Math.min(3, loopIdx++)}.wav`, volume: 0.42 } : SFX[e.kind];
        if (!s) return null;
        return (
          <Sequence key={i} from={from + e.frame} durationInFrames={60} layout="none">
            <Audio src={staticFile(`audio/${s.file}`)} volume={s.volume} />
          </Sequence>
        );
      })}
    </>
  );
};

const Sfx: React.FC<{ at: number; file: string; volume: number; dur?: number }> = ({ at, file, volume, dur = 90 }) => (
  <Sequence from={at} durationInFrames={dur} layout="none">
    <Audio src={staticFile(`audio/${file}`)} volume={volume} />
  </Sequence>
);

export const Video: React.FC = () => {
  const s = SCENES;
  const seq = (k: keyof typeof SCENES, node: React.ReactNode, last = false) => (
    <Sequence from={s[k].from} durationInFrames={s[k].dur + (last ? 0 : XFADE)} name={k}>
      <SceneIn first={k === "title"}>{node}</SceneIn>
    </Sequence>
  );
  return (
    <AbsoluteFill style={{ background: C.bg }}>
      {seq("title", <TitleScene />)}
      {seq("architecture", <ArchitectureScene />)}
      {seq("grounded", <DemoScene shot="grounded" cues="grounded" />)}
      {seq("outOfDomain", <DemoScene shot="out_of_domain" cues="outOfDomain" glow={C.red} accent={C.red} />)}
      {seq("feedback", <DemoScene shot="feedback" cues="feedback" glow={C.violet} accent={C.violet} />)}
      {seq("proof", <ProofScene />)}
      {seq("closing", <ClosingScene />, true)}

      {/* Music bed: quiet, fades in/out */}
      <Audio
        src={staticFile("audio/bed.wav")}
        volume={(f) =>
          0.32 * interpolate(f, [0, 30, TOTAL - 60, TOTAL], [0, 1, 1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" })
        }
      />

      {/* Scene-level SFX */}
      <Sfx at={0} file="impact.wav" volume={0.2} />
      {(["architecture", "grounded", "outOfDomain", "feedback", "proof", "closing"] as const).map((k) => (
        <Sfx key={k} at={s[k].from - 6} file="whoosh.wav" volume={0.22} dur={30} />
      ))}
      <ShotSfx shot="grounded" from={s.grounded.from} />
      <ShotSfx shot="out_of_domain" from={s.outOfDomain.from} />
      <ShotSfx shot="feedback" from={s.feedback.from} />
      {[0, 1, 2, 3, 4].map((i) => (
        <Sfx key={i} at={s.proof.from + 150 + i * 10} file="tick.wav" volume={0.28} dur={20} />
      ))}
      <Sfx at={s.closing.from + 58} file="chime.wav" volume={0.3} dur={60} />
    </AbsoluteFill>
  );
};
