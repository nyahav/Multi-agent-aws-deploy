import { continueRender, delayRender, staticFile } from "remotion";

// Load bundled fonts before any frame renders (no CDN at render time).
const FACES: [string, string, string][] = [
  ["Inter", "400", "inter-latin-400-normal.woff2"],
  ["Inter", "500", "inter-latin-500-normal.woff2"],
  ["Inter", "600", "inter-latin-600-normal.woff2"],
  ["Inter", "700", "inter-latin-700-normal.woff2"],
  ["JetBrains Mono", "400", "jetbrains-mono-latin-400-normal.woff2"],
  ["JetBrains Mono", "500", "jetbrains-mono-latin-500-normal.woff2"],
];

let loaded = false;
export function loadFonts() {
  if (loaded) return;
  loaded = true;
  const handle = delayRender("fonts");
  Promise.all(
    FACES.map(([family, weight, file]) =>
      new FontFace(family, `url(${staticFile(`fonts/${file}`)})`, { weight }).load().then((f) => {
        document.fonts.add(f);
      }),
    ),
  )
    .then(() => continueRender(handle))
    .catch((e) => {
      console.error(e);
      continueRender(handle);
    });
}
