// Procedurally synthesizes the music bed and UI sound effects as WAV files.
// Everything is generated from math here, so the audio is royalty-free by construction.
// Usage: node generate.mjs   → writes ../remotion/public/audio/*.wav
import { writeFileSync, mkdirSync } from "node:fs";
import { join, dirname } from "node:path";
import { fileURLToPath } from "node:url";

const SR = 44100;
const OUT = join(dirname(fileURLToPath(import.meta.url)), "..", "remotion", "public", "audio");
mkdirSync(OUT, { recursive: true });

// ---------- helpers ----------
let seed = 7;
const rnd = () => ((seed = (seed * 1664525 + 1013904223) >>> 0) / 4294967296);
const midi = (m) => 440 * Math.pow(2, (m - 69) / 12);
const TAU = Math.PI * 2;

function buffer(sec) { const n = Math.ceil(sec * SR); return [new Float32Array(n), new Float32Array(n)]; }

function writeWav(name, [L, R], peak = 0.89) {
  let max = 1e-9;
  for (let i = 0; i < L.length; i++) max = Math.max(max, Math.abs(L[i]), Math.abs(R[i]));
  const g = peak / max;
  const n = L.length, data = Buffer.alloc(44 + n * 4);
  data.write("RIFF", 0); data.writeUInt32LE(36 + n * 4, 4); data.write("WAVE", 8);
  data.write("fmt ", 12); data.writeUInt32LE(16, 16); data.writeUInt16LE(1, 20); data.writeUInt16LE(2, 22);
  data.writeUInt32LE(SR, 24); data.writeUInt32LE(SR * 4, 28); data.writeUInt16LE(4, 32); data.writeUInt16LE(16, 34);
  data.write("data", 36); data.writeUInt32LE(n * 4, 40);
  for (let i = 0; i < n; i++) {
    data.writeInt16LE(Math.round(Math.max(-1, Math.min(1, L[i] * g)) * 32767), 44 + i * 4);
    data.writeInt16LE(Math.round(Math.max(-1, Math.min(1, R[i] * g)) * 32767), 46 + i * 4);
  }
  writeFileSync(join(OUT, name), data);
  console.log("wrote", name, (n / SR).toFixed(2) + "s");
}

// Soft tone: a few harmonics with exponential decay and a short attack.
function tone(buf, t0, freq, dur, { amp = 0.3, attack = 0.005, decay = dur, harm = [1, 0.25, 0.08], pan = 0, glide = 0 } = {}) {
  const [L, R] = buf, s0 = Math.floor(t0 * SR), n = Math.floor(dur * SR);
  const gl = Math.cos((pan + 1) * Math.PI / 4), gr = Math.sin((pan + 1) * Math.PI / 4);
  let ph = 0;
  for (let i = 0; i < n && s0 + i < L.length; i++) {
    const t = i / SR;
    const f = freq * (1 + glide * (t / dur));
    ph += TAU * f / SR;
    const env = Math.min(1, t / attack) * Math.exp(-t / (decay / 4)) * Math.min(1, (dur - t) / 0.02);
    let v = 0;
    for (let h = 0; h < harm.length; h++) v += harm[h] * Math.sin(ph * (h + 1));
    v *= amp * env;
    L[s0 + i] += v * gl; R[s0 + i] += v * gr;
  }
}

// Filtered noise burst (one-pole low-pass with a moving cutoff).
function noise(buf, t0, dur, { amp = 0.3, from = 400, to = 4000, attack = 0.3, shape = 1 } = {}) {
  const [L, R] = buf, s0 = Math.floor(t0 * SR), n = Math.floor(dur * SR);
  let yl = 0, yr = 0;
  for (let i = 0; i < n && s0 + i < L.length; i++) {
    const p = i / n;
    const fc = from * Math.pow(to / from, p);
    const a = 1 - Math.exp(-TAU * fc / SR);
    yl += a * (rnd() * 2 - 1 - yl); yr += a * (rnd() * 2 - 1 - yr);
    const env = Math.pow(Math.min(p / attack, (1 - p) / (1 - attack)), shape);
    L[s0 + i] += yl * amp * env; R[s0 + i] += yr * amp * env;
  }
}

