import React from "react";
import {
  AbsoluteFill,
  Img,
  interpolate,
  spring,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from "remotion";
import { DesktopFrame, PhoneFrame } from "../components/DeviceFrames";
import { DarkRailDesktopOverlay } from "../components/GtkMockViews";
import { AnimatedCursor, GlassCallout } from "../components/Overlays";
import { DESKTOP_H, DESKTOP_W, FONT_FAMILY, OCEAN } from "../theme";
import type { ClipManifest } from "../timing";

interface FocusedUiSceneProps {
  manifest: ClipManifest;
}

export const FocusedUiScene: React.FC<FocusedUiSceneProps> = ({ manifest }) => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const enter = spring({
    frame,
    fps,
    config: { damping: 18, stiffness: 125 },
  });

  // Part A (0..119): Cursor glides to collapse chevron & clicks at frame 42
  const cursorT = interpolate(frame, [8, 38], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const easedCursor = 1 - Math.pow(1 - cursorT, 3);
  const cursorX = interpolate(easedCursor, [0, 1], [660, 488]);
  const cursorY = interpolate(easedCursor, [0, 1], [540, 238]);
  const clickProgress = interpolate(frame, [42, 68], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const cursorOpacity =
    interpolate(frame, [4, 14], [0, 1], { extrapolateLeft: "clamp", extrapolateRight: "clamp" }) *
    interpolate(frame, [96, 114], [1, 0], { extrapolateLeft: "clamp", extrapolateRight: "clamp" });

  // Sidebar collapse blend right after click
  const railMix = interpolate(frame, [46, 68], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  // Part B (120..239): Diagonal Dark -> Light wipe across Desktop + Android
  const wipe = interpolate(frame, [122, 186], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const easedWipe = wipe < 0.5 ? 2 * wipe * wipe : 1 - Math.pow(-2 * wipe + 2, 2) / 2;
  const wipePct = easedWipe * 135; // overshoots 100% to clear diagonal corner cleanly

  const showLightLabel = frame >= 134;
  const exit = interpolate(frame, [218, 239], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const deskW = 1040;
  const deskH = 680;
  const phoneW = 308;
  const phoneH = Math.round((phoneW * 2400) / 1080); // ~684

  const clipPolygon = `polygon(0% 0%, ${wipePct}% 0%, ${Math.max(0, wipePct - 35)}% 100%, 0% 100%)`;

  return (
    <AbsoluteFill
      style={{
        alignItems: "center",
        justifyContent: "center",
        fontFamily: FONT_FAMILY,
        opacity: (1 - exit) * Math.min(1, enter * 1.25),
      }}
    >
      {/* Top heading */}
      <div
        style={{
          position: "absolute",
          top: 40,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 8,
        }}
      >
        <h2
          style={{
            margin: 0,
            fontSize: 44,
            fontWeight: 800,
            color: "#FFFFFF",
            letterSpacing: -1.1,
          }}
        >
          {showLightLabel ? "Native Dark & Light Themes" : "Minimizable 64px Icon Rail"}
        </h2>
        <span style={{ fontSize: 21, color: OCEAN.textMuted, fontWeight: 500 }}>
          {showLightLabel
            ? "Synced Link — Ocean across Fedora GTK4 & Android Material 3"
            : "Collapse the sidebar for maximum workspace focus"}
        </span>
      </div>

      {/* Side-by-side devices at crisp 1:1 desktop resolution */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          gap: 56,
          marginTop: 28,
          transform: `translateY(${(1 - enter) * 14}px)`,
        }}
      >
        {/* Desktop */}
        <DesktopFrame width={deskW} height={deskH}>
          {/* Base dark expanded */}
          <Img
            src={staticFile("assets/desktop-dark.png")}
            style={{
              position: "absolute",
              inset: 0,
              width: DESKTOP_W,
              height: DESKTOP_H,
              opacity: 1 - railMix,
            }}
          />

          {/* Dark collapsed 64px rail */}
          <div
            style={{
              position: "absolute",
              inset: 0,
              opacity: railMix,
            }}
          >
            <DarkRailDesktopOverlay hasRealAsset={manifest.hasDesktopRailDarkAsset} />
          </div>

          {/* Diagonal wipe to Light collapsed rail */}
          {easedWipe > 0 && (
            <div
              style={{
                position: "absolute",
                inset: 0,
                clipPath: clipPolygon,
                WebkitClipPath: clipPolygon,
              }}
            >
              <Img
                src={staticFile("assets/desktop-rail-light.png")}
                style={{ width: DESKTOP_W, height: DESKTOP_H, display: "block" }}
              />
            </div>
          )}

          {/* Luminous diagonal leading seam */}
          {easedWipe > 0.01 && easedWipe < 0.99 && (
            <div
              style={{
                position: "absolute",
                top: -80,
                bottom: -80,
                left: `${wipePct - 17.5}%`,
                width: 4,
                transform: "rotate(28.2deg)",
                background:
                  "linear-gradient(180deg, transparent 0%, #22D3EE 25%, #FFFFFF 50%, #22D3EE 75%, transparent 100%)",
                boxShadow: "0 0 28px rgba(34, 211, 238, 0.9)",
                pointerEvents: "none",
              }}
            />
          )}
        </DesktopFrame>

        {/* Android */}
        <PhoneFrame width={phoneW} height={phoneH}>
          <Img
            src={staticFile("assets/android-home-dark.png")}
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "cover",
            }}
          />
          {easedWipe > 0 && (
            <div
              style={{
                position: "absolute",
                inset: 0,
                clipPath: clipPolygon,
                WebkitClipPath: clipPolygon,
              }}
            >
              <Img
                src={staticFile("assets/android-home-light.png")}
                style={{
                  width: "100%",
                  height: "100%",
                  objectFit: "cover",
                }}
              />
            </div>
          )}
        </PhoneFrame>
      </div>

      {/* Animated cursor clicking collapse chevron */}
      <AnimatedCursor
        x={cursorX}
        y={cursorY}
        clickProgress={clickProgress}
        opacity={cursorOpacity}
      />

      {/* Bottom centered callout */}
      <div
        style={{
          position: "absolute",
          bottom: 28,
        }}
      >
        <GlassCallout
          title={
            showLightLabel
              ? "Dark & Light Themes · Unified Ocean Palette"
              : "255px Sidebar → 64px Icon Rail"
          }
          subtitle={
            showLightLabel
              ? "Zero top tabs on Fedora · Material 3 Expressive Bento on Android"
              : "One click collapses navigation with live notification badges"
          }
          accent={showLightLabel ? "emerald" : "cyan"}
        />
      </div>
    </AbsoluteFill>
  );
};
