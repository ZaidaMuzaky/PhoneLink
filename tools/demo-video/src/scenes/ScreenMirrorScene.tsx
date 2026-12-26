import React from "react";
import {
  AbsoluteFill,
  OffthreadVideo,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { DesktopFrame } from "../components/DeviceFrames";
import { ScreenTabFallback } from "../components/GtkMockViews";
import { GlassCallout, StatusPill } from "../components/Overlays";
import { DESKTOP_H, DESKTOP_W, FONT_FAMILY, OCEAN } from "../theme";
import type { ClipManifest } from "../timing";

interface ScreenMirrorSceneProps {
  manifest: ClipManifest;
}

export const ScreenMirrorScene: React.FC<ScreenMirrorSceneProps> = ({
  manifest,
}) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const enter = spring({
    frame,
    fps,
    config: { damping: 18, stiffness: 125 },
  });
  const calloutIn = spring({
    frame: frame - 18,
    fps,
    config: { damping: 18, stiffness: 150 },
  });

  // Smooth cinematic camera push-in across 5s (bounded so bottom callout never collides)
  const pushScale = interpolate(frame, [0, 300], [0.96, 1.02], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const exit = interpolate(frame, [278, 299], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // Subtle periodic touch ripple to visualize remote control
  const rippleCycle = (frame - 55) % 95;
  const showRipple = frame >= 55 && rippleCycle >= 0 && rippleCycle < 36;
  const rippleScale = interpolate(rippleCycle, [0, 36], [0.35, 2.2], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const rippleOpacity = interpolate(rippleCycle, [0, 8, 36], [0, 0.72, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const frameScale = 1.12;

  return (
    <AbsoluteFill
      style={{
        alignItems: "center",
        justifyContent: "center",
        fontFamily: FONT_FAMILY,
        opacity: (1 - exit) * Math.min(1, enter * 1.3),
      }}
    >
      {/* Top compact section badge */}
      <div
        style={{
          position: "absolute",
          top: 40,
          display: "flex",
          alignItems: "center",
          gap: 14,
          transform: `translateY(${(1 - enter) * -16}px)`,
        }}
      >
        <StatusPill label="Screen Mirroring & Control" tone="ocean" />
        <span style={{ fontSize: 18, color: OCEAN.textMuted, fontWeight: 500 }}>
          {manifest.hasScreenMirrorClip ? "Live Capture" : "Preview Mode"}
        </span>
      </div>

      {/* Prominent Fedora desktop frame */}
      <div
        style={{
          marginTop: -10,
          transform: `scale(${pushScale * (0.94 + enter * 0.06)})`,
          position: "relative",
        }}
      >
        <DesktopFrame
          width={Math.round(DESKTOP_W * frameScale)}
          height={Math.round(DESKTOP_H * frameScale)}
        >
          {manifest.hasScreenMirrorClip ? (
            <OffthreadVideo
              src={staticFile("clips/screen-mirror.mp4")}
              muted
              style={{
                width: "100%",
                height: "100%",
                objectFit: "contain",
                backgroundColor: OCEAN.gtkWindowBg,
              }}
            />
          ) : (
            <div
              style={{
                width: DESKTOP_W,
                height: DESKTOP_H,
                transform: `scale(${frameScale})`,
                transformOrigin: "top left",
              }}
            >
              <ScreenTabFallback />
            </div>
          )}
        </DesktopFrame>

        {/* Subtle touch ripple over mirrored phone viewport */}
        {showRipple && (
          <div
            style={{
              position: "absolute",
              left: 720,
              top: 375,
              width: 54,
              height: 54,
              borderRadius: "50%",
              border: `2.5px solid ${OCEAN.oceanCyan}`,
              backgroundColor: "rgba(34, 211, 238, 0.16)",
              transform: `scale(${rippleScale})`,
              opacity: rippleOpacity,
              pointerEvents: "none",
            }}
          />
        )}
      </div>

      {/* Bottom centered callout with generous clearance */}
      <div
        style={{
          position: "absolute",
          bottom: 34,
          opacity: calloutIn,
          transform: `translateY(${(1 - calloutIn) * 24}px)`,
        }}
      >
        <GlassCallout
          title="Low-Latency H.264 Mirroring · Zero ADB"
          subtitle="Live portrait/landscape rotation & remote touch via Accessibility Service"
          accent="cyan"
        />
      </div>
    </AbsoluteFill>
  );
};