// Cheap stereo reverb: a few feedback comb filters.
function reverb([L, R], mix = 0.25, fb = 0.6) {
  const taps = [[0.0297, 0.0371], [0.0411, 0.0437], [0.0533, 0.0581]];
  const outL = Float32Array.from(L), outR = Float32Array.from(R);
  for (const [dl, dr] of taps) {
    const nl = Math.floor(dl * SR * 3), nr = Math.floor(dr * SR * 3);
    const bl = new Float32Array(L.length), br = new Float32Array(R.length);
    for (let i = 0; i < L.length; i++) {
      bl[i] = L[i] + (i >= nl ? bl[i - nl] * fb : 0);
      br[i] = R[i] + (i >= nr ? br[i - nr] * fb : 0);
      outL[i] += bl[i] * mix / taps.length; outR[i] += br[i] * mix / taps.length;
    }
  }
  return [outL, outR];
}

// ---------- music bed (60 s, A minor, ~100 bpm feel) ----------
function bed() {
  const DUR = 60;
  let buf = buffer(DUR);
  const [L, R] = buf;
  const chords = [
    [57, 60, 64, 69], // Am
    [53, 57, 60, 64], // Fmaj7
    [48, 55, 60, 64], // C
    [55, 59, 62, 67], // G
  ];
  const CH = 7.2; // seconds per chord
  // Pad: detuned soft voices with slow cross-fades.
  for (let c = 0; c * CH < DUR; c++) {
    const notes = chords[c % chords.length], t0 = c * CH;
    for (const m of notes) {
      for (const det of [-0.0018, 0.0018]) {
        const f = midi(m) * (1 + det), s0 = Math.floor(t0 * SR), n = Math.floor((CH + 2.4) * SR);
        const pan = det > 0 ? 0.45 : -0.45;
        const gl = Math.cos((pan + 1) * Math.PI / 4), gr = Math.sin((pan + 1) * Math.PI / 4);
        for (let i = 0; i < n && s0 + i < L.length; i++) {
          const t = i / SR;
          const env = Math.min(1, t / 2.0) * Math.min(1, Math.max(0, (CH + 2.4 - t) / 2.4));
          const trem = 1 + 0.08 * Math.sin(TAU * 0.13 * (t0 + t));
          const ph = TAU * f * t;
          const v = (Math.sin(ph) + 0.18 * Math.sin(2 * ph) + 0.05 * Math.sin(3 * ph)) * 0.05 * env * trem;
          L[s0 + i] += v * gl; R[s0 + i] += v * gr;
        }
      }
    }
    // Sub bass on the root
    tone(buf, t0, midi(notes[0] - 12), CH + 1.5, { amp: 0.12, attack: 1.2, decay: 40, harm: [1, 0.1] });
  }
  // Soft plucked arpeggio (8ths at 100 bpm) — gives forward motion without being busy.
  const step = 0.3;
  for (let t = 3.6, k = 0; t < DUR - 3; t += step, k++) {
    const notes = chords[Math.floor(t / CH) % chords.length];
    const m = notes[[0, 2, 1, 3, 2, 1, 3, 2][k % 8]] + 12;
    const accent = k % 4 === 0 ? 1 : 0.65;
    tone(buf, t, midi(m), 0.9, { amp: 0.055 * accent, attack: 0.004, decay: 0.7, harm: [1, 0.35, 0.1], pan: (k % 2 ? 0.3 : -0.3) });
  }
  buf = reverb(buf, 0.35, 0.55);
  // Master fade in / out
  for (let i = 0; i < buf[0].length; i++) {
    const t = i / SR;
    const g = Math.min(1, t / 2.5) * Math.min(1, Math.max(0, (DUR - t) / 4));
    buf[0][i] *= g; buf[1][i] *= g;
  }
  writeWav("bed.wav", buf, 0.7);
}

