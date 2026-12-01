// Each shot is recorded as a deterministic frame sequence (30 fps).
// `frames` = scene duration + 12-frame transition overlap (see remotion/src/timings.ts).
export type Action =
  | { at: number; focus: true }
  | { at: number; type: string; msPerChar: number }
  | { at: number; run: string };

export interface Shot {
  id: string;
  frames: number;
  actions: Action[];
}

const JOINT = "Can I open a joint account with my spouse?";

export const SHOTS: Shot[] = [
  {
    id: "grounded", // Scene 3 — 9 s
    frames: 9 * 30 + 12,
    actions: [
      { at: 150, focus: true },
      { at: 400, type: "When is the market open for trading?", msPerChar: 55 },
      { at: 2600, run: "grounded" },
    ],
  },
  {
    id: "out_of_domain", // Scene 4 — 6 s
    frames: 6 * 30 + 12,
    actions: [
      { at: 150, focus: true },
      { at: 300, type: "Can you recommend a good pasta recipe?", msPerChar: 45 },
      { at: 2200, run: "out_of_domain" },
    ],
  },
  {
    id: "feedback", // Scene 5 — 17 s (escalate → human review → write-back → re-ask)
    frames: 17 * 30 + 12,
    actions: [
      { at: 150, focus: true },
      { at: 250, type: JOINT, msPerChar: 40 },
      { at: 2000, run: "escalate" },
      { at: 6000, run: "review" },
      { at: 11000, type: JOINT, msPerChar: 33 },
      { at: 12600, run: "relearned" },
    ],
  },
];
