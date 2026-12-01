# Demo video pipeline

A 58-second, 1280×720 demonstration video of the multi-agent support workflow, built from a
**mocked, deterministic demo page**: no AWS access or cost. The demo page replays flows that the
real app runs (see `app/api.py` and `app/main.py`), and it is labelled on screen as a simulated replay.

Outputs (in `out/`):

- `multi-agent-demo.mp4`: full video (H.264, 30 fps, AAC audio)
- `highlight-feedback-loop.gif`: the self-improving loop scene (960×540, 12 fps, ~17 s)

## Pipeline

```text
demo-page/      static HTML/JS console: chat, live agent graph, metrics panel, trace log
   │            window.demo.runScenario(id) → grounded | out_of_domain | escalate | review | relearned
   ▼
recorder/       Playwright drives the page on a paused virtual clock (page.clock), types with
   │            seeded human-like delays, and captures one JPEG per 1/30 s → frame-exact, repeatable
   ▼
remotion/       composes title cards, architecture animation, captions, Grafana + CI proof,
                closing card, music bed and SFX → out/multi-agent-demo.mp4
audio-gen/      synthesizes the music bed and sound effects from code (royalty-free by construction)
```

## Rebuild

Requires Node 20+.

```bash
cd video/recorder && npm install && npx playwright install chromium && npx tsx record.ts
cd ../ && node audio-gen/generate.mjs
cd remotion && npm install
npx remotion studio src/index.ts                     # preview / scrub
npx remotion render src/index.ts Demo ../out/multi-agent-demo.mp4 --codec=h264 --crf=18
```

GIF (uses Remotion's bundled ffmpeg):

```bash
npx remotion ffmpeg -y -ss 27.2 -t 16.8 -i ../out/multi-agent-demo.mp4 -r 12 \
  -vf "scale=960:-1:flags=lanczos,split[a][b];[a]palettegen=max_colors=160:stats_mode=diff[p];[b][p]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle" \
  -loop 0 ../out/highlight-feedback-loop.gif
```

## Where to change things

| What | File |
| --- | --- |
| Scene timings, caption text | `remotion/src/timings.ts` |
| Mocked questions, answers, scores | `demo-page/scenarios.js` |
| Per-scenario step timing | `demo-page/app.js` (`SCENARIOS`) |
| Typing and recording schedule | `recorder/shots.config.ts` |
| Colours and fonts | `remotion/src/theme.ts`, `demo-page/styles.css` |
| SFX mapping and volumes | `remotion/src/Video.tsx` |

## Accuracy notes

- Scores are illustrative values on either side of the real `KB_CONFIDENCE_THRESHOLD` (0.75).
- The domain gate is shown outside the six-node graph, as in `app/api.py`.
- The Terraform EKS target is shown as designed and CI-validated, **not deployed**.
- The FAQ content is generic. The real corpus in `data/faqs/` is not shown.
