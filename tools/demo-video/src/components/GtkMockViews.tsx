import React from "react";
import { Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig } from "remotion";
import { DESKTOP_H, DESKTOP_W, FONT_FAMILY, OCEAN } from "../theme";

type NavKey = "notifications" | "screen" | "photos" | "messages" | "calls" | "files";

const NAV_ITEMS: Array<{ key: NavKey; label: string; icon: React.ReactNode }> = [
  {
    key: "notifications",
    label: "Notifications",
    icon: (
      <path d="M12 22a2 2 0 0 0 2-2h-4a2 2 0 0 0 2 2Zm6-6v-5a6 6 0 0 0-5-5.91V4a1 1 0 1 0-2 0v1.09A6 6 0 0 0 6 11v5l-2 2v1h16v-1l-2-2Z" />
    ),
  },
  {
    key: "screen",
    label: "Screen",
    icon: (
      <path d="M7 2h10a2 2 0 0 1 2 2v16a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Zm0 3v13h10V5H7Zm4 14.5h2" />
    ),
  },
  {
    key: "photos",
    label: "Photos",
    icon: (
      <path d="M4 5a2 2 0 0 1 2-2h12a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V5Zm2 12 3.5-4.5 2.5 3L15.5 11 18 17H6Z" />
    ),
  },
  {
    key: "messages",
    label: "Messages",
    icon: (
      <path d="M4 4h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H8l-4 4V6a2 2 0 0 1 2-2Z" />
    ),
  },
  {
    key: "calls",
    label: "Calls",
    icon: (
      <path d="M6.6 10.8a15.1 15.1 0 0 0 6.6 6.6l2.2-2.2a1 1 0 0 1 1-.25 11.4 11.4 0 0 0 3.6.57 1 1 0 0 1 1 1V20a1 1 0 0 1-1 1A17 17 0 0 1 3 4a1 1 0 0 1 1-1h3.5a1 1 0 0 1 1 1c0 1.25.2 2.45.57 3.57a1 1 0 0 1-.25 1L6.6 10.8Z" />
    ),
  },
  {
    key: "files",
    label: "Files",
    icon: (
      <path d="M6 2h8l6 6v12a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2Zm7 1.5V9h5.5L13 3.5Z" />
    ),
  },
];

