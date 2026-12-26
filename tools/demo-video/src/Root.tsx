import React from "react";
import { Composition } from "remotion";
import { PhoneLinkDemo } from "./PhoneLinkDemo";
import { FPS, HEIGHT, TOTAL_FRAMES, WIDTH } from "./timing";

export const RemotionRoot: React.FC = () => {
  return (
    <Composition
      id="PhoneLinkDemo"
      component={PhoneLinkDemo}
      durationInFrames={TOTAL_FRAMES}
      fps={FPS}
      width={WIDTH}
      height={HEIGHT}
    />
  );
};
