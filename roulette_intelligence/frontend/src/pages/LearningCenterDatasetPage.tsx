import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Check, CheckCircle2, Download, ShieldAlert, Sparkles, XCircle } from "lucide-react";
import {
  LearningAccuracyMetrics,
  LearningEvaluationReport,
  LearningProgressSummary,
  LearningSampleRecord,
} from "../types/rouletteDomainTypes";
import {
  buildAuthenticatedAssetUrl,
  buildScreenshotImageUrl,
  rouletteApiClient,
} from "../services/rouletteIntelligenceApiClient";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import { formatTimestampCompact } from "../utils/rouletteNumberClassification";
import { RouletteNumberBadge } from "../components/RouletteNumberBadge";

const MILESTONE_TARGETS = [0, 25, 50, 75, 100];

export const LearningCenterDatasetPage: React.FC = () => {
  const {
    activeProfile,
    templateBankSummary,
    dataRefreshToken,
    triggerGlobalDataRefresh,
  } = useLiveMonitoring();

  const [progress, setProgress] = useState<LearningProgressSummary | null>(null);
  const [samples, setSamples] = useState<LearningSampleRecord[]>([]);
  const [accuracy, setAccuracy] = useState<LearningAccuracyMetrics | null>(null);
  const [evaluation, setEvaluation] = useState<LearningEvaluationReport | null>(null);
  const [sampleTab, setSampleTab] = useState<"unverified" | "verified" | "all">("unverified");
  const [correctionInputBySampleId, setCorrectionInputBySampleId] = useState<
    Record<number, string>
  >({});
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setErrorMessage(null);

    Promise.all([
      rouletteApiClient.getLearningProgress(activeProfile?.id),
      rouletteApiClient.listLearningSamples({ profile_id: activeProfile?.id, limit: 200 }),
      rouletteApiClient.getLearningAccuracy(activeProfile?.id),
      rouletteApiClient.getLearningEvaluation(activeProfile?.id),
    ])
      .then(([progressRes, samplesRes, accuracyRes, evalRes]) => {
        if (cancelled) return;
        setProgress(progressRes);
        setSamples(samplesRes);
        setAccuracy(accuracyRes);
        setEvaluation(evalRes);
      })
      .catch((error) => {
        if (!cancelled) {
          setErrorMessage(
            error instanceof Error ? error.message : "Failed to load learning center data."
          );
        }
      });

    return () => {
      cancelled = true;
    };
  }, [activeProfile?.id, dataRefreshToken]);

  const handleConfirmSample = async (sample: LearningSampleRecord, confirmedNumber: string) => {
    const cleanNumber = confirmedNumber.trim();
    if (!cleanNumber) return;
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await rouletteApiClient.confirmLearningSample({
        sample_id: sample.id,
        confirmed_number: cleanNumber,
      });
      setStatusMessage(
        `Sample #${sample.id} verified as "${cleanNumber}" and added to 100-spin milestone dataset.`
      );
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to verify sample.");
    }
  };

  const verifiedCount = progress?.verified_count ?? 0;
  const targetCount = progress?.target_count ?? 100;
  const progressPercent = Math.min(100, (verifiedCount / Math.max(1, targetCount)) * 100);
  const totalVariantSlots = activeProfile?.roulette_variant === "american" ? 38 : 37;
  const learnedTemplateCount = templateBankSummary?.total_templates ?? 0;
  const coveredNumbers = templateBankSummary?.covered_numbers ?? [];
  const coveredNumbersCount = templateBankSummary?.covered_count ?? coveredNumbers.length;

  const displayedSamples = samples.filter((sample) => {
    if (sampleTab === "unverified") return !sample.is_verified;
    if (sampleTab === "verified") return sample.is_verified;
    return true;
  });

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#E6ECF5]">
            Learning Center (100 Verified Spins Dataset)
          </h2>
          <p className="text-xs text-[#8B98AB]">
            Build a strictly human-verified screenshot dataset to measure true OCR accuracy and
            guide calibration or template-matching improvements.
          </p>
        </div>

        <a
          href={buildAuthenticatedAssetUrl("/api/exports/dataset.zip")}
          download
          className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110"
        >
          <Download className="h-3.5 w-3.5" />
          Export Labeled Dataset ZIP
        </a>
      </div>

      {/* Continuous Template Bank Card */}
      <div className="rounded-lg border border-[#16A34A]/35 bg-[#131820] p-4 space-y-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className="inline-flex items-center gap-1.5 rounded border border-[#16A34A]/50 bg-[#16A34A]/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#16A34A]">
              <Sparkles className="h-3 w-3" />
              Continuous Template Bank
            </span>
            <span className="text-xs tabular-nums-mono text-[#E6ECF5]">
              <strong>{learnedTemplateCount}</strong> learned{" "}
              {learnedTemplateCount === 1 ? "template" : "templates"} across{" "}
              <strong>
                {coveredNumbersCount}/{totalVariantSlots}
              </strong>{" "}
              numbers · Auto-updates on every verified spin
            </span>
          </div>
          {templateBankSummary?.last_refreshed_at && (
            <span className="text-[11px] tabular-nums-mono text-[#8B98AB]">
              Synced {formatTimestampCompact(templateBankSummary.last_refreshed_at)}
            </span>
          )}
        </div>
        <p className="text-xs text-[#8B98AB]">
          Every confirmed or corrected spin immediately updates this profile&apos;s live template
          bank so future share-screen sessions recognize matching number badges faster and more
          accurately.
        </p>
        {coveredNumbers.length > 0 && (
          <div className="flex flex-wrap items-center gap-1.5 pt-1">
            <span className="text-[10px] uppercase tracking-wider text-[#8B98AB]">
              Covered numbers:
            </span>
            {coveredNumbers.slice(0, 24).map((num) => (
              <RouletteNumberBadge key={num} winningNumber={num} size="sm" />
            ))}
            {coveredNumbers.length > 24 && (
              <span className="text-[11px] tabular-nums-mono text-[#8B98AB]">
                +{coveredNumbers.length - 24} more
              </span>
            )}
          </div>
        )}
      </div>

      {errorMessage && (
        <div className="rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-4 py-2 text-xs text-[#EF4444]">
          {errorMessage}
        </div>
      )}
      {statusMessage && (
        <div className="rounded border border-[#16A34A]/40 bg-[#16A34A]/10 px-4 py-2 text-xs text-[#16A34A]">
          {statusMessage}
        </div>
      )}

      {/* 100 Verified Spins Progress Tracker */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-5 space-y-3">
        <div className="flex flex-wrap items-end justify-between gap-2">
          <div>
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#8B98AB]">
              Verified Dataset Milestone Progress (Unverified Detections Excluded)
            </div>
            <div className="mt-1 flex items-baseline gap-2">
              <span className="text-3xl font-bold tabular-nums-mono text-[#E6ECF5]">
                {verifiedCount} / {targetCount}
              </span>
              <span className="text-xs text-[#8B98AB] tabular-nums-mono">
                ({progressPercent.toFixed(1)}% · {progress?.unverified_count ?? 0} pending review)
              </span>
            </div>
          </div>

          {progress?.split_counts && (
            <div className="flex flex-wrap gap-2 text-[11px] tabular-nums-mono">
              {Object.entries(progress.split_counts).map(([splitName, count]) => (
                <span
                  key={splitName}
                  className="rounded border border-[#263040] bg-[#1A212C] px-2 py-0.5 uppercase text-[#8B98AB]"
                >
                  {splitName}: <strong className="text-[#E6ECF5]">{count}</strong>
                </span>
              ))}
            </div>
          )}
        </div>

        <div className="h-3 w-full overflow-hidden rounded bg-[#0A0D12] border border-[#263040]">
          <div
            className="h-full bg-[#16A34A] transition-all duration-300"
            style={{ width: `${progressPercent}%` }}
          />
        </div>

        <div className="grid grid-cols-5 gap-2 text-center text-[11px] tabular-nums-mono">
          {MILESTONE_TARGETS.map((milestone) => {
            const reached = verifiedCount >= milestone;
            return (
              <div
                key={milestone}
                className={`rounded border px-2 py-1 ${
                  reached
                    ? "border-[#16A34A]/50 bg-[#16A34A]/15 text-[#16A34A] font-semibold"
                    : "border-[#263040] bg-[#0A0D12] text-[#8B98AB]"
                }`}
              >
                {milestone} Spins
              </div>
            );
          })}
        </div>
      </div>

      {/* Recognition Accuracy Dashboard KPIs */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {[
          { label: "Total Captured", value: String(accuracy?.total_samples ?? 0), tone: "text-[#E6ECF5]" },
          { label: "Verified Evaluated", value: String(accuracy?.verified_samples ?? 0), tone: "text-[#E6ECF5]" },
          { label: "Correct Reads", value: String(accuracy?.correct_samples ?? 0), tone: "text-[#16A34A]" },
          { label: "Incorrect Reads", value: String(accuracy?.incorrect_samples ?? 0), tone: "text-[#EF4444]" },
          {
            label: "Verified Accuracy",
            value:
              (accuracy?.verified_samples ?? 0) > 0
                ? `${(accuracy?.accuracy_percent ?? 0).toFixed(1)}%`
                : "—",
            tone: (accuracy?.accuracy_percent ?? 0) >= 95 ? "text-[#16A34A]" : "text-[#D97706]",
          },
          {
            label: "Avg Processing",
            value: `${(accuracy?.average_processing_time_ms ?? 0).toFixed(1)} ms`,
            tone: "text-[#E6ECF5]",
          },
        ].map((metric) => (
          <div key={metric.label} className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
              {metric.label}
            </div>
            <div className={`mt-1.5 text-lg font-bold tabular-nums-mono ${metric.tone}`}>
              {metric.value}
            </div>
          </div>
        ))}
      </div>

      {/* Accuracy Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Per-Number Error Frequency (Verified Samples)
          </h3>
          {accuracy?.per_number_errors && accuracy.per_number_errors.length > 0 ? (
            <div className="h-52 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={accuracy.per_number_errors}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#263040" vertical={false} />
                  <XAxis dataKey="number" tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <YAxis allowDecimals={false} tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#131820",
                      borderColor: "#263040",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="errors" name="Errors" fill="#EF4444" radius={[2, 2, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-52 items-center justify-center rounded border border-dashed border-[#263040] bg-[#0A0D12] text-xs text-[#8B98AB]">
              Verify captured samples to see which digits produce misreads.
            </div>
          )}
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Confidence Distribution & Accuracy
          </h3>
          {accuracy?.confidence_distribution &&
          accuracy.confidence_distribution.some((item) => item.count > 0) ? (
            <div className="h-52 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={accuracy.confidence_distribution}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#263040" vertical={false} />
                  <XAxis dataKey="bucket" tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <YAxis allowDecimals={false} tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#131820",
                      borderColor: "#263040",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="count" name="Samples" fill="#38BDF8" radius={[2, 2, 0, 0]} />
                  <Bar dataKey="correct" name="Correct" fill="#16A34A" radius={[2, 2, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-52 items-center justify-center rounded border border-dashed border-[#263040] bg-[#0A0D12] text-xs text-[#8B98AB]">
              Confidence histogram populates after verifying samples.
            </div>
          )}
        </div>
      </div>

      {/* Post-100 Evaluation Panel */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263040] pb-2.5">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Post-100 Honest Evaluation & Diagnostic Recommendations
          </h3>
          <span
            className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase ${
              evaluation?.ready_for_evaluation
                ? "border-[#16A34A]/50 bg-[#16A34A]/15 text-[#16A34A]"
                : "border-[#D97706]/50 bg-[#D97706]/15 text-[#D97706]"
            }`}
          >
            {evaluation?.ready_for_evaluation
              ? "100-Sample Benchmark Ready"
              : `${verifiedCount}/${targetCount} Collected`}
          </span>
        </div>

        <p className="text-xs text-[#E6ECF5]">
          {evaluation?.status_summary ??
            "Collect and verify 100 real cropped roulette screenshots to generate a statistically grounded OCR vs. template-matching evaluation. No ML model training is fabricated."}
        </p>

        {evaluation?.recommendations && evaluation.recommendations.length > 0 && (
          <div className="grid grid-cols-1 gap-2.5 md:grid-cols-2">
            {evaluation.recommendations.map((rec, index) => (
              <div
                key={`${rec.category}-${index}`}
                className="rounded border border-[#263040] bg-[#0A0D12] p-3 text-xs space-y-1"
              >
                <div className="flex items-center justify-between">
                  <span className="font-semibold text-[#E6ECF5]">{rec.title}</span>
                  <span className="rounded bg-[#1A212C] px-1.5 py-0.5 text-[10px] uppercase text-[#8B98AB]">
                    {rec.priority}
                  </span>
                </div>
                <p className="text-[#8B98AB]">{rec.detail}</p>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Verification Queue & Verified Dataset Gallery */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263040] pb-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Sample Verification Queue & Verified Gallery
          </h3>
          <div className="flex gap-1.5">
            {(
              [
                { id: "unverified", label: "Pending Review" },
                { id: "verified", label: "Verified Dataset" },
                { id: "all", label: "All Samples" },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setSampleTab(tab.id)}
                className={`rounded border px-2.5 py-1 text-xs ${
                  sampleTab === tab.id
                    ? "border-[#4B5563] bg-[#1A212C] text-white"
                    : "border-[#263040] bg-[#0A0D12] text-[#8B98AB]"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>

        {displayedSamples.length === 0 ? (
          <div className="rounded border border-dashed border-[#263040] bg-[#0A0D12] py-12 text-center text-xs text-[#8B98AB]">
            No samples in this view. Capture live frames in Live Monitor to collect cropped
            screenshots for verification.
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-3 md:grid-cols-2 xl:grid-cols-3">
            {displayedSamples.map((sample) => {
              const imgUrl = buildScreenshotImageUrl(sample.screenshot_path);
              const draftCorrection =
                correctionInputBySampleId[sample.id] ?? sample.detected_number ?? "";

              return (
                <div
                  key={sample.id}
                  className="rounded border border-[#263040] bg-[#0A0D12] p-3 space-y-2.5 text-xs"
                >
                  <div className="flex items-center justify-between">
                    <span className="tabular-nums-mono text-[11px] text-[#8B98AB]">
                      Sample #{sample.id} · {formatTimestampCompact(sample.created_at)}
                    </span>
                    {sample.dataset_split && (
                      <span className="rounded border border-[#263040] bg-[#1A212C] px-1.5 py-0.5 text-[10px] uppercase text-[#E6ECF5]">
                        {sample.dataset_split}
                      </span>
                    )}
                  </div>

                  {imgUrl ? (
                    <img
                      src={imgUrl}
                      alt={`Sample ${sample.id}`}
                      className="h-24 w-full rounded border border-[#263040] bg-black object-contain"
                    />
                  ) : (
                    <div className="flex h-24 items-center justify-center rounded border border-dashed border-[#263040] text-[11px] text-[#8B98AB]">
                      No screenshot image
                    </div>
                  )}

                  <div className="flex items-center justify-between">
                    <div className="flex items-center gap-2">
                      <span className="text-[#8B98AB]">Detected:</span>
                      {sample.detected_number ? (
                        <RouletteNumberBadge winningNumber={sample.detected_number} size="sm" />
                      ) : (
                        <span className="text-[#EF4444]">None</span>
                      )}
                    </div>
                    <span className="tabular-nums-mono text-[11px] text-[#8B98AB]">
                      {sample.confidence.toFixed(1)}% · {sample.recognition_method}
                    </span>
                  </div>

                  {sample.is_verified ? (
                    <div className="flex items-center justify-between rounded border border-[#263040] bg-[#131820] px-2.5 py-1.5">
                      <div className="flex items-center gap-1.5">
                        {sample.is_correct ? (
                          <CheckCircle2 className="h-3.5 w-3.5 text-[#16A34A]" />
                        ) : (
                          <XCircle className="h-3.5 w-3.5 text-[#D97706]" />
                        )}
                        <span className="text-[11px] text-[#8B98AB]">Confirmed:</span>
                        <RouletteNumberBadge winningNumber={sample.confirmed_number} size="sm" />
                      </div>
                      <span
                        className={`text-[10px] font-semibold uppercase ${
                          sample.is_correct ? "text-[#16A34A]" : "text-[#D97706]"
                        }`}
                      >
                        {sample.is_correct ? "Match" : "Corrected"}
                      </span>
                    </div>
                  ) : (
                    <div className="flex items-center gap-1.5 pt-1">
                      <input
                        type="text"
                        value={draftCorrection}
                        onChange={(event) =>
                          setCorrectionInputBySampleId((prev) => ({
                            ...prev,
                            [sample.id]: event.target.value,
                          }))
                        }
                        placeholder="0, 00, 1-36"
                        className="w-20 rounded border border-[#263040] bg-[#131820] px-2 py-1 text-xs tabular-nums-mono text-[#E6ECF5]"
                      />
                      <button
                        type="button"
                        onClick={() => handleConfirmSample(sample, draftCorrection)}
                        className="inline-flex flex-1 items-center justify-center gap-1 rounded bg-[#16A34A] px-2.5 py-1 text-xs font-semibold text-white hover:brightness-110"
                      >
                        <Check className="h-3.5 w-3.5" />
                        Verify Label
                      </button>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="flex items-center gap-2 text-[11px] text-[#8B98AB]">
        <ShieldAlert className="h-3.5 w-3.5 shrink-0" />
        <span>
          Exported labeled dataset ZIP packages relative screenshot filenames and metadata JSON only
          — local absolute host paths are never included.
        </span>
      </div>
    </div>
  );
};