const GtkSidebarShell: React.FC<{ active: NavKey; collapsed?: boolean }> = ({
  active,
  collapsed = false,
}) => {
  const sidebarWidth = collapsed ? 64 : 255;

  return (
    <div
      style={{
        width: sidebarWidth,
        height: "100%",
        backgroundColor: OCEAN.gtkSidebarBg,
        borderRight: `1px solid ${OCEAN.gtkBorder}`,
        display: "flex",
        flexDirection: "column",
        padding: collapsed ? "14px 8px" : "14px 12px",
        boxSizing: "border-box",
        fontFamily: FONT_FAMILY,
        color: OCEAN.gtkText,
        flexShrink: 0,
      }}
    >
      {/* Header row */}
      <div
        style={{
          display: "flex",
          alignItems: "center",
          justifyContent: collapsed ? "center" : "space-between",
          marginBottom: 18,
          height: 32,
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <Img
            src={staticFile("assets/dev.phonelink.Desktop.svg")}
            style={{ width: 26, height: 26, borderRadius: 6 }}
          />
          {!collapsed && (
            <span style={{ fontSize: 16, fontWeight: 700, letterSpacing: -0.2 }}>
              PhoneLink
            </span>
          )}
        </div>
        {!collapsed && (
          <div style={{ display: "flex", gap: 12, color: OCEAN.gtkMuted, fontSize: 16 }}>
            <span>≡</span>
            <span>‹</span>
          </div>
        )}
      </div>

      {/* Expand chevron & battery when collapsed */}
      {collapsed ? (
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 14,
            marginBottom: 18,
          }}
        >
          <span style={{ fontSize: 20, color: OCEAN.gtkText }}>›</span>
          <div style={{ textAlign: "center" }}>
            <div
              style={{
                width: 11,
                height: 18,
                border: `2px solid ${OCEAN.emerald}`,
                borderRadius: 3,
                margin: "0 auto 3px",
                position: "relative",
              }}
            >
              <div
                style={{
                  position: "absolute",
                  bottom: 1,
                  left: 1,
                  right: 1,
                  height: 11,
                  backgroundColor: OCEAN.emerald,
                  borderRadius: 1,
                }}
              />
            </div>
            <span style={{ fontSize: 11, color: OCEAN.gtkText, fontWeight: 600 }}>
              84%
            </span>
          </div>
        </div>
      ) : (
        /* Expanded device status card */
        <div
          style={{
            backgroundColor: "#35353B",
            border: `1px solid ${OCEAN.gtkBorder}`,
            borderRadius: 12,
            padding: "10px 12px",
            marginBottom: 18,
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              fontSize: 12.5,
              marginBottom: 10,
            }}
          >
            <span style={{ fontWeight: 600 }}>Android Phone</span>
            <span style={{ color: OCEAN.gtkMuted }}>84%</span>
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            <div
              style={{
                width: 30,
                height: 28,
                borderRadius: 7,
                backgroundColor: "rgba(255,255,255,0.08)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: 12,
              }}
            >
              ☾
            </div>
            <div
              style={{
                flex: 1,
                height: 28,
                borderRadius: 7,
                backgroundColor: "rgba(255,255,255,0.12)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: 12,
                fontWeight: 600,
              }}
            >
              Ring
            </div>
            <div
              style={{
                width: 30,
                height: 28,
                borderRadius: 7,
                backgroundColor: "rgba(255,255,255,0.08)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                fontSize: 12,
              }}
            >
              ⧉
            </div>
          </div>
        </div>
      )}

      {/* Nav list */}
      <div style={{ display: "flex", flexDirection: "column", gap: 6, flex: 1 }}>
        {NAV_ITEMS.map((item) => {
          const isSelected = item.key === active;
          return (
            <div
              key={item.key}
              style={{
                height: collapsed ? 44 : 40,
                borderRadius: collapsed ? 10 : 8,
                padding: collapsed ? 0 : "0 12px",
                display: "flex",
                alignItems: "center",
                justifyContent: collapsed ? "center" : "space-between",
                backgroundColor: isSelected
                  ? collapsed
                    ? OCEAN.gtkAccent
                    : "rgba(53, 132, 228, 0.24)"
                  : "transparent",
                color: isSelected
                  ? collapsed
                    ? "#FFFFFF"
                    : "#78B8FF"
                  : OCEAN.gtkText,
                position: "relative",
              }}
            >
              <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                <svg
                  width="18"
                  height="18"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.9"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  {item.icon}
                </svg>
                {!collapsed && (
                  <span style={{ fontSize: 14, fontWeight: isSelected ? 600 : 500 }}>
                    {item.label}
                  </span>
                )}
              </div>
              {item.key === "notifications" && !collapsed && (
                <span
                  style={{
                    backgroundColor: OCEAN.gtkAccent,
                    color: "#FFFFFF",
                    fontSize: 11,
                    fontWeight: 700,
                    padding: "2px 8px",
                    borderRadius: 999,
                  }}
                >
                  3
                </span>
              )}
              {item.key === "notifications" && collapsed && (
                <span
                  style={{
                    position: "absolute",
                    top: 4,
                    right: 4,
                    backgroundColor: "#E6F0F8",
                    color: "#0C1219",
                    fontSize: 10,
                    fontWeight: 800,
                    width: 15,
                    height: 15,
                    borderRadius: "50%",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                  }}
                >
                  3
                </span>
              )}
            </div>
          );
        })}
      </div>

      {/* Bottom settings */}
      <div
        style={{
          padding: collapsed ? "10px 0" : "10px 10px",
          borderTop: `1px solid ${OCEAN.gtkBorder}`,
          display: "flex",
          alignItems: "center",
          justifyContent: collapsed ? "center" : "flex-start",
          gap: 10,
          color: OCEAN.gtkText,
          fontSize: 13.5,
        }}
      >
        <span>⚙</span>
        {!collapsed && <span>Device &amp; Settings</span>}
      </div>
    </div>
  );
};

