import React from "react";

export type BadgeTone = "hit" | "warn" | "neutral" | "info" | "danger";

const TONE_CLASS: Record<BadgeTone, string> = {
  hit: "badge badge-hit",
  warn: "badge badge-warn",
  neutral: "badge badge-neutral",
  info: "badge badge-info",
  danger: "badge badge-danger",
};

/** Small status chip; text color and background come from tokens.css. */
export function Badge({
  tone,
  children,
}: {
  tone: BadgeTone;
  children: React.ReactNode;
}) {
  return <span className={TONE_CLASS[tone]}>{children}</span>;
}
