// Single source of truth for scene timing (frames @ 30 fps). Total 1740 frames = 58 s.
// Each scene (except the last) renders XFADE extra frames underneath the next scene's fade-in.
export const XFADE = 12;

export const SCENES = {
  title: { from: 0, dur: 120 }, //        0:00–0:04
  architecture: { from: 120, dur: 240 }, // 0:04–0:12
  grounded: { from: 360, dur: 270 }, //   0:12–0:21
  outOfDomain: { from: 630, dur: 180 }, // 0:21–0:27
  feedback: { from: 810, dur: 510 }, //   0:27–0:44  (highlight)
  proof: { from: 1320, dur: 270 }, //     0:44–0:53
  closing: { from: 1590, dur: 150 }, //   0:53–0:58
} as const;

export const TOTAL = 1740;

export type CaptionCue = { from: number; to: number; text: string };

// Scene-relative caption cues. **text** = accent colour.
export const CAPTIONS: Record<string, CaptionCue[]> = {
  architecture: [
    { from: 18, to: 95, text: "A **domain gate** runs before any agent." },
    { from: 95, to: 165, text: "Six LangGraph nodes. KB and sentiment run **in parallel**." },
    { from: 165, to: 240, text: "Confidence decides who answers: **the model or a human**." },
  ],
  grounded: [
    { from: 8, to: 100, text: "A grounded, in-domain question." },
    { from: 100, to: 168, text: "KB retrieval and sentiment run **in parallel**." },
    { from: 168, to: 214, text: "Confidence **0.91 ≥ 0.75** → the LLM may answer." },
    { from: 214, to: 270, text: "Guardrail v4: **HIGH** filters + **contextual grounding**." },
  ],
  outOfDomain: [
    { from: 6, to: 80, text: "Now, an off-topic question." },
    { from: 80, to: 180, text: "Rejected at the **domain gate**. No agents. No LLM call." },
  ],
  feedback: [
    { from: 6, to: 132, text: "A question the knowledge base **can't** answer." },
    { from: 132, to: 200, text: "Confidence **0.31** → LLM **skipped**, escalated to **A2I**." },
    { from: 200, to: 330, text: "Human answer → **EventBridge → Lambda** → KB **re-indexed**." },
    { from: 330, to: 440, text: "Same question, asked again…" },
    { from: 440, to: 510, text: "**0.31 → 0.88**. Now answered automatically." },
  ],
  proof: [
    { from: 8, to: 140, text: "Prometheus metrics → **Grafana**, on local Kubernetes." },
    { from: 140, to: 270, text: "**CI quality gates** on every push." },
  ],
};