export const ScreenTabFallback: React.FC = () => {
  const frame = useCurrentFrame();
  // Subtle full-bleed scroll inside zoomed mirrored phone canvas (zero blank gap)
  const scrollY = interpolate(frame, [0, 150, 300], [0, -28, -4], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  return (
    <div
      style={{
        width: DESKTOP_W,
        height: DESKTOP_H,
        display: "flex",
        backgroundColor: OCEAN.gtkWindowBg,
        fontFamily: FONT_FAMILY,
        color: OCEAN.gtkText,
      }}
    >
      <GtkSidebarShell active="screen" />

      <div style={{ flex: 1, display: "flex", flexDirection: "column" }}>
        {/* Headerbar */}
        <div
          style={{
            height: 48,
            padding: "0 18px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            borderBottom: `1px solid ${OCEAN.gtkBorder}`,
          }}
        >
          <span style={{ fontSize: 15, fontWeight: 700 }}>Screen Mirroring</span>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 6,
                padding: "4px 10px",
                borderRadius: 999,
                backgroundColor: "rgba(15, 53, 42, 0.9)",
                border: "1px solid rgba(52, 211, 153, 0.4)",
                fontSize: 11.5,
                color: "#D1FAE5",
                fontWeight: 600,
              }}
            >
              <span
                style={{
                  width: 6,
                  height: 6,
                  borderRadius: "50%",
                  backgroundColor: OCEAN.emerald,
                }}
              />
              Live · 480×1072 · H.264
            </div>
            <div
              style={{
                padding: "5px 12px",
                borderRadius: 7,
                backgroundColor: "rgba(248, 113, 113, 0.18)",
                color: "#FCA5A5",
                fontSize: 12,
                fontWeight: 600,
              }}
            >
              Stop
            </div>
          </div>
        </div>

        {/* Centered mirrored phone stage */}
        <div
          style={{
            flex: 1,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            gap: 16,
            background:
              "radial-gradient(circle at 50% 45%, #162436 0%, #17181C 68%)",
          }}
        >
          <div
            style={{
              width: 242,
              height: 520,
              borderRadius: 24,
              overflow: "hidden",
              border: "2px solid rgba(56, 189, 248, 0.28)",
              boxShadow: "0 20px 50px rgba(0,0,0,0.55)",
              position: "relative",
              backgroundColor: OCEAN.deepNavy,
            }}
          >
            <Img
              src={staticFile("assets/android-home-dark.png")}
              style={{
                width: "100%",
                height: "108%",
                objectFit: "cover",
                objectPosition: "top center",
                transform: `translateY(${scrollY}px)`,
              }}
            />
          </div>

          {/* Nav action strip */}
          <div
            style={{
              display: "flex",
              gap: 12,
              padding: "6px 14px",
              borderRadius: 999,
              backgroundColor: "rgba(47, 47, 53, 0.92)",
              border: `1px solid ${OCEAN.gtkBorder}`,
              fontSize: 12,
              color: OCEAN.gtkMuted,
              fontWeight: 600,
            }}
          >
            <span style={{ padding: "4px 10px" }}>◁ Back</span>
            <span style={{ padding: "4px 10px", color: OCEAN.gtkText }}>○ Home</span>
            <span style={{ padding: "4px 10px" }}>▢ Recents</span>
          </div>
        </div>
      </div>
    </div>
  );
};

