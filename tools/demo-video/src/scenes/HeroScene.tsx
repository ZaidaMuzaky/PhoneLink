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

export const HeroScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const logoPop = spring({
    frame: frame - 4,
    fps,
    config: { damping: 14, stiffness: 170, mass: 0.85 },
  });

  const textPop = spring({
    frame: frame - 14,
    fps,
    config: { damping: 18, stiffness: 160 },
  });

  const pillsPop = spring({
    frame: frame - 26,
    fps,
    config: { damping: 19, stiffness: 145 },
  });

  // Fast exit straight into Connect scene at frame 120 (2.0s)
  const exitProgress = interpolate(frame, [100, 119], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const sceneOpacity = 1 - exitProgress;
  const sceneScale = 1 + exitProgress * 0.06;

  // Frame 0 starts completely clean (#0C1219) matching outro fade end
  const entryFade = interpolate(frame, [0, 12], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const badges = [
    { label: "Fedora GNOME", tone: "ocean" as const },
    { label: "Android", tone: "neutral" as const },
    { label: "No Cloud · No ADB", tone: "emerald" as const },
    { label: "TLS 1.3 mTLS", tone: "ocean" as const },
  ];

  return (
    <AbsoluteFill
      style={{
        alignItems: "center",
        justifyContent: "center",
        fontFamily: FONT_FAMILY,
        opacity: entryFade * sceneOpacity,
        transform: `scale(${sceneScale})`,
      }}
    >
      {/* Glowing halo behind logo */}
      <div
        style={{
          position: "absolute",
          width: 420,
          height: 420,
          borderRadius: "50%",
          background:
            "radial-gradient(circle, rgba(34, 211, 238, 0.28) 0%, rgba(2, 132, 199, 0.14) 45%, transparent 72%)",
          transform: `scale(${0.7 + logoPop * 0.45})`,
          opacity: logoPop,
        }}
      />

      <div
        style={{
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 28,
          zIndex: 2,
        }}
      >
        <div
          style={{
            transform: `scale(${0.62 + logoPop * 0.38}) translateY(${(1 - logoPop) * 26}px)`,
            opacity: logoPop,
          }}
        >
          <PhoneLinkLogoMark size={146} />
        </div>

        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 14,
            opacity: textPop,
            transform: `translateY(${(1 - textPop) * 24}px)`,
          }}
        >
          <h1
            style={{
              margin: 0,
              fontSize: 88,
              fontWeight: 800,
              letterSpacing: -2.4,
              color: "#FFFFFF",
              textShadow: "0 14px 40px rgba(0, 0, 0, 0.45)",
            }}
          >
            PhoneLink
          </h1>
          <p
            style={{
              margin: 0,
              fontSize: 30,
              fontWeight: 500,
              color: OCEAN.accentLight,
              letterSpacing: -0.3,
              opacity: 0.92,
            }}
          >
            Private Wi-Fi Companion for Fedora GNOME &amp; Android
          </p>
        </div>

        <div
          style={{
            display: "flex",
            gap: 14,
            marginTop: 10,
            opacity: pillsPop,
            transform: `translateY(${(1 - pillsPop) * 20}px)`,
          }}
        >
          {badges.map((b) => (
            <StatusPill key={b.label} label={b.label} tone={b.tone} />
          ))}
        </div>
      </div>
    </AbsoluteFill>
  );
};