// ---------- sound effects ----------
function sfx() {
  let b;
  // Keyboard tick
  b = buffer(0.06); noise(b, 0, 0.03, { amp: 0.5, from: 2500, to: 6000, attack: 0.05, shape: 2 }); tone(b, 0, 1800, 0.02, { amp: 0.1 }); writeWav("key.wav", b, 0.5);
  // Node activation blip
  b = buffer(0.35); tone(b, 0, 1046.5, 0.3, { amp: 0.4, decay: 0.25, harm: [1, 0.15] }); b = reverb(b, 0.3); writeWav("blip.wav", b, 0.6);
  // Gate YES — two-tone up
  b = buffer(0.6); tone(b, 0, midi(76), 0.25, { amp: 0.35, decay: 0.2 }); tone(b, 0.09, midi(83), 0.4, { amp: 0.35, decay: 0.35 }); b = reverb(b, 0.3); writeWav("yes.wav", b, 0.65);
  // Gate NO — low muted thud + descending tone
  b = buffer(0.7); tone(b, 0, 110, 0.4, { amp: 0.6, decay: 0.3, harm: [1, 0.5, 0.2], glide: -0.3 }); tone(b, 0.02, midi(64), 0.35, { amp: 0.25, decay: 0.3, glide: -0.12 }); noise(b, 0, 0.15, { amp: 0.15, from: 300, to: 200, attack: 0.05 }); writeWav("no.wav", b, 0.75);
  // Answer chime — major arpeggio
  b = buffer(1.6); [72, 76, 79, 84].forEach((m, i) => tone(b, i * 0.07, midi(m), 1.2, { amp: 0.22, decay: 1.0, harm: [1, 0.2, 0.05], pan: -0.3 + i * 0.2 })); b = reverb(b, 0.4); writeWav("chime.wav", b, 0.6);
  // Escalate — soft two-tone down (amber)
  b = buffer(0.9); tone(b, 0, midi(79), 0.35, { amp: 0.3, decay: 0.3 }); tone(b, 0.14, midi(72), 0.6, { amp: 0.3, decay: 0.5 }); b = reverb(b, 0.35); writeWav("escalate.wav", b, 0.6);
  // Loop steps — rising plucks (4 pitches)
  [74, 77, 81, 84].forEach((m, i) => { b = buffer(0.6); tone(b, 0, midi(m), 0.5, { amp: 0.35, decay: 0.4, harm: [1, 0.4, 0.15, 0.05] }); b = reverb(b, 0.35); writeWav(`loop${i}.wav`, b, 0.55); });
  // Re-index sparkle
  b = buffer(1.8); [84, 88, 91, 96, 100].forEach((m, i) => tone(b, i * 0.05, midi(m), 1.0, { amp: 0.16, decay: 0.8, harm: [1, 0.1], pan: (i % 2 ? 0.4 : -0.4) })); noise(b, 0, 0.6, { amp: 0.05, from: 6000, to: 9000, attack: 0.1 }); b = reverb(b, 0.45); writeWav("sparkle.wav", b, 0.55);
  // Whoosh for scene transitions
  b = buffer(0.9); noise(b, 0, 0.8, { amp: 0.6, from: 250, to: 3500, attack: 0.65, shape: 1.6 }); writeWav("whoosh.wav", b, 0.5);
  // Title impact / swell
  b = buffer(3.0); tone(b, 0, 55, 2.5, { amp: 0.5, attack: 0.01, decay: 2.2, harm: [1, 0.3] }); noise(b, 0, 1.2, { amp: 0.2, from: 3000, to: 300, attack: 0.02 }); [57, 64, 69].forEach((m) => tone(b, 0.05, midi(m), 2.6, { amp: 0.1, attack: 0.2, decay: 2.4 })); b = reverb(b, 0.4); writeWav("impact.wav", b, 0.7);
  // Checklist tick
  b = buffer(0.3); tone(b, 0, midi(88), 0.18, { amp: 0.3, decay: 0.12, harm: [1, 0.1] }); b = reverb(b, 0.25); writeWav("tick.wav", b, 0.5);
}

bed();
sfx();
