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
import { StatusPill } from "../components/Overlays";
import { FONT_FAMILY, OCEAN } from "../theme";

export const ConnectScene: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const enter = spring({
    frame,
    fps,
    config: { damping: 18, stiffness: 120 },
  });

  // Switch Android from Welcome -> Connected Bento Home around frame 105
  const pairedMix = interpolate(frame, [96, 122], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const pairedBadge = spring({
    frame: frame - 102,
    fps,
    config: { damping: 14, stiffness: 190 },
  });

  const beamPulse = (Math.sin(frame * 0.16) + 1) / 2;
  const packetProgress = ((frame % 60) / 60);

  const exit = interpolate(frame, [218, 239], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const deskW = 1040;
  const deskH = 680;
  const phoneW = 304;
  const phoneH = Math.round((phoneW * 2400) / 1080); // ~676
  const settledScale = enter >= 0.999 ? 1 : 0.96 + enter * 0.04;

  return (
    <AbsoluteFill
      style={{
        alignItems: "center",
        justifyContent: "center",
        fontFamily: FONT_FAMILY,
        opacity: (1 - exit) * Math.min(1, enter * 1.25),
      }}
    >
      {/* Top scene heading */}
      <div
        style={{
          position: "absolute",
          top: 66,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 10,
          transform: `translateY(${(1 - enter) * -20}px)`,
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
          Instant Encrypted Pairing
        </h2>
        <span style={{ fontSize: 22, color: OCEAN.textMuted, fontWeight: 500 }}>
          Pair once via QR or 6-digit code. Everything stays on your local Wi-Fi.
        </span>
      </div>

      {/* Main horizontal stage (deskW=1040 + gap=196 + phoneW=304 = 1540 -> left=190, beam x=1230..1426, center=1328) */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          gap: 196,
          marginTop: 72,
        }}
      >
        <DesktopFrame
          width={deskW}
          height={deskH}
          style={{
            transform: `translateX(${(1 - enter) * -60}px) scale(${settledScale})`,
          }}
        >
          <Img
            src={staticFile("assets/desktop-dark.png")}
            style={{ width: "100%", height: "100%", display: "block" }}
          />
        </DesktopFrame>

        <PhoneFrame
          width={phoneW}
          height={phoneH}
          style={{
            transform: `translateX(${(1 - enter) * 60}px) scale(${settledScale})`,
          }}
        >
          <Img
            src={staticFile("assets/android-welcome-dark.png")}
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "cover",
              opacity: 1 - pairedMix,
            }}
          />
          <Img
            src={staticFile("assets/android-home-dark.png")}
            style={{
              position: "absolute",
              inset: 0,
              width: "100%",
              height: "100%",
              objectFit: "cover",
              opacity: pairedMix,
              transform: `scale(${1.04 - pairedMix * 0.04})`,
            }}
          />
        </PhoneFrame>
      </div>

      {/* Glowing encrypted LAN beam strictly centered in the 196px gap (x=1230..1426) */}
      <svg
        width="196"
        height="160"
        viewBox="0 0 196 160"
        style={{
          position: "absolute",
          left: 1230,
          top: 496,
          pointerEvents: "none",
          opacity: enter * (1 - exit),
        }}
      >
        <defs>
          <linearGradient id="lanBeam" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop
              offset="0%"
              stopColor={pairedMix > 0.5 ? OCEAN.emerald : OCEAN.oceanCyan}
              stopOpacity="0.3"
            />
            <stop
              offset="50%"
              stopColor={pairedMix > 0.5 ? OCEAN.emerald : OCEAN.accent}
              stopOpacity="0.95"
            />
            <stop
              offset="100%"
              stopColor={pairedMix > 0.5 ? OCEAN.emerald : OCEAN.oceanCyan}
              stopOpacity="0.3"
            />
          </linearGradient>
        </defs>
        <path
          d="M 4 80 Q 98 22 192 80"
          fill="none"
          stroke="url(#lanBeam)"
          strokeWidth={4 + beamPulse * 2}
          strokeDasharray="12 10"
          strokeDashoffset={-frame * 1.4}
          strokeLinecap="round"
        />
        <path
          d="M 4 80 Q 98 138 192 80"
          fill="none"
          stroke="url(#lanBeam)"
          strokeWidth={3}
          strokeDasharray="8 12"
          strokeDashoffset={frame * 1.2}
          strokeLinecap="round"
          opacity={0.78}
        />
        <circle
          cx={4 + packetProgress * 188}
          cy={80 - Math.sin(packetProgress * Math.PI) * 29}
          r={6}
          fill={pairedMix > 0.5 ? OCEAN.emerald : OCEAN.oceanCyan}
        />
        <circle
          cx={192 - packetProgress * 188}
          cy={80 + Math.sin(packetProgress * Math.PI) * 29}
          r={5}
          fill={pairedMix > 0.5 ? OCEAN.emerald : "#BAE6FD"}
        />
      </svg>

      {/* Center floating protocol / paired badge anchored at exact gap midpoint x=1328 */}
      <div
        style={{
          position: "absolute",
          left: 1328,
          top: 552,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          gap: 10,
          transform: "translateX(-50%)",
        }}
      >
        <StatusPill
          label={pairedMix > 0.5 ? "Paired · Connected" : "TLS 1.3 mTLS"}
          tone={pairedMix > 0.5 ? "emerald" : "ocean"}
          style={{
            fontSize: 16,
            padding: "8px 16px",
            transform: `scale(${pairedMix > 0.5 ? 0.85 + pairedBadge * 0.15 : 1})`,
          }}
        />
        <span
          style={{
            fontSize: 14,
            fontWeight: 600,
            color: OCEAN.accentLight,
            backgroundColor: "rgba(12, 18, 25, 0.86)",
            padding: "5px 12px",
            borderRadius: 999,
            border: "1px solid rgba(186,230,253,0.18)",
            whiteSpace: "nowrap",
          }}
        >
          Local Wi-Fi · 54870/tcp
        </span>
      </div>
    </AbsoluteFill>
  );
};
