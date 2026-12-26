import React from "react";
import { AbsoluteFill, Sequence } from "remotion";
import { OceanBackdrop } from "./components/OceanBackdrop";
import { CLIP_MANIFEST } from "./clipManifest.generated";
import { ConnectScene } from "./scenes/ConnectScene";
import { FileDropScene } from "./scenes/FileDropScene";
import { FocusedUiScene } from "./scenes/FocusedUiScene";
import { HeroScene } from "./scenes/HeroScene";
import { OutroScene } from "./scenes/OutroScene";
import { ScreenMirrorScene } from "./scenes/ScreenMirrorScene";
import { getScene, normalizeClipManifest } from "./timing";

export const PhoneLinkDemo: React.FC = () => {
  const manifest = normalizeClipManifest(CLIP_MANIFEST);

  const hero = getScene("hero");
  const connect = getScene("connect");
  const screenMirror = getScene("screenMirror");
  const fileTransfer = getScene("fileTransfer");
  const focusedUi = getScene("focusedUi");
  const outro = getScene("outro");

  return (
    <AbsoluteFill>
      <OceanBackdrop loopSafe />

      <Sequence from={hero.start} durationInFrames={hero.duration} name="HeroIntro">
        <HeroScene />
      </Sequence>

      <Sequence
        from={connect.start}
        durationInFrames={connect.duration}
        name="PairAndBentoHome"
      >
        <ConnectScene />
      </Sequence>

      <Sequence
        from={screenMirror.start}
        durationInFrames={screenMirror.duration}
        name="ScreenMirroring"
      >
        <ScreenMirrorScene manifest={manifest} />
      </Sequence>

      <Sequence
        from={fileTransfer.start}
        durationInFrames={fileTransfer.duration}
        name="FileTransfer"
      >
        <FileDropScene manifest={manifest} />
      </Sequence>

      <Sequence
        from={focusedUi.start}
        durationInFrames={focusedUi.duration}
        name="FocusedUiRailAndTheme"
      >
        <FocusedUiScene manifest={manifest} />
      </Sequence>

      <Sequence from={outro.start} durationInFrames={outro.duration} name="LoopOutro">
        <OutroScene />
      </Sequence>
    </AbsoluteFill>
  );
};
