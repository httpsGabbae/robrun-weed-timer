import React, { useState } from "react";
import { AlertTriangle, Check, Trash2, X } from "lucide-react";
import { RouletteSpinRecord, RouletteVariantType } from "../types/rouletteDomainTypes";
import { buildScreenshotImageUrl } from "../services/rouletteIntelligenceApiClient";
import { classifyRouletteNumber, formatTimestampCompact } from "../utils/rouletteNumberClassification";
import { RouletteNumberBadge } from "./RouletteNumberBadge";
import { RouletteNumberSelectorKeypad } from "./RouletteNumberSelectorKeypad";

interface SpinInspectionModalProps {
  spin: RouletteSpinRecord | null;
  variant: RouletteVariantType;
  customNumbers?: string[];
  onClose: () => void;
  onCorrectSpin: (spinId: number, newNumber: string) => Promise<void>;
  onDeleteSpin: (spinId: number) => Promise<void>;
}

export const SpinInspectionModal: React.FC<SpinInspectionModalProps> = ({
  spin,
  variant,
  customNumbers,
  onClose,
  onCorrectSpin,
  onDeleteSpin,
}) => {
  const [selectedReplacementNumber, setSelectedReplacementNumber] = useState<string>("");
  const [isConfirmingDelete, setIsConfirmingDelete] = useState<boolean>(false);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [actionError, setActionError] = useState<string | null>(null);

  if (!spin) return null;

  const screenshotUrl = buildScreenshotImageUrl(spin.screenshot_path);
  const numberInfo = classifyRouletteNumber(spin.winning_number);

  const handleSaveCorrection = async () => {
    if (!selectedReplacementNumber || selectedReplacementNumber === spin.winning_number) return;
    setIsSubmitting(true);
    setActionError(null);
    try {
      await onCorrectSpin(spin.id, selectedReplacementNumber);
      setSelectedReplacementNumber("");
      onClose();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Failed to update spin.");
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleConfirmDelete = async () => {
    setIsSubmitting(true);
    setActionError(null);
    try {
      await onDeleteSpin(spin.id);
      onClose();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Failed to delete spin.");
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
      <div className="w-full max-w-2xl rounded-lg border border-[#263040] bg-[#131820] shadow-2xl">
        <div className="flex items-center justify-between border-b border-[#263040] px-5 py-3.5">
          <div className="flex items-center gap-3">
            <RouletteNumberBadge winningNumber={spin.winning_number} size="md" />
            <div>
              <h3 className="text-sm font-semibold text-[#E6ECF5]">
                Spin #{spin.sequence_number} Inspection
              </h3>
              <p className="text-xs text-[#8B98AB] tabular-nums-mono">
                ID {spin.id} · Session #{spin.session_id} · {formatTimestampCompact(spin.detected_at)}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1.5 text-[#8B98AB] hover:bg-[#1A212C] hover:text-white"
            aria-label="Close spin inspection modal"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="max-h-[78vh] overflow-y-auto p-5 space-y-5">
          {actionError && (
            <div className="rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#EF4444]">
              {actionError}
            </div>
          )}

          <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
            <div className="rounded border border-[#263040] bg-[#0A0D12] p-3">
              <div className="mb-2 text-[11px] font-medium uppercase tracking-wider text-[#8B98AB]">
                Captured Screenshot
              </div>
              {screenshotUrl ? (
                <img
                  src={screenshotUrl}
                  alt={`Spin ${spin.sequence_number} screenshot`}
                  className="max-h-48 w-full rounded border border-[#263040] object-contain bg-black"
                />
              ) : (
                <div className="flex h-36 items-center justify-center rounded border border-dashed border-[#263040] text-xs text-[#8B98AB]">
                  No screenshot stored for this spin (manual entry or capture disabled)
                </div>
              )}
            </div>

            <div className="rounded border border-[#263040] bg-[#1A212C]/60 p-3 space-y-2 text-xs">
              <div className="text-[11px] font-medium uppercase tracking-wider text-[#8B98AB]">
                Classification & Metadata
              </div>
              <div className="flex justify-between">
                <span className="text-[#8B98AB]">Color</span>
                <span className="font-medium uppercase text-[#E6ECF5]">{numberInfo.color}</span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#8B98AB]">Parity / Range</span>
                <span className="font-medium text-[#E6ECF5]">
                  {numberInfo.parity} · {numberInfo.range}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#8B98AB]">Dozen / Column</span>
                <span className="font-medium text-[#E6ECF5]">
                  {numberInfo.dozen} · {numberInfo.column}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#8B98AB]">Verification</span>
                <span className="font-medium uppercase text-[#E6ECF5]">
                  {spin.verification_status.replace("_", " ")}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#8B98AB]">Confidence</span>
                <span className="tabular-nums-mono font-medium text-[#E6ECF5]">
                  {typeof spin.confidence === "number" ? `${spin.confidence.toFixed(1)}%` : "—"}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-[#8B98AB]">Method</span>
                <span className="tabular-nums-mono text-[#E6ECF5]">
                  {spin.recognition_method ?? "—"}
                </span>
              </div>
            </div>
          </div>

          <div className="rounded border border-[#263040] bg-[#1A212C]/40 p-4 space-y-3">
            <div className="flex items-center justify-between">
              <div className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                Correct Winning Number
              </div>
              {selectedReplacementNumber && (
                <button
                  type="button"
                  disabled={isSubmitting}
                  onClick={handleSaveCorrection}
                  className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-3 py-1 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-50"
                >
                  <Check className="h-3.5 w-3.5" />
                  Save as {selectedReplacementNumber}
                </button>
              )}
            </div>
            <RouletteNumberSelectorKeypad
              variant={variant}
              customNumbers={customNumbers}
              selectedNumber={selectedReplacementNumber || spin.winning_number}
              onSelectNumber={setSelectedReplacementNumber}
              disabled={isSubmitting}
              compact
            />
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t border-[#263040] pt-4">
            {!isConfirmingDelete ? (
              <button
                type="button"
                disabled={isSubmitting}
                onClick={() => setIsConfirmingDelete(true)}
                className="inline-flex items-center gap-1.5 rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-3 py-1.5 text-xs font-medium text-[#EF4444] hover:bg-[#EF4444]/20"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Delete Spin
              </button>
            ) : (
              <div className="flex items-center gap-2 rounded border border-[#EF4444]/50 bg-[#EF4444]/10 px-3 py-1.5">
                <AlertTriangle className="h-4 w-4 text-[#EF4444]" />
                <span className="text-xs text-[#E6ECF5]">Confirm permanent deletion?</span>
                <button
                  type="button"
                  disabled={isSubmitting}
                  onClick={handleConfirmDelete}
                  className="rounded bg-[#EF4444] px-2.5 py-1 text-xs font-semibold text-white hover:brightness-110"
                >
                  Yes, Delete
                </button>
                <button
                  type="button"
                  disabled={isSubmitting}
                  onClick={() => setIsConfirmingDelete(false)}
                  className="rounded border border-[#263040] bg-[#131820] px-2.5 py-1 text-xs text-[#8B98AB] hover:text-white"
                >
                  Cancel
                </button>
              </div>
            )}

            <button
              type="button"
              onClick={onClose}
              className="rounded border border-[#263040] bg-[#1A212C] px-4 py-1.5 text-xs font-medium text-[#E6ECF5] hover:bg-[#263040]"
            >
              Close
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
