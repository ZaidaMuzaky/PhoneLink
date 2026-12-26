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
import { FilesTabFallback } from "../components/GtkMockViews";
import { GlassCallout, PhoneLinkLogoMark, StatusPill } from "../components/Overlays";
import { DESKTOP_H, DESKTOP_W, FONT_FAMILY, OCEAN } from "../theme";
import type { ClipManifest } from "../timing";

interface FileDropSceneProps {
  manifest: ClipManifest;
}

export const FileDropScene: React.FC<FileDropSceneProps> = ({ manifest }) => {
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
  const toastIn = spring({
    frame: frame - 165,
    fps,
    config: { damping: 15, stiffness: 170 },
  });

  const exit = interpolate(frame, [278, 299], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const frameScale = 1.22;

  return (
    <AbsoluteFill
      style={{
        alignItems: "center",
        justifyContent: "center",
        fontFamily: FONT_FAMILY,
        opacity: (1 - exit) * Math.min(1, enter * 1.3),
      }}
    >
      {/* Top section pill */}
      <div
        style={{
          position: "absolute",
          top: 52,
          display: "flex",
          alignItems: "center",
          gap: 14,
          transform: `translateY(${(1 - enter) * -16}px)`,
        }}
      >
        <StatusPill label="Fast LAN File Transfer" tone="emerald" />
        <span style={{ fontSize: 18, color: OCEAN.textMuted, fontWeight: 500 }}>
          {manifest.hasFileDropClip ? "Phone → Desktop Live Transfer" : "Multi-File Preview"}
        </span>
      </div>

      {/* Main Fedora window slightly left-shifted to give toast breathing room */}
      <div
        style={{
          marginTop: 48,
          marginLeft: -80,
          transform: `scale(${0.95 + enter * 0.05})`,
        }}
      >
        <DesktopFrame
          width={Math.round(DESKTOP_W * frameScale)}
          height={Math.round(DESKTOP_H * frameScale)}
        >
          {manifest.hasFileDropClip ? (
            <OffthreadVideo
              src={staticFile("clips/file-drop.mp4")}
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
              <FilesTabFallback />
            </div>
          )}
        </DesktopFrame>
      </div>

      {/* Bottom-left focused verification callout */}
      <div
        style={{
          position: "absolute",
          left: 86,
          bottom: 62,
          opacity: calloutIn,
          transform: `translateY(${(1 - calloutIn) * 24}px)`,
        }}
      >
        <GlassCallout
          title="SHA-256 Verified · Local Wi-Fi Speed"
          subtitle="Direct mTLS transfer channel with multi-file queue & instant cancel"
          accent="emerald"
        />
      </div>

      {/* Compact GNOME-style incoming file toast (top-right, no mock chat reply) */}
      <div
        style={{
          position: "absolute",
          right: 68,
          top: 138,
          width: 400,
          padding: "16px 20px",
          borderRadius: 16,
          background:
            "linear-gradient(135deg, rgba(22, 32, 43, 0.94) 0%, rgba(16, 24, 34, 0.92) 100%)",
          border: "1px solid rgba(52, 211, 153, 0.38)",
          boxShadow: "0 24px 60px rgba(0, 0, 0, 0.52)",
          display: "flex",
          alignItems: "center",
          gap: 14,
          opacity: Math.max(0, Math.min(1, toastIn)),
          transform: `translateY(${(1 - Math.max(0, toastIn)) * -26}px)`,
        }}
      >
        <PhoneLinkLogoMark size={40} style={{ boxShadow: "none" }} />
        <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
          <div
            style={{
              fontSize: 13,
              fontWeight: 700,
              color: OCEAN.emerald,
              letterSpacing: 0.3,
              textTransform: "uppercase",
            }}
          >
            PhoneLink · File Received
          </div>
          <div style={{ fontSize: 17, fontWeight: 700, color: "#FFFFFF" }}>
            release-notes.pdf
          </div>
          <div style={{ fontSize: 13.5, color: OCEAN.textMuted }}>
            Saved to Downloads/PhoneLink
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
