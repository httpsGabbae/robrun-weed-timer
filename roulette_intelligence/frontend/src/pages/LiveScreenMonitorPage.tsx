import React, { useState } from "react";
import {
  AlertTriangle,
  Camera,
  CheckCircle2,
  FlaskConical,
  Play,
  RotateCcw,
  Save,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
} from "lucide-react";
import { RobRunRegionKey } from "../types/rouletteDomainTypes";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import {
  classifyRouletteNumber,
  formatTimestampCompact,
  getConfidenceToneClasses,
  ROBRUN_REGION_DEFINITIONS,
} from "../utils/rouletteNumberClassification";
import { InteractiveRegionCalibrator } from "../components/InteractiveRegionCalibrator";
import { InteractiveTableQuadCalibrator } from "../components/InteractiveTableQuadCalibrator";
import { RouletteNumberBadge } from "../components/RouletteNumberBadge";
import { RouletteNumberSelectorKeypad } from "../components/RouletteNumberSelectorKeypad";
import { buildScreenshotImageUrl } from "../services/rouletteIntelligenceApiClient";

export const LiveScreenMonitorPage: React.FC = () => {
  const {
    activeProfile,
    activeSession,
    mediaStream,
    isMonitoring,
    screenShareError,
    captureConfig,
    updateCaptureConfig,
    draftRegions,
    setDraftRegionBox,
    draftDetectionMode,
    setDraftDetectionMode,
    draftTableQuad,
    setDraftTableQuad,
    draftZeroColumnRatio,
    saveDraftCalibrationToProfile,
    setLiveVideoDimensions,
    autoRecalledLayoutNotice,
    templateBankSummary,
    croppedPreviewDataUrl,
    latestRecognition,
    lastActionableRecognition,
    recentDetectedSpins,
    pendingConfirmations,
    eventLog,
    clearEventLog,
    skippedUnchangedFrameCount,
    sentFrameCount,
    startScreenMonitoring,
    stopScreenMonitoring,
    testRecognitionOnCurrentCrop,
    forceCaptureSpin,
    confirmPendingOrLatestResult,
    correctPendingOrLatestResult,
    resetLiveDetectorState,
  } = useLiveMonitoring();

  const [selectedRegionKey, setSelectedRegionKey] = useState<RobRunRegionKey>("winning_number");
  const [selectedCorrectionNumber, setSelectedCorrectionNumber] = useState<string>("");
  const [showCorrectionKeypad, setShowCorrectionKeypad] = useState<boolean>(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [isBusyAction, setIsBusyAction] = useState<boolean>(false);

  const isSecureLocalContext =
    typeof window !== "undefined" &&
    (window.isSecureContext ||
      window.location.hostname === "localhost" ||
      window.location.hostname === "127.0.0.1");

  const unconfirmedRecentSpin = recentDetectedSpins.find(
    (spin) => spin.verification_status !== "user_confirmed"
  );
  const displayedRecognition =
    latestRecognition?.detected_number
      ? latestRecognition
      : lastActionableRecognition ?? latestRecognition;
  const confirmableNumber =
    pendingConfirmations[0]?.detectedNumber ??
    latestRecognition?.detected_number ??
    lastActionableRecognition?.detected_number ??
    unconfirmedRecentSpin?.winning_number ??
    null;

  const confidenceValue = displayedRecognition?.confidence ?? 0;
  const confidenceTone = getConfidenceToneClasses(confidenceValue);
  const latestProps = displayedRecognition?.detected_number
    ? classifyRouletteNumber(displayedRecognition.detected_number)
    : null;

  const totalVariantSlots = activeProfile?.roulette_variant === "american" ? 38 : 37;
  const learnedTemplateCount = templateBankSummary?.total_templates ?? 0;
  const coveredNumbersCount = templateBankSummary?.covered_count ?? 0;

  const isDollyMode = draftDetectionMode === "dolly_marker";
  const isDollyCurrentlyDetected =
    isDollyMode &&
    Boolean(latestRecognition?.dolly_found) &&
    Boolean(latestRecognition?.detected_number);
  const detectedDollyScreenshotUrl =
    isDollyMode && latestRecognition?.dolly_found
      ? buildScreenshotImageUrl(latestRecognition.screenshot_path)
      : null;
  const activeCropPreviewSrc = detectedDollyScreenshotUrl ?? croppedPreviewDataUrl;

  const handleSaveCalibration = async () => {
    setIsBusyAction(true);
    setStatusMessage(null);
    try {
      await saveDraftCalibrationToProfile();
      setStatusMessage(
        "Calibration coordinates saved and screen layout remembered for future share-screen sessions."
      );
    } catch (error) {
      setStatusMessage(
        error instanceof Error ? error.message : "Failed to save calibration."
      );
    } finally {
      setIsBusyAction(false);
    }
  };

  const handleTestRecognition = async () => {
    setIsBusyAction(true);
    setStatusMessage(null);
    try {
      await testRecognitionOnCurrentCrop();
    } finally {
      setIsBusyAction(false);
    }
  };

  const handleForceCapture = async () => {
    setIsBusyAction(true);
    setStatusMessage(null);
    try {
      await forceCaptureSpin();
    } finally {
      setIsBusyAction(false);
    }
  };

  const handleConfirmLatest = async () => {
    setIsBusyAction(true);
    setStatusMessage(null);
    try {
      await confirmPendingOrLatestResult();
      setStatusMessage("Result confirmed and recorded into verified dataset.");
    } catch (error) {
      setStatusMessage(error instanceof Error ? error.message : "Confirmation failed.");
    } finally {
      setIsBusyAction(false);
    }
  };

  const handleSubmitCorrection = async () => {
    if (!selectedCorrectionNumber) return;
    setIsBusyAction(true);
    setStatusMessage(null);
    try {
      await correctPendingOrLatestResult(selectedCorrectionNumber);
      setStatusMessage(`Result corrected to ${selectedCorrectionNumber} and saved.`);
      setSelectedCorrectionNumber("");
      setShowCorrectionKeypad(false);
    } catch (error) {
      setStatusMessage(error instanceof Error ? error.message : "Correction failed.");
    } finally {
      setIsBusyAction(false);
    }
  };

  return (
    <div className="space-y-4">
      {/* Control Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#263040] bg-[#131820] px-4 py-3">
        <div className="flex flex-wrap items-center gap-3">
          <div>
            <h2 className="text-base font-semibold text-[#E6ECF5]">Live Screen Monitor</h2>
            <p className="text-[11px] text-[#8B98AB]">
              Video-only browser screen capture (<span className="tabular-nums-mono">audio: false</span>)
              · Crops calibrated region locally before OCR
            </p>
          </div>

          <span
            className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wide ${
              isMonitoring
                ? "border-[#16A34A]/50 bg-[#16A34A]/15 text-[#16A34A]"
                : "border-[#263040] bg-[#1A212C] text-[#8B98AB]"
            }`}
          >
            <span
              className={`h-2 w-2 rounded-full ${isMonitoring ? "bg-[#16A34A]" : "bg-[#4B5563]"}`}
            />
            {isMonitoring ? "LIVE SHARING" : "NOT SHARING"}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <label className="flex items-center gap-1.5 text-xs text-[#8B98AB]">
            <span>FPS</span>
            <select
              value={captureConfig.fps}
              onChange={(event) => updateCaptureConfig({ fps: Number(event.target.value) })}
              className="rounded border border-[#263040] bg-[#0A0D12] px-2 py-1 text-xs tabular-nums-mono text-[#E6ECF5]"
            >
              <option value={0.5}>0.5 FPS</option>
              <option value={1}>1.0 FPS</option>
              <option value={1.5}>1.5 FPS</option>
              <option value={2}>2.0 FPS</option>
              <option value={2.5}>2.5 FPS</option>
              <option value={3}>3.0 FPS</option>
              <option value={4}>4.0 FPS</option>
              <option value={5}>5.0 FPS</option>
            </select>
          </label>

          {!isMonitoring ? (
            <button
              type="button"
              onClick={startScreenMonitoring}
              className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-4 py-1.5 text-xs font-semibold text-white hover:brightness-110"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              Start Monitoring
            </button>
          ) : (
            <button
              type="button"
              onClick={() => stopScreenMonitoring("Clicked Stop Monitoring")}
              className="inline-flex items-center gap-1.5 rounded bg-[#EF4444] px-4 py-1.5 text-xs font-semibold text-white hover:brightness-110"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              Stop Monitoring
            </button>
          )}
        </div>
      </div>

      {!isSecureLocalContext && (
        <div className="flex items-center gap-2 rounded border border-[#D97706]/50 bg-[#D97706]/10 px-4 py-2.5 text-xs text-[#D97706]">
          <ShieldAlert className="h-4 w-4 shrink-0" />
          <span>
            Browser screen sharing requires a secure context. Open this dashboard at{" "}
            <strong className="tabular-nums-mono">http://127.0.0.1:5173</strong> or{" "}
            <strong className="tabular-nums-mono">http://localhost:5173</strong>.
          </span>
        </div>
      )}

      {screenShareError && (
        <div className="flex items-center gap-2 rounded border border-[#EF4444]/50 bg-[#EF4444]/10 px-4 py-2.5 text-xs text-[#EF4444]">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{screenShareError}</span>
        </div>
      )}

      {(!activeProfile || !activeSession) && (
        <div className="rounded border border-[#D97706]/50 bg-[#D97706]/10 px-4 py-2.5 text-xs text-[#D97706]">
          Select or create an active Game Profile and Session in the top bar before capturing live spins.
        </div>
      )}

      {statusMessage && (
        <div className="rounded border border-[#263040] bg-[#1A212C] px-4 py-2 text-xs text-[#E6ECF5]">
          {statusMessage}
        </div>
      )}

      {/* Continuous Template Bank Status Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-[#16A34A]/30 bg-[#131820] px-4 py-2.5 text-xs">
        <div className="flex flex-wrap items-center gap-2">
          <span className="inline-flex items-center gap-1.5 rounded border border-[#16A34A]/50 bg-[#16A34A]/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#16A34A]">
            <Sparkles className="h-3 w-3" />
            Continuous Template Bank
          </span>
          <span className="tabular-nums-mono text-[#E6ECF5]">
            <strong>{learnedTemplateCount}</strong> learned{" "}
            {learnedTemplateCount === 1 ? "template" : "templates"} across{" "}
            <strong>
              {coveredNumbersCount}/{totalVariantSlots}
            </strong>{" "}
            numbers
          </span>
          <span className="text-[#8B98AB]">· Auto-updates on every verified spin</span>
        </div>
        <span className="text-[11px] text-[#8B98AB]">
          Every confirmed or corrected spin immediately improves recognition for future share screens.
        </span>
      </div>

      {/* 3-Column Industrial Console */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* LEFT COLUMN (5 cols): Live Video Preview + Interactive Calibrator + Crop Preview */}
        <div className="xl:col-span-5 space-y-4">
          <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3">
            {/* Detection Mode Segmented Toggle */}
            <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263040] pb-2.5">
              <div
                role="tablist"
                aria-label="Detection Mode"
                className="inline-flex rounded-md border border-[#263040] bg-[#0A0D12] p-0.5"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={isDollyMode}
                  onClick={() => setDraftDetectionMode("dolly_marker")}
                  className={`rounded px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    isDollyMode
                      ? "bg-[#F5C542] text-[#0A0D12]"
                      : "text-[#8B98AB] hover:text-[#E6ECF5]"
                  }`}
                >
                  Golden Dolly (ROB RUN Table)
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={!isDollyMode}
                  onClick={() => setDraftDetectionMode("ocr_badge")}
                  className={`rounded px-2.5 py-1 text-[11px] font-semibold transition-colors ${
                    !isDollyMode
                      ? "bg-[#16A34A] text-white"
                      : "text-[#8B98AB] hover:text-[#E6ECF5]"
                  }`}
                >
                  Number Popup (OCR)
                </button>
              </div>

              {isDollyMode && (
                <span
                  className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-[11px] font-bold uppercase tracking-wide tabular-nums-mono ${
                    isDollyCurrentlyDetected
                      ? "border-[#16A34A]/50 bg-[#16A34A]/15 text-[#16A34A]"
                      : "border-[#263040] bg-[#1A212C] text-[#8B98AB]"
                  }`}
                >
                  <span
                    className={`h-2 w-2 rounded-full ${
                      isDollyCurrentlyDetected ? "bg-[#16A34A]" : "bg-[#4B5563]"
                    }`}
                  />
                  {isDollyCurrentlyDetected
                    ? `DOLLY ON #${latestRecognition?.detected_number}`
                    : "WAITING FOR DOLLY"}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                  {isDollyMode
                    ? "Screen Preview & 4-Corner Table Calibration"
                    : "Screen Preview & Region Calibration"}
                </h3>
                {autoRecalledLayoutNotice && (
                  <span className="inline-flex items-center gap-1 rounded border border-[#16A34A]/50 bg-[#16A34A]/15 px-2 py-0.5 text-[10px] font-semibold tabular-nums-mono text-[#16A34A]">
                    <CheckCircle2 className="h-3 w-3" />
                    Auto-recalled layout for {autoRecalledLayoutNotice.streamWidth}×
                    {autoRecalledLayoutNotice.streamHeight}
                    {autoRecalledLayoutNotice.matchType === "aspect_ratio"
                      ? ` (${autoRecalledLayoutNotice.matchedWidth}×${autoRecalledLayoutNotice.matchedHeight} ratio)`
                      : ""}
                  </span>
                )}
              </div>
              {!isDollyMode && (
                <select
                  value={selectedRegionKey}
                  onChange={(event) => setSelectedRegionKey(event.target.value as RobRunRegionKey)}
                  className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1 text-xs text-[#E6ECF5]"
                >
                  {ROBRUN_REGION_DEFINITIONS.map((region) => (
                    <option key={region.key} value={region.key}>
                      Calibrate: {region.label}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {isDollyMode ? (
              <InteractiveTableQuadCalibrator
                mediaStream={mediaStream}
                tableQuad={draftTableQuad}
                onChangeQuad={setDraftTableQuad}
                detectedDollyBox={
                  isDollyCurrentlyDetected ? latestRecognition?.dolly_bbox_normalized ?? null : null
                }
                detectedNumber={
                  isDollyCurrentlyDetected ? latestRecognition?.detected_number ?? null : null
                }
                zeroColumnRatio={draftZeroColumnRatio}
                onVideoDimensionsChange={setLiveVideoDimensions}
                calibratedWidth={activeProfile?.screen_width}
                calibratedHeight={activeProfile?.screen_height}
              />
            ) : (
              <InteractiveRegionCalibrator
                mediaStream={mediaStream}
                regions={draftRegions}
                activeRegionKey={selectedRegionKey}
                onChangeRegion={setDraftRegionBox}
                onVideoDimensionsChange={setLiveVideoDimensions}
                calibratedWidth={activeProfile?.screen_width}
                calibratedHeight={activeProfile?.screen_height}
              />
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="rounded border border-[#263040] bg-[#0A0D12] p-2.5">
                <div className="mb-1.5 flex items-center justify-between text-[10px] uppercase tracking-wider text-[#8B98AB]">
                  <span>
                    {isDollyMode
                      ? detectedDollyScreenshotUrl
                        ? "Detected Dolly Crop Preview"
                        : "Cropped Table Preview"
                      : "Cropped Winning Region"}
                  </span>
                  <span className="tabular-nums-mono">
                    Sent {sentFrameCount} · Skipped {skippedUnchangedFrameCount}
                  </span>
                </div>
                {activeCropPreviewSrc ? (
                  <img
                    src={activeCropPreviewSrc}
                    alt={
                      isDollyMode
                        ? "Detected golden dolly or cropped roulette table preview"
                        : "Live cropped winning number region"
                    }
                    className="h-24 w-full rounded border border-[#263040] object-contain bg-black"
                  />
                ) : (
                  <div className="flex h-24 items-center justify-center rounded border border-dashed border-[#263040] text-[11px] text-[#8B98AB]">
                    {isDollyMode ? "Awaiting live table crop" : "Awaiting live frame crop"}
                  </div>
                )}
              </div>

              <div className="flex flex-col justify-between gap-2">
                <button
                  type="button"
                  disabled={isBusyAction || !isMonitoring}
                  onClick={handleTestRecognition}
                  className="inline-flex items-center justify-center gap-1.5 rounded border border-[#263040] bg-[#1A212C] px-3 py-2 text-xs font-medium text-[#E6ECF5] hover:bg-[#263040] disabled:opacity-40"
                >
                  <FlaskConical className="h-3.5 w-3.5" />
                  Test Recognition
                </button>
                <button
                  type="button"
                  disabled={isBusyAction || !activeProfile}
                  onClick={handleSaveCalibration}
                  className="inline-flex items-center justify-center gap-1.5 rounded border border-[#16A34A]/50 bg-[#16A34A]/15 px-3 py-2 text-xs font-semibold text-[#16A34A] hover:bg-[#16A34A]/25 disabled:opacity-40"
                >
                  <Save className="h-3.5 w-3.5" />
                  Save Calibration
                </button>
                <button
                  type="button"
                  disabled={isBusyAction || !isMonitoring}
                  onClick={handleForceCapture}
                  className="inline-flex items-center justify-center gap-1.5 rounded border border-[#D97706]/50 bg-[#D97706]/15 px-3 py-2 text-xs font-semibold text-[#D97706] hover:bg-[#D97706]/25 disabled:opacity-40"
                >
                  <Camera className="h-3.5 w-3.5" />
                  Force Capture / New Spin
                </button>
              </div>
            </div>
          </div>
        </div>

        {/* CENTER COLUMN (4 cols): Latest Detection, Confidence, State Machine, ROB RUN HUD, Confirm/Correct */}
        <div className="xl:col-span-4 space-y-4">
          <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-4">
            <div className="flex items-center justify-between border-b border-[#263040] pb-2.5">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                Live Recognition Engine
              </h3>
              <button
                type="button"
                onClick={resetLiveDetectorState}
                className="inline-flex items-center gap-1 rounded border border-[#263040] bg-[#1A212C] px-2 py-1 text-[11px] text-[#8B98AB] hover:text-white"
                title="Reset spin lifecycle state machine"
              >
                <RotateCcw className="h-3 w-3" />
                Reset State
              </button>
            </div>

            {/* State Machine Badges */}
            <div className="grid grid-cols-2 gap-2 text-[11px]">
              <div className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-2">
                <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">
                  Detector State (8-State)
                </div>
                <div className="mt-0.5 font-semibold tabular-nums-mono text-[#E6ECF5]">
                  {latestRecognition?.detector_state ?? "IDLE"}
                </div>
              </div>
              <div className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-2">
                <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">
                  ROB RUN Lifecycle
                </div>
                <div className="mt-0.5 font-semibold tabular-nums-mono text-[#E6ECF5]">
                  {latestRecognition?.robrun_phase ??
                    latestRecognition?.table_metadata?.betting_phase ??
                    "IDLE"}
                </div>
              </div>
            </div>

            {/* Detected Number & Confidence */}
            <div className="flex items-center gap-4 rounded border border-[#263040] bg-[#0A0D12] p-4">
              {displayedRecognition?.detected_number ? (
                <RouletteNumberBadge winningNumber={displayedRecognition.detected_number} size="xl" />
              ) : (
                <div className="flex h-20 w-20 items-center justify-center rounded border border-dashed border-[#263040] text-2xl font-bold tabular-nums-mono text-[#4B5563]">
                  —
                </div>
              )}

              <div className="flex-1 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] uppercase tracking-wider text-[#8B98AB]">
                    {latestRecognition?.detected_number ? "Confidence" : displayedRecognition?.detected_number ? "Last Detected" : "Confidence"}
                  </span>
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold tabular-nums-mono ${confidenceTone.badgeClass}`}
                  >
                    {confidenceValue.toFixed(1)}% · {confidenceTone.label}
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded bg-[#1A212C]">
                  <div
                    className={`h-full transition-all ${confidenceTone.barClass}`}
                    style={{ width: `${Math.min(100, Math.max(0, confidenceValue))}%` }}
                  />
                </div>
                <div className="flex items-center justify-between text-[11px] text-[#8B98AB]">
                  <span className="tabular-nums-mono">
                    {displayedRecognition?.recognition_method ?? "idle"}
                  </span>
                  <span className="tabular-nums-mono">
                    {displayedRecognition
                      ? `${displayedRecognition.processing_time_ms.toFixed(1)} ms`
                      : "0.0 ms"}
                  </span>
                </div>
                {latestProps && (
                  <div className="text-[11px] text-[#8B98AB]">
                    {latestProps.color.toUpperCase()} · {latestProps.parity} · {latestProps.range}
                  </div>
                )}
              </div>
            </div>

            {latestRecognition?.warnings && latestRecognition.warnings.length > 0 && (
              <div className="rounded border border-[#D97706]/40 bg-[#D97706]/10 px-3 py-2 text-[11px] text-[#D97706]">
                {latestRecognition.warnings.join(" · ")}
              </div>
            )}

            {/* ROB RUN Live HUD Telemetry */}
            <div className="rounded border border-[#263040] bg-[#1A212C]/50 p-3">
              <div className="mb-2 text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
                ROB RUN Table HUD Telemetry
              </div>
              <div className="grid grid-cols-3 gap-2 text-center">
                <div className="rounded border border-[#263040] bg-[#0A0D12] py-2">
                  <div className="text-[10px] text-[#8B98AB]">Countdown</div>
                  <div className="mt-0.5 text-sm font-bold tabular-nums-mono text-[#E6ECF5]">
                    {latestRecognition?.table_metadata?.countdown_seconds !== undefined &&
                    latestRecognition?.table_metadata?.countdown_seconds !== null
                      ? `${latestRecognition.table_metadata.countdown_seconds}s`
                      : "—"}
                  </div>
                </div>
                <div className="rounded border border-[#263040] bg-[#0A0D12] py-2">
                  <div className="text-[10px] text-[#8B98AB]">Total Bet</div>
                  <div className="mt-0.5 text-sm font-bold tabular-nums-mono text-[#E6ECF5]">
                    {latestRecognition?.table_metadata?.total_bet_amount !== undefined &&
                    latestRecognition?.table_metadata?.total_bet_amount !== null
                      ? latestRecognition.table_metadata.total_bet_amount.toLocaleString()
                      : "—"}
                  </div>
                </div>
                <div className="rounded border border-[#263040] bg-[#0A0D12] py-2">
                  <div className="text-[10px] text-[#8B98AB]">Detected Chips</div>
                  <div className="mt-0.5 text-sm font-bold tabular-nums-mono text-[#E6ECF5]">
                    {latestRecognition?.table_metadata?.detected_chips_count ?? 0}
                  </div>
                </div>
              </div>
            </div>

            {/* One-Click Confirm & Inline Correction Keypad */}
            <div className="space-y-3 border-t border-[#263040] pt-3">
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  disabled={isBusyAction || !confirmableNumber}
                  onClick={handleConfirmLatest}
                  className="inline-flex items-center justify-center gap-1.5 rounded bg-[#16A34A] px-3 py-2 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-40"
                >
                  <CheckCircle2 className="h-4 w-4" />
                  {confirmableNumber ? `Confirm #${confirmableNumber}` : "Confirm Result"}
                </button>
                <button
                  type="button"
                  onClick={() => setShowCorrectionKeypad((prev) => !prev)}
                  className="rounded border border-[#D97706]/50 bg-[#D97706]/15 px-3 py-2 text-xs font-semibold text-[#D97706] hover:bg-[#D97706]/25"
                >
                  {showCorrectionKeypad ? "Hide Keypad" : "Correct Number"}
                </button>
              </div>

              {showCorrectionKeypad && (
                <div className="rounded border border-[#263040] bg-[#0A0D12] p-3 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-[11px] font-semibold uppercase tracking-wider text-[#8B98AB]">
                      Select Actual Winning Number
                    </span>
                    {selectedCorrectionNumber && (
                      <button
                        type="button"
                        disabled={isBusyAction}
                        onClick={handleSubmitCorrection}
                        className="rounded bg-[#16A34A] px-3 py-1 text-xs font-semibold text-white hover:brightness-110"
                      >
                        Apply #{selectedCorrectionNumber}
                      </button>
                    )}
                  </div>
                  <RouletteNumberSelectorKeypad
                    variant={activeProfile?.roulette_variant ?? "european"}
                    customNumbers={activeProfile?.recognition_settings?.custom_numbers}
                    selectedNumber={selectedCorrectionNumber}
                    onSelectNumber={setSelectedCorrectionNumber}
                    compact
                  />
                </div>
              )}
            </div>
          </div>
        </div>

        {/* RIGHT COLUMN (3 cols): Pending Confirmations + Recent Results + Live Event Log */}
        <div className="xl:col-span-3 space-y-4">
          <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                Pending Confirmations
              </h3>
              <span className="rounded bg-[#D97706]/20 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums-mono text-[#D97706]">
                {pendingConfirmations.length}
              </span>
            </div>

            {pendingConfirmations.length > 0 ? (
              <div className="max-h-40 space-y-2 overflow-y-auto">
                {pendingConfirmations.map((item) => (
                  <div
                    key={item.id}
                    className="flex items-center justify-between rounded border border-[#D97706]/40 bg-[#D97706]/10 px-2.5 py-2"
                  >
                    <div className="flex items-center gap-2">
                      <RouletteNumberBadge winningNumber={item.detectedNumber} size="sm" />
                      <div className="text-[11px]">
                        <div className="font-semibold tabular-nums-mono text-[#E6ECF5]">
                          {item.confidence.toFixed(1)}%
                        </div>
                        <div className="text-[10px] text-[#8B98AB]">
                          {formatTimestampCompact(item.timestamp)}
                        </div>
                      </div>
                    </div>
                    <button
                      type="button"
                      onClick={() => confirmPendingOrLatestResult(item)}
                      className="rounded bg-[#16A34A] px-2 py-1 text-[10px] font-semibold text-white hover:brightness-110"
                    >
                      Confirm
                    </button>
                  </div>
                ))}
              </div>
            ) : (
              <p className="text-xs text-[#8B98AB]">No detections waiting for manual confirmation.</p>
            )}
          </div>

          <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-2.5">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Recent Session Results
            </h3>
            {recentDetectedSpins.length > 0 ? (
              <div className="flex flex-wrap gap-1.5">
                {recentDetectedSpins.slice(0, 15).map((spin) => (
                  <RouletteNumberBadge
                    key={spin.id}
                    winningNumber={spin.winning_number}
                    size="sm"
                  />
                ))}
              </div>
            ) : (
              <p className="text-xs text-[#8B98AB]">No spins recorded in active session yet.</p>
            )}
          </div>

          <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-2.5">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                Recognition Event Log
              </h3>
              <button
                type="button"
                onClick={clearEventLog}
                className="inline-flex items-center gap-1 text-[11px] text-[#8B98AB] hover:text-white"
              >
                <Trash2 className="h-3 w-3" />
                Clear
              </button>
            </div>
            <div className="h-64 overflow-y-auto rounded border border-[#263040] bg-[#0A0D12] p-2 space-y-1.5 font-mono text-[11px]">
              {eventLog.length === 0 ? (
                <div className="py-10 text-center text-[#8B98AB]">
                  Waiting for monitoring or WebSocket events...
                </div>
              ) : (
                eventLog.map((entry) => {
                  const toneColor =
                    entry.level === "error"
                      ? "text-[#EF4444]"
                      : entry.level === "warning"
                      ? "text-[#D97706]"
                      : entry.level === "success"
                      ? "text-[#16A34A]"
                      : "text-[#8B98AB]";
                  return (
                    <div
                      key={entry.id}
                      className="border-b border-[#263040]/50 pb-1 last:border-none"
                    >
                      <div className="flex items-center justify-between text-[10px] text-[#8B98AB]">
                        <span className={toneColor}>[{entry.eventType}]</span>
                        <span>{formatTimestampCompact(entry.timestamp)}</span>
                      </div>
                      <div className="text-[#E6ECF5] break-words">{entry.message}</div>
                    </div>
                  );
                })
              )}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
