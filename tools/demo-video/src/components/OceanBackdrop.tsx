import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame } from "remotion";
import { OCEAN } from "../theme";
import { TOTAL_FRAMES } from "../timing";

interface OceanBackdropProps {
  /** Enable seamless fade-to-solid-#0C1219 on first/last frames for looping WebP. */
  loopSafe?: boolean;
  /** Slight tint intensity multiplier for bright scenes. */
  intensity?: number;
}

export const OceanBackdrop: React.FC<OceanBackdropProps> = ({
  loopSafe = true,
  intensity = 1,
}) => {
  const frame = useCurrentFrame();

  // Gentle organic drift across the full 23s composition
  const driftA = Math.sin((frame / TOTAL_FRAMES) * Math.PI * 2) * 80;
  const driftB = Math.cos((frame / TOTAL_FRAMES) * Math.PI * 2) * 60;

  // Match frame 0 and frame 1379 identically (#0C1219 solid)
  const loopEnvelope = loopSafe
    ? Math.min(
        interpolate(frame, [0, 18], [0, 1], { extrapolateRight: "clamp" }),
        interpolate(frame, [TOTAL_FRAMES - 24, TOTAL_FRAMES - 1], [1, 0], {
          extrapolateLeft: "clamp",
          extrapolateRight: "clamp",
        }),
      )
    : 1;

  const alpha = loopEnvelope * intensity;

  return (
    <AbsoluteFill style={{ backgroundColor: OCEAN.deepNavy, overflow: "hidden" }}>
      {/* Soft Ocean radial glows */}
      <div
        style={{
          position: "absolute",
          inset: -160,
          opacity: alpha,
          background: `
            radial-gradient(64% 58% at ${22 + driftA * 0.06}% ${18 + driftB * 0.05}%, rgba(2, 132, 199, 0.34) 0%, rgba(12, 74, 110, 0.16) 42%, transparent 72%),
            radial-gradient(52% 48% at ${82 - driftA * 0.05}% ${80 - driftB * 0.06}%, rgba(34, 211, 238, 0.22) 0%, rgba(2, 132, 199, 0.08) 45%, transparent 72%),
            radial-gradient(40% 40% at 50% 50%, rgba(12, 74, 110, 0.18) 0%, transparent 70%)
          `,
        }}
      />

      {/* Subtle architectural dot matrix */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          opacity: 0.22 * alpha,
          backgroundImage:
            "radial-gradient(rgba(186, 230, 253, 0.26) 1px, transparent 1px)",
          backgroundSize: "44px 44px",
          maskImage:
            "radial-gradient(ellipse 75% 70% at 50% 50%, black 20%, transparent 100%)",
          WebkitMaskImage:
            "radial-gradient(ellipse 75% 70% at 50% 50%, black 20%, transparent 100%)",
        }}
      />

      {/* Subtle vignette to ground device frames */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background:
            "radial-gradient(ellipse 88% 85% at 50% 48%, transparent 55%, rgba(6, 10, 15, 0.65) 100%)",
        }}
      />
    </AbsoluteFill>
  );
};
