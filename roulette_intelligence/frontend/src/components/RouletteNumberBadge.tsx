import React from "react";
import { classifyRouletteNumber } from "../utils/rouletteNumberClassification";

interface RouletteNumberBadgeProps {
  winningNumber: string | null | undefined;
  size?: "sm" | "md" | "lg" | "xl";
  className?: string;
}

export const RouletteNumberBadge: React.FC<RouletteNumberBadgeProps> = ({
  winningNumber,
  size = "md",
  className = "",
}) => {
  const properties = classifyRouletteNumber(winningNumber);

  let colorClasses = "bg-[#15803D] text-white border-[#15803D]";
  if (properties.color === "red") {
    colorClasses = "bg-[#DC2626] text-white border-[#DC2626]";
  } else if (properties.color === "black") {
    colorClasses = "bg-[#181C22] text-white border-[#4B5563]";
  }

  let sizeClasses = "h-8 min-w-[2rem] px-2 text-sm";
  if (size === "sm") {
    sizeClasses = "h-6 min-w-[1.65rem] px-1.5 text-xs";
  } else if (size === "lg") {
    sizeClasses = "h-12 min-w-[3rem] px-3 text-xl";
  } else if (size === "xl") {
    sizeClasses = "h-20 min-w-[5rem] px-5 text-4xl";
  }

  return (
    <span
      className={`inline-flex items-center justify-center rounded border font-bold tabular-nums-mono tracking-tight select-none ${colorClasses} ${sizeClasses} ${className}`}
      title={`Number ${properties.number} (${properties.color.toUpperCase()})`}
    >
      {properties.number}
    </span>
  );
};
