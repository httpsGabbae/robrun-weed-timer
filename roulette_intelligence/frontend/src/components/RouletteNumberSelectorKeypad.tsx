import React from "react";
import { RouletteVariantType } from "../types/rouletteDomainTypes";
import { classifyRouletteNumber, listNumbersForVariant } from "../utils/rouletteNumberClassification";

interface RouletteNumberSelectorKeypadProps {
  variant: RouletteVariantType;
  customNumbers?: string[];
  selectedNumber?: string | null;
  onSelectNumber: (selectedNumber: string) => void;
  disabled?: boolean;
  compact?: boolean;
}

export const RouletteNumberSelectorKeypad: React.FC<RouletteNumberSelectorKeypadProps> = ({
  variant,
  customNumbers,
  selectedNumber,
  onSelectNumber,
  disabled = false,
  compact = false,
}) => {
  const availableNumbers = listNumbersForVariant(variant, customNumbers);
  const zeroNumbers = availableNumbers.filter((item) => item === "0" || item === "00");
  const mainNumbers = availableNumbers.filter((item) => item !== "0" && item !== "00");

  return (
    <div className="space-y-2">
      {zeroNumbers.length > 0 && (
        <div className={`grid gap-1.5 ${zeroNumbers.length === 2 ? "grid-cols-2" : "grid-cols-1"}`}>
          {zeroNumbers.map((zeroValue) => {
            const isSelected = selectedNumber === zeroValue;
            return (
              <button
                key={zeroValue}
                type="button"
                disabled={disabled}
                onClick={() => onSelectNumber(zeroValue)}
                className={`rounded border font-bold tabular-nums-mono transition-colors ${
                  compact ? "py-1 text-xs" : "py-1.5 text-sm"
                } bg-[#15803D] text-white border-[#15803D] hover:brightness-110 disabled:opacity-50 ${
                  isSelected ? "ring-2 ring-white ring-offset-1 ring-offset-[#131820]" : ""
                }`}
              >
                {zeroValue}
              </button>
            );
          })}
        </div>
      )}

      <div className={`grid gap-1 ${compact ? "grid-cols-9" : "grid-cols-6 sm:grid-cols-9"}`}>
        {mainNumbers.map((numberString) => {
          const info = classifyRouletteNumber(numberString);
          const isSelected = selectedNumber === numberString;
          const baseColorClass =
            info.color === "red"
              ? "bg-[#DC2626] text-white border-[#DC2626]"
              : info.color === "black"
              ? "bg-[#181C22] text-white border-[#4B5563]"
              : "bg-[#15803D] text-white border-[#15803D]";

          return (
            <button
              key={numberString}
              type="button"
              disabled={disabled}
              onClick={() => onSelectNumber(numberString)}
              className={`rounded border font-semibold tabular-nums-mono transition-all ${
                compact ? "py-1 text-xs" : "py-1.5 text-sm"
              } ${baseColorClass} hover:brightness-125 disabled:opacity-50 ${
                isSelected ? "ring-2 ring-white ring-offset-1 ring-offset-[#131820]" : ""
              }`}
            >
              {numberString}
            </button>
          );
        })}
      </div>
    </div>
  );
};
