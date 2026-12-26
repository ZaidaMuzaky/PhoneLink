import React from "react";
import { OCEAN } from "../theme";

interface DesktopFrameProps {
  width: number;
  height: number;
  children: React.ReactNode;
  style?: React.CSSProperties;
}

export const DesktopFrame: React.FC<DesktopFrameProps> = ({
  width,
  height,
  children,
  style,
}) => {
  return (
    <div
      style={{
        width,
        height,
        borderRadius: 18,
        overflow: "hidden",
        position: "relative",
        backgroundColor: OCEAN.gtkWindowBg,
        border: "1px solid rgba(186, 230, 253, 0.18)",
        boxShadow:
          "0 40px 100px rgba(0, 0, 0, 0.58), 0 0 0 1px rgba(12, 74, 110, 0.25), 0 0 60px rgba(2, 132, 199, 0.12)",
        ...style,
      }}
    >
      {children}
      {/* Faint top sheen */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          pointerEvents: "none",
          borderRadius: 18,
          boxShadow: "inset 0 1px 0 rgba(255, 255, 255, 0.14)",
        }}
      />
    </div>
  );
};

interface PhoneFrameProps {
  width: number;
  height: number;
  children: React.ReactNode;
  style?: React.CSSProperties;
}

export const PhoneFrame: React.FC<PhoneFrameProps> = ({
  width,
  height,
  children,
  style,
}) => {
  const bezel = Math.max(6, Math.round(width * 0.028));
  const outerRadius = Math.round(width * 0.13);
  const innerRadius = Math.max(12, outerRadius - bezel + 2);

  return (
    <div
      style={{
        width,
        height,
        padding: bezel,
        boxSizing: "border-box",
        borderRadius: outerRadius,
        background:
          "linear-gradient(155deg, #273445 0%, #111822 45%, #1c2836 100%)",
        border: "1.5px solid rgba(186, 230, 253, 0.24)",
        boxShadow:
          "0 36px 90px rgba(0, 0, 0, 0.62), 0 0 48px rgba(34, 211, 238, 0.12)",
        position: "relative",
        ...style,
      }}
    >
      <div
        style={{
          width: "100%",
          height: "100%",
          borderRadius: innerRadius,
          overflow: "hidden",
          position: "relative",
          backgroundColor: OCEAN.deepNavy,
        }}
      >
        {children}
        {/* Subtle punch-hole camera dot */}
        <div
          style={{
            position: "absolute",
            top: Math.max(6, Math.round(height * 0.012)),
            left: "50%",
            transform: "translateX(-50%)",
            width: Math.max(8, Math.round(width * 0.036)),
            height: Math.max(8, Math.round(width * 0.036)),
            borderRadius: "50%",
            backgroundColor: "#06080B",
            boxShadow: "inset 0 0 2px rgba(255,255,255,0.22)",
          }}
        />
      </div>
    </div>
  );
};