export const FilesTabFallback: React.FC = () => {
  const frame = useCurrentFrame();
  const { fps } = useVideoConfig();

  const file1Progress = interpolate(frame, [24, 150], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });
  const file2Progress = interpolate(frame, [46, 198], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
  });

  const rows = [
    {
      name: "release-notes.pdf",
      sizeMB: 28.4,
      progress: file1Progress,
      appear: spring({ frame: frame - 10, fps, config: { damping: 18, stiffness: 160 } }),
    },
    {
      name: "architecture-diagram.png",
      sizeMB: 34.2,
      progress: file2Progress,
      appear: spring({ frame: frame - 26, fps, config: { damping: 18, stiffness: 160 } }),
    },
  ];

  return (
    <div
      style={{
        width: DESKTOP_W,
        height: DESKTOP_H,
        display: "flex",
        backgroundColor: OCEAN.gtkWindowBg,
        fontFamily: FONT_FAMILY,
        color: OCEAN.gtkText,
      }}
    >
      <GtkSidebarShell active="files" />

      <div style={{ flex: 1, display: "flex", flexDirection: "column" }}>
        <div
          style={{
            height: 48,
            padding: "0 20px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            borderBottom: `1px solid ${OCEAN.gtkBorder}`,
          }}
        >
          <span style={{ fontSize: 15, fontWeight: 700 }}>Files</span>
          <span style={{ fontSize: 13, color: OCEAN.gtkMuted }}>×</span>
        </div>

        <div style={{ padding: "28px 36px", display: "flex", flexDirection: "column", gap: 22 }}>
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <span style={{ fontSize: 22, fontWeight: 700 }}>Transfers</span>
            <div style={{ display: "flex", gap: 8 }}>
              <div
                style={{
                  padding: "7px 14px",
                  borderRadius: 8,
                  backgroundColor: OCEAN.gtkAccent,
                  fontSize: 12.5,
                  fontWeight: 700,
                }}
              >
                Send Files…
              </div>
              <div
                style={{
                  padding: "7px 14px",
                  borderRadius: 8,
                  backgroundColor: "rgba(255,255,255,0.09)",
                  fontSize: 12.5,
                  fontWeight: 600,
                }}
              >
                Open Downloads
              </div>
              <div
                style={{
                  padding: "7px 14px",
                  borderRadius: 8,
                  backgroundColor: "rgba(255,255,255,0.09)",
                  fontSize: 12.5,
                  fontWeight: 600,
                }}
              >
                Clear Finished
              </div>
            </div>
          </div>

          {/* Transfer cards */}
          <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
            {rows.map((row) => {
              const done = row.progress >= 1;
              const pct = Math.round(row.progress * 100);
              const sentMB = (row.sizeMB * row.progress).toFixed(1);
              return (
                <div
                  key={row.name}
                  style={{
                    backgroundColor: OCEAN.gtkCardBg,
                    border: `1px solid ${
                      done ? "rgba(52, 211, 153, 0.36)" : OCEAN.gtkBorder
                    }`,
                    borderRadius: 12,
                    padding: "16px 20px",
                    opacity: Math.min(1, Math.max(0, row.appear)),
                    transform: `translateY(${(1 - Math.min(1, Math.max(0, row.appear))) * 18}px)`,
                  }}
                >
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      marginBottom: 10,
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                      <div
                        style={{
                          width: 34,
                          height: 34,
                          borderRadius: 9,
                          backgroundColor: done
                            ? "rgba(52, 211, 153, 0.16)"
                            : "rgba(56, 189, 248, 0.16)",
                          color: done ? OCEAN.emerald : OCEAN.accent,
                          display: "flex",
                          alignItems: "center",
                          justifyContent: "center",
                          fontSize: 16,
                          fontWeight: 700,
                        }}
                      >
                        {done ? "✓" : "↓"}
                      </div>
                      <div>
                        <div style={{ fontSize: 14.5, fontWeight: 700 }}>{row.name}</div>
                        <div style={{ fontSize: 12, color: done ? OCEAN.emerald : OCEAN.gtkMuted }}>
                          {done
                            ? `Completed · ${row.sizeMB.toFixed(1)} MB · SHA-256 verified`
                            : `Receiving from phone · ${sentMB} / ${row.sizeMB.toFixed(1)} MB (${pct}%)`}
                        </div>
                      </div>
                    </div>

                    <div
                      style={{
                        padding: "6px 14px",
                        borderRadius: 7,
                        backgroundColor: done
                          ? "rgba(255,255,255,0.12)"
                          : "rgba(255,255,255,0.06)",
                        fontSize: 12,
                        fontWeight: 600,
                      }}
                    >
                      {done ? "Open" : "Cancel"}
                    </div>
                  </div>

                  <div
                    style={{
                      height: 6,
                      borderRadius: 999,
                      backgroundColor: "rgba(255,255,255,0.09)",
                      overflow: "hidden",
                    }}
                  >
                    <div
                      style={{
                        width: `${pct}%`,
                        height: "100%",
                        borderRadius: 999,
                        background: done
                          ? OCEAN.emerald
                          : "linear-gradient(90deg, #0284C7 0%, #22D3EE 100%)",
                      }}
                    />
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
};

interface DarkRailDesktopOverlayProps {
  hasRealAsset: boolean;
}

export const DarkRailDesktopOverlay: React.FC<DarkRailDesktopOverlayProps> = ({
  hasRealAsset,
}) => {
  if (hasRealAsset) {
    return (
      <Img
        src={staticFile("assets/desktop-rail-dark.png")}
        style={{ width: DESKTOP_W, height: DESKTOP_H, display: "block" }}
      />
    );
  }

  return (
    <div
      style={{
        width: DESKTOP_W,
        height: DESKTOP_H,
        display: "flex",
        backgroundColor: OCEAN.gtkWindowBg,
        fontFamily: FONT_FAMILY,
        color: OCEAN.gtkText,
      }}
    >
      <GtkSidebarShell active="notifications" collapsed />

      <div style={{ flex: 1, display: "flex", flexDirection: "column" }}>
        <div
          style={{
            height: 48,
            padding: "0 20px",
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            borderBottom: `1px solid ${OCEAN.gtkBorder}`,
          }}
        >
          <span style={{ fontSize: 15, fontWeight: 700 }}>Notifications</span>
          <div style={{ display: "flex", gap: 14, color: OCEAN.gtkMuted, fontSize: 14 }}>
            <span>≡</span>
            <span>×</span>
          </div>
        </div>

        {/* Now Playing + 3 Notifications matching desktop-rail-light.png layout */}
        <div
          style={{
            padding: "22px 132px 0",
            display: "flex",
            flexDirection: "column",
            gap: 16,
          }}
        >
          {/* Now Playing */}
          <div
            style={{
              backgroundColor: OCEAN.gtkCardBg,
              border: `1px solid ${OCEAN.gtkBorder}`,
              borderRadius: 12,
              padding: "14px 18px",
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
              <span style={{ fontSize: 22 }}>♪</span>
              <div>
                <div style={{ fontSize: 15, fontWeight: 700 }}>Midnight City</div>
                <div style={{ fontSize: 12.5, color: OCEAN.gtkMuted }}>M83 · Music</div>
              </div>
            </div>
            <div style={{ display: "flex", gap: 18, fontSize: 16, fontWeight: 700 }}>
              <span>⏮</span>
              <span>⏸</span>
              <span>⏭</span>
            </div>
          </div>

          {/* Section header */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              marginTop: 4,
            }}
          >
            <span style={{ fontSize: 20, fontWeight: 700 }}>Notifications</span>
            <span style={{ fontSize: 13.5, fontWeight: 600 }}>Clear All</span>
          </div>

          {/* Card 1 */}
          <div
            style={{
              backgroundColor: OCEAN.gtkCardBg,
              border: `1px solid ${OCEAN.gtkBorder}`,
              borderRadius: 12,
              padding: "14px 18px",
              display: "flex",
              flexDirection: "column",
              gap: 8,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: OCEAN.gtkMuted }}>
              <span>Messages</span>
              <span>2m ago &nbsp; ×</span>
            </div>
            <div style={{ fontSize: 14.5, fontWeight: 700 }}>Alex Rivera</div>
            <div style={{ fontSize: 13, color: "#D4DAE3" }}>
              Ready to ship PhoneLink v1.0.0? Everything is green!
            </div>
            <div style={{ display: "flex", gap: 10, marginTop: 4 }}>
              <div
                style={{
                  flex: 1,
                  height: 34,
                  borderRadius: 7,
                  backgroundColor: "rgba(255,255,255,0.08)",
                  padding: "0 12px",
                  display: "flex",
                  alignItems: "center",
                  fontSize: 13,
                  color: OCEAN.gtkMuted,
                }}
              >
                Reply
              </div>
              <div
                style={{
                  padding: "0 18px",
                  height: 34,
                  borderRadius: 7,
                  backgroundColor: OCEAN.gtkAccent,
                  display: "flex",
                  alignItems: "center",
                  fontSize: 13,
                  fontWeight: 700,
                }}
              >
                Send
              </div>
            </div>
          </div>

          {/* Card 2 */}
          <div
            style={{
              backgroundColor: OCEAN.gtkCardBg,
              border: `1px solid ${OCEAN.gtkBorder}`,
              borderRadius: 12,
              padding: "14px 18px",
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: OCEAN.gtkMuted }}>
              <span>Calendar</span>
              <span>8m ago &nbsp; ×</span>
            </div>
            <div style={{ fontSize: 14.5, fontWeight: 700 }}>Release Review</div>
            <div style={{ fontSize: 13, color: "#D4DAE3" }}>
              Starts in 15 minutes · Studio B
            </div>
          </div>

          {/* Card 3 */}
          <div
            style={{
              backgroundColor: OCEAN.gtkCardBg,
              border: `1px solid ${OCEAN.gtkBorder}`,
              borderRadius: 12,
              padding: "14px 18px",
              display: "flex",
              flexDirection: "column",
              gap: 6,
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", fontSize: 12, color: OCEAN.gtkMuted }}>
              <span>Files</span>
              <span>19m ago &nbsp; ×</span>
            </div>
            <div style={{ fontSize: 14.5, fontWeight: 700 }}>LAN Transfer Complete</div>
            <div style={{ fontSize: 13, color: "#D4DAE3" }}>
              Saved release-notes.pdf (2.4 MB) to Downloads/PhoneLink
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
