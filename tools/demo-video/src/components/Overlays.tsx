import React from "react";
import { Img, interpolate, staticFile } from "remotion";
import { FONT_FAMILY, OCEAN } from "../theme";

interface PhoneLinkLogoMarkProps {
  size: number;
  style?: React.CSSProperties;
}

export const PhoneLinkLogoMark: React.FC<PhoneLinkLogoMarkProps> = ({
  size,
  style,
}) => (
  <Img
    src={staticFile("assets/dev.phonelink.Desktop.svg")}
    style={{
      width: size,
      height: size,
      display: "block",
      borderRadius: size * 0.22,
      boxShadow: `0 ${size * 0.16}px ${size * 0.45}px rgba(2, 132, 199, 0.42)`,
      ...style,
    }}
  />
);

interface StatusPillProps {
  label: string;
  tone?: "ocean" | "emerald" | "neutral";
  style?: React.CSSProperties;
}

export const StatusPill: React.FC<StatusPillProps> = ({
  label,
  tone = "neutral",
  style,
}) => {
  const palette =
    tone === "emerald"
      ? {
          bg: "rgba(15, 53, 42, 0.88)",
          border: "rgba(52, 211, 153, 0.48)",
          dot: OCEAN.emerald,
          text: "#D1FAE5",
        }
      : tone === "ocean"
        ? {
            bg: "rgba(11, 74, 110, 0.65)",
            border: "rgba(56, 189, 248, 0.42)",
            dot: OCEAN.oceanCyan,
            text: "#E0F2FE",
          }
        : {
            bg: "rgba(22, 32, 43, 0.84)",
            border: "rgba(186, 230, 253, 0.2)",
            dot: OCEAN.accent,
            text: OCEAN.textPrimary,
          };

  return (
    <div
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 10,
        padding: "10px 20px",
        borderRadius: 999,
        backgroundColor: palette.bg,
        border: `1px solid ${palette.border}`,
        backdropFilter: "blur(12px)",
        fontFamily: FONT_FAMILY,
        fontSize: 20,
        fontWeight: 600,
        color: palette.text,
        letterSpacing: 0.2,
        whiteSpace: "nowrap",
        boxShadow: "0 10px 30px rgba(0,0,0,0.32)",
        ...style,
      }}
    >
      <span
        style={{
          width: 9,
          height: 9,
          borderRadius: "50%",
          backgroundColor: palette.dot,
          boxShadow: `0 0 12px ${palette.dot}`,
          flexShrink: 0,
        }}
      />
      <span>{label}</span>
    </div>
  );
};

interface GlassCalloutProps {
  title: string;
  subtitle?: string;
  accent?: "cyan" | "emerald";
  style?: React.CSSProperties;
}

export const GlassCallout: React.FC<GlassCalloutProps> = ({
  title,
  subtitle,
  accent = "cyan",
  style,
}) => {
  const dotColor = accent === "emerald" ? OCEAN.emerald : OCEAN.oceanCyan;
  return (
    <div
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 16,
        padding: "16px 24px",
        borderRadius: 16,
        background:
          "linear-gradient(135deg, rgba(16, 26, 38, 0.88) 0%, rgba(12, 18, 25, 0.82) 100%)",
        border: `1px solid ${
          accent === "emerald"
            ? "rgba(52, 211, 153, 0.36)"
            : "rgba(56, 189, 248, 0.34)"
        }`,
        backdropFilter: "blur(16px)",
        boxShadow:
          "0 20px 50px rgba(0, 0, 0, 0.48), inset 0 1px 0 rgba(255,255,255,0.08)",
        fontFamily: FONT_FAMILY,
        ...style,
      }}
    >
      <div
        style={{
          width: 12,
          height: 12,
          borderRadius: "50%",
          backgroundColor: dotColor,
          boxShadow: `0 0 16px ${dotColor}`,
          flexShrink: 0,
        }}
      />
      <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
        <span
          style={{
            fontSize: 22,
            fontWeight: 700,
            color: OCEAN.textPrimary,
            letterSpacing: -0.2,
          }}
        >
          {title}
        </span>
        {subtitle ? (
          <span
            style={{
              fontSize: 16,
              fontWeight: 500,
              color: OCEAN.textMuted,
            }}
          >
            {subtitle}
          </span>
        ) : null}
      </div>
    </div>
  );
};

interface AnimatedCursorProps {
  x: number;
  y: number;
  clickProgress?: number; // 0 = idle, (0..1] = ripple animation
  opacity?: number;
}

export const AnimatedCursor: React.FC<AnimatedCursorProps> = ({
  x,
  y,
  clickProgress = 0,
  opacity = 1,
}) => {
  const rippleScale = interpolate(clickProgress, [0, 1], [0.4, 2.4], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const rippleOpacity = interpolate(clickProgress, [0, 0.15, 1], [0, 0.85, 0], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const pressScale =
    clickProgress > 0 && clickProgress < 0.35 ? 0.86 : 1;

  return (
    <div
      style={{
        position: "absolute",
        left: x,
        top: y,
        pointerEvents: "none",
        opacity,
        zIndex: 40,
      }}
    >
      {clickProgress > 0 && (
        <div
          style={{
            position: "absolute",
            left: -24,
            top: -24,
            width: 48,
            height: 48,
            borderRadius: "50%",
            border: `2.5px solid ${OCEAN.oceanCyan}`,
            backgroundColor: "rgba(34, 211, 238, 0.18)",
            transform: `scale(${rippleScale})`,
            opacity: rippleOpacity,
          }}
        />
      )}
      <svg
        width="34"
        height="34"
        viewBox="0 0 28 28"
        style={{
          transform: `scale(${pressScale})`,
          transformOrigin: "4px 4px",
          filter: "drop-shadow(0 6px 12px rgba(0,0,0,0.55))",
        }}
      >
        <path
          d="M4 3L23 14.2L14.3 15.8L10.6 24L4 3Z"
          fill="#FFFFFF"
          stroke="#0C1219"
          strokeWidth="2"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
};
