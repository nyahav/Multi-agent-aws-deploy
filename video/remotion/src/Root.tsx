import React from "react";
import { Composition } from "remotion";
import { Video } from "./Video";
import { loadFonts } from "./fonts";
import { FPS, H, W } from "./theme";
import { TOTAL } from "./timings";

loadFonts();

export const Root: React.FC = () => (
  <Composition id="Demo" component={Video} durationInFrames={TOTAL} fps={FPS} width={W} height={H} />
);
