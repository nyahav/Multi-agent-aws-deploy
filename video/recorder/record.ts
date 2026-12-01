// Drives the mocked demo page with Playwright and captures a deterministic, frame-accurate
// image sequence per shot. The page runs on Playwright's virtual clock (page.clock), which we
// advance exactly 1/30 s per frame, so output is crisp and identical on every run.
//
// Usage:  npx tsx record.ts            (all shots)
//         npx tsx record.ts grounded   (one shot)
import { chromium, type Page } from "playwright";
import { mkdirSync, rmSync, writeFileSync, existsSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { SHOTS, type Shot } from "./shots.config";

const FPS = 30;
const VIEWPORT = { width: 1200, height: 620 };
const ROOT = resolve(__dirname, "..");
const PAGE_URL = pathToFileURL(join(ROOT, "demo-page", "index.html")).href;
const FRAMES_DIR = join(ROOT, "remotion", "public", "frames");
const MANIFEST = join(ROOT, "remotion", "src", "manifest.json");

// Seeded PRNG for human-like (but reproducible) typing rhythm.
function mulberry32(seed: number) {
  return () => {
    seed |= 0; seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

type Step = { t: number; kind: "focus" } | { t: number; kind: "key"; ch: string } | { t: number; kind: "run"; id: string };

function expand(shot: Shot): Step[] {
  const rnd = mulberry32(42 + shot.id.length);
  const steps: Step[] = [];
  for (const a of shot.actions) {
    if ("focus" in a) steps.push({ t: a.at, kind: "focus" });
    else if ("run" in a) steps.push({ t: a.at, kind: "run", id: a.run });
    else {
      let t = a.at;
      for (const ch of a.type) {
        steps.push({ t, kind: "key", ch });
        // jitter ±45%, small extra pause after spaces/punctuation
        t += a.msPerChar * (0.55 + rnd() * 0.9) + (ch === " " ? a.msPerChar * 0.35 : 0);
      }
    }
  }
  return steps.sort((x, y) => x.t - y.t);
}

async function recordShot(page: Page, shot: Shot) {
  const out = join(FRAMES_DIR, shot.id);
  rmSync(out, { recursive: true, force: true });
  mkdirSync(out, { recursive: true });

  const T = Date.parse("2026-12-01T10:24:03.000Z");
  await page.clock.install({ time: T });
  await page.goto(PAGE_URL);
  await page.evaluate(() => (window as any).demo.ready);
  // Freeze natural time flow: from here on only runFor() advances the page clock.
  await page.clock.pauseAt(T + 5000);
  await page.clock.runFor(100);
  const t0: number = await page.evaluate(() => performance.now());

  const steps = expand(shot);
  let si = 0;
  let elapsed = 0;
  for (let f = 0; f < shot.frames; f++) {
    const target = Math.round((f * 1000) / FPS);
    // Run every action due by this frame, at its own virtual time.
    while (si < steps.length && steps[si].t <= target) {
      const s = steps[si++];
      const at = Math.round(s.t);
      if (at > elapsed) { await page.clock.runFor(at - elapsed); elapsed = at; }
      if (s.kind === "focus") await page.evaluate(() => (window as any).demo.focus());
      else if (s.kind === "key") await page.keyboard.type(s.ch);
      else await page.evaluate((id) => { (window as any).demo.runScenario(id); }, s.id);
    }
    if (target > elapsed) { await page.clock.runFor(target - elapsed); elapsed = target; }
    await page.screenshot({ path: join(out, `${String(f).padStart(5, "0")}.jpg`), type: "jpeg", quality: 93, caret: "hide" });
    if (f % 60 === 0) process.stdout.write(`  ${shot.id}: frame ${f}/${shot.frames}\n`);
  }

  const events: { t: number; kind: string }[] = await page.evaluate(() => (window as any).demo.events);
  return {
    frames: shot.frames,
    events: events.map((e) => ({ frame: Math.round(((e.t - t0) / 1000) * FPS), kind: e.kind })),
  };
}

async function main() {
  const only = process.argv[2];
  const manifest: Record<string, unknown> = existsSync(MANIFEST) ? JSON.parse(readFileSync(MANIFEST, "utf8")) : {};
  const browser = await chromium.launch();
  try {
    for (const shot of SHOTS.filter((s) => !only || s.id === only)) {
      console.log(`Recording ${shot.id} (${shot.frames} frames)`);
      const ctx = await browser.newContext({ viewport: VIEWPORT, deviceScaleFactor: 1 });
      const page = await ctx.newPage();
      page.on("pageerror", (e) => console.error("PAGE ERROR:", e.message));
      manifest[shot.id] = await recordShot(page, shot);
      await ctx.close();
    }
  } finally {
    await browser.close();
  }
  writeFileSync(MANIFEST, JSON.stringify(manifest, null, 2));
  console.log("Manifest written:", MANIFEST);
}

main().catch((e) => { console.error(e); process.exit(1); });
