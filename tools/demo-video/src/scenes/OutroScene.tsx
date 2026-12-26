import React from "react";
import {
  AbsoluteFill,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { PhoneLinkLogoMark, StatusPill } from "../components/Overlays";
import { FONT_FAMILY, OCEAN } from "../theme";

export const OutroScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const enter = spring({
    frame,
    fps,
    config: { damping: 16, stiffness: 145 },
  });

  // Final 24 frames (0.4s) fade cleanly to solid #0C1219 matching frame 0
  const loopFadeOut = interpolate(frame, [156, 179], [1, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <AbsoluteFill
      style={{
        alignItems: "center",
        justifyContent: "center",
        fontFamily: FONT_FAMILY,
        opacity: loopFadeOut,
      }}
    >
      <div
        style={{
          position: "absolute",
          width: 520,
          height: 520,
          borderRadius: "50%",
          background:
            "radial-gradient(circle, rgba(2, 132, 199, 0.28) 0%, rgba(34, 211, 238, 0.1) 48%, transparent 74%)",
          transform: `scale(${0.75 + enter * 0.3})`,
          opacity: enter,
        }}
      />

      <div
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 24,
          transform: `scale(${0.92 + enter * 0.08}) translateY(${(1 - enter) * 20}px)`,
          opacity: enter,
          zIndex: 2,
        }}
      >
        <PhoneLinkLogoMark size={128} />
        <h2
          style={{
            margin: 0,
            fontSize: 74,
            fontWeight: 800,
            color: "#FFFFFF",
            letterSpacing: -2.0,
          }}
        >
          PhoneLink
        </h2>
        <p
          style={{
            margin: 0,
            fontSize: 28,
            fontWeight: 500,
            color: OCEAN.accentLight,
            letterSpacing: -0.2,
          }}
        >
          Private Wi-Fi Companion for Fedora &amp; Android
        </p>
        <div style={{ display: "flex", gap: 14, marginTop: 8 }}>
          <StatusPill label="v1.0.0 · MIT Open Source" tone="ocean" />
          <StatusPill label="No Cloud · No ADB" tone="emerald" />
        </div>
      </div>
    </AbsoluteFill>
  );
};
