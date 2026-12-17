import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Info } from "lucide-react";
import {
  AnalyticsDistributionResponse,
  AnalyticsFrequencyResponse,
  AnalyticsStreaksResponse,
} from "../types/rouletteDomainTypes";
import { rouletteApiClient } from "../services/rouletteIntelligenceApiClient";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import { RouletteNumberBadge } from "../components/RouletteNumberBadge";
import { HotColdOverdueNumbersCard } from "../components/HotColdOverdueNumbersCard";

type AnalyticsScopeType =
  | "current_session"
  | "last_10"
  | "last_25"
  | "last_50"
  | "last_100"
  | "all"
  | "date_range";

export const StatisticalAnalyticsPage: React.FC = () => {
  const { activeSession, activeProfile, dataRefreshToken } = useLiveMonitoring();

  const [scope, setScope] = useState<AnalyticsScopeType>("current_session");
  const [startDate, setStartDate] = useState<string>("");
  const [endDate, setEndDate] = useState<string>("");

  const [frequencyData, setFrequencyData] = useState<AnalyticsFrequencyResponse | null>(null);
  const [distributionData, setDistributionData] =
    useState<AnalyticsDistributionResponse | null>(null);
  const [streaksData, setStreaksData] = useState<AnalyticsStreaksResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    setErrorMessage(null);

    const queryFilters: {
      session_id?: number;
      last_n?: number;
      start_date?: string;
      end_date?: string;
      variant?: string;
    } = {
      variant: activeProfile?.roulette_variant,
    };

    if (scope === "current_session" && activeSession) {
      queryFilters.session_id = activeSession.id;
    } else if (scope === "last_10") {
      queryFilters.last_n = 10;
    } else if (scope === "last_25") {
      queryFilters.last_n = 25;
    } else if (scope === "last_50") {
      queryFilters.last_n = 50;
    } else if (scope === "last_100") {
      queryFilters.last_n = 100;
    } else if (scope === "date_range") {
      if (startDate) queryFilters.start_date = startDate;
      if (endDate) queryFilters.end_date = endDate;
    }

    Promise.all([
      rouletteApiClient.getAnalyticsFrequency(queryFilters),
      rouletteApiClient.getAnalyticsDistribution(queryFilters),
      rouletteApiClient.getAnalyticsStreaks(queryFilters),
    ])
      .then(([freqRes, distRes, streakRes]) => {
        if (cancelled) return;
        setFrequencyData(freqRes);
        setDistributionData(distRes);
        setStreaksData(streakRes);
      })
      .catch((error) => {
        if (!cancelled) {
          setErrorMessage(error instanceof Error ? error.message : "Failed to compute analytics.");
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [scope, startDate, endDate, activeSession?.id, activeProfile?.roulette_variant, dataRefreshToken]);

  const totalSpins = frequencyData?.total_spins ?? 0;
  const theoreticalPercent = frequencyData?.theoretical_percent ?? 2.7;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#E6ECF5]">Historical Analytics</h2>
          <p className="text-xs text-[#8B98AB]">
            Observed distribution, theoretical reference lines, deviations, and streak measurements.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(
            [
              { id: "current_session", label: "Current Session" },
              { id: "last_10", label: "Last 10" },
              { id: "last_25", label: "Last 25" },
              { id: "last_50", label: "Last 50" },
              { id: "last_100", label: "Last 100" },
              { id: "all", label: "All History" },
              { id: "date_range", label: "Custom Date Range" },
            ] as Array<{ id: AnalyticsScopeType; label: string }>
          ).map((item) => (
            <button
              key={item.id}
              type="button"
              onClick={() => setScope(item.id)}
              className={`rounded border px-2.5 py-1 text-xs font-medium transition-colors ${
                scope === item.id
                  ? "border-[#4B5563] bg-[#1A212C] text-white"
                  : "border-[#263040] bg-[#131820] text-[#8B98AB] hover:text-[#E6ECF5]"
              }`}
            >
              {item.label}
            </button>
          ))}
        </div>
      </div>

      {scope === "date_range" && (
        <div className="flex flex-wrap items-center gap-3 rounded-lg border border-[#263040] bg-[#131820] p-3 text-xs">
          <label className="flex items-center gap-2 text-[#8B98AB]">
            <span>Start Date</span>
            <input
              type="date"
              value={startDate}
              onChange={(event) => setStartDate(event.target.value)}
              className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1 text-xs text-[#E6ECF5]"
            />
          </label>
          <label className="flex items-center gap-2 text-[#8B98AB]">
            <span>End Date</span>
            <input
              type="date"
              value={endDate}
              onChange={(event) => setEndDate(event.target.value)}
              className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1 text-xs text-[#E6ECF5]"
            />
          </label>
        </div>
      )}

      {/* Statistical Integrity Notice */}
      <div className="flex items-start gap-2.5 rounded-lg border border-[#263040] bg-[#1A212C]/70 px-4 py-3 text-xs text-[#8B98AB]">
        <Info className="mt-0.5 h-4 w-4 shrink-0 text-[#E6ECF5]" />
        <div>
          <strong className="text-[#E6ECF5]">Statistical Integrity Notice:</strong> Roulette spins
          are independent random events. Historical frequencies, deviations from theoretical{" "}
          <span className="tabular-nums-mono text-[#E6ECF5]">{theoreticalPercent.toFixed(2)}%</span>{" "}
          probability, and observed streaks describe past data only — no number or color is ever a
          guaranteed or “due” next winner.
        </div>
      </div>

      {errorMessage && (
        <div className="rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-4 py-2 text-xs text-[#EF4444]">
          {errorMessage}
        </div>
      )}

      {isLoading ? (
        <div className="rounded-lg border border-[#263040] bg-[#131820] py-16 text-center text-xs text-[#8B98AB]">
          Computing statistical distributions...
        </div>
      ) : totalSpins === 0 ? (
        <div className="rounded-lg border border-dashed border-[#263040] bg-[#131820] py-16 text-center">
          <div className="text-sm font-medium text-[#E6ECF5]">No spins in selected filter scope</div>
          <p className="mt-1 text-xs text-[#8B98AB]">
            Capture live spins or log manual spins to analyze observed vs. theoretical distributions.
          </p>
        </div>
      ) : (
        <>
          {/* Hot, Cold & Most-Overdue Historical Summary */}
          <HotColdOverdueNumbersCard frequency={frequencyData} />

          {/* All-Number Frequency Chart with Theoretical Probability Reference Line */}
          <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                  All-Number Observed Frequency (%) vs Theoretical Baseline (
                  {theoreticalPercent.toFixed(2)}%)
                </h3>
                <p className="text-[11px] text-[#8B98AB] tabular-nums-mono">
                  Sample size: {totalSpins} spins · Variant: {frequencyData?.variant}
                </p>
              </div>
            </div>

            <div className="h-72 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart
                  data={frequencyData?.frequencies ?? []}
                  margin={{ top: 12, right: 16, left: -12, bottom: 4 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#263040" vertical={false} />
                  <XAxis dataKey="number" tick={{ fill: "#8B98AB", fontSize: 10 }} interval={0} />
                  <YAxis tick={{ fill: "#8B98AB", fontSize: 10 }} unit="%" />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#131820",
                      borderColor: "#263040",
                      fontSize: "12px",
                    }}
                    formatter={(value: number, name: string) => [
                      `${Number(value).toFixed(2)}%`,
                      name === "observed_percent" ? "Observed" : name,
                    ]}
                  />
                  <ReferenceLine
                    y={theoreticalPercent}
                    stroke="#D97706"
                    strokeDasharray="4 4"
                    label={{
                      value: `Theoretical ${theoreticalPercent.toFixed(2)}%`,
                      fill: "#D97706",
                      fontSize: 10,
                      position: "insideTopRight",
                    }}
                  />
                  <Bar dataKey="observed_percent" radius={[2, 2, 0, 0]}>
                    {(frequencyData?.frequencies ?? []).map((item) => (
                      <Cell
                        key={item.number}
                        fill={
                          item.color === "red"
                            ? "#DC2626"
                            : item.color === "green"
                            ? "#15803D"
                            : "#4B5563"
                        }
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>

          {/* Distribution Breakdown Charts */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            {[
              { title: "Color Distribution", rows: distributionData?.colors ?? [] },
              { title: "Parity (Odd / Even)", rows: distributionData?.parity ?? [] },
              { title: "Range (Low 1-18 / High 19-36)", rows: distributionData?.ranges ?? [] },
              { title: "Dozens Breakdown", rows: distributionData?.dozens ?? [] },
              { title: "Columns Breakdown", rows: distributionData?.columns ?? [] },
            ].map((section) => (
              <div
                key={section.title}
                className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3"
              >
                <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                  {section.title}
                </h3>
                <div className="h-44 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={section.rows} margin={{ top: 6, right: 8, left: -18, bottom: 0 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#263040" vertical={false} />
                      <XAxis dataKey="label" tick={{ fill: "#8B98AB", fontSize: 10 }} />
                      <YAxis tick={{ fill: "#8B98AB", fontSize: 10 }} unit="%" />
                      <Tooltip
                        contentStyle={{
                          backgroundColor: "#131820",
                          borderColor: "#263040",
                          fontSize: "12px",
                        }}
                      />
                      <Bar dataKey="observed_percent" name="Observed %" fill="#38BDF8" radius={[2, 2, 0, 0]} />
                      <Bar dataKey="theoretical_percent" name="Theoretical %" fill="#334155" radius={[2, 2, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            ))}

            {/* Streak Analysis Card */}
            <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                Streak Analysis (Current / Longest)
              </h3>
              <div className="space-y-1.5 text-xs">
                {[
                  ...(streaksData?.color_streaks ?? []),
                  ...(streaksData?.parity_streaks ?? []),
                  ...(streaksData?.range_streaks ?? []),
                ].map((streak) => (
                  <div
                    key={streak.label}
                    className="flex items-center justify-between rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5"
                  >
                    <span className="capitalize text-[#8B98AB]">{streak.label}</span>
                    <span className="tabular-nums-mono font-semibold text-[#E6ECF5]">
                      Current {streak.current_streak} · Max {streak.longest_streak}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          </div>

          {/* Deviation Table + Repeated Numbers */}
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
            <div className="lg:col-span-2 rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                Number Frequency & Deviation Table
              </h3>
              <div className="max-h-72 overflow-y-auto">
                <table className="w-full border-collapse text-left text-xs">
                  <thead className="sticky top-0 bg-[#1A212C] text-[10px] uppercase tracking-wider text-[#8B98AB]">
                    <tr>
                      <th className="px-3 py-2">Number</th>
                      <th className="px-3 py-2">Hits</th>
                      <th className="px-3 py-2">Observed %</th>
                      <th className="px-3 py-2">Theoretical %</th>
                      <th className="px-3 py-2">Deviation</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-[#263040]">
                    {(frequencyData?.frequencies ?? []).map((row) => (
                      <tr key={row.number} className="hover:bg-[#1A212C]/40">
                        <td className="px-3 py-1.5">
                          <RouletteNumberBadge winningNumber={row.number} size="sm" />
                        </td>
                        <td className="px-3 py-1.5 tabular-nums-mono text-[#E6ECF5]">{row.count}</td>
                        <td className="px-3 py-1.5 tabular-nums-mono text-[#E6ECF5]">
                          {row.observed_percent.toFixed(2)}%
                        </td>
                        <td className="px-3 py-1.5 tabular-nums-mono text-[#8B98AB]">
                          {row.theoretical_percent.toFixed(2)}%
                        </td>
                        <td
                          className={`px-3 py-1.5 tabular-nums-mono font-medium ${
                            row.deviation_percent > 0
                              ? "text-[#16A34A]"
                              : row.deviation_percent < 0
                              ? "text-[#EF4444]"
                              : "text-[#8B98AB]"
                          }`}
                        >
                          {row.deviation_percent >= 0 ? "+" : ""}
                          {row.deviation_percent.toFixed(2)}%
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3">
              <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
                Repeated Winning Numbers
              </h3>
              {streaksData?.repeated_numbers && streaksData.repeated_numbers.length > 0 ? (
                <div className="max-h-72 space-y-2 overflow-y-auto">
                  {streaksData.repeated_numbers.map((item) => (
                    <div
                      key={item.number}
                      className="flex items-center justify-between rounded border border-[#263040] bg-[#0A0D12] px-3 py-2 text-xs"
                    >
                      <RouletteNumberBadge winningNumber={item.number} size="sm" />
                      <div className="text-right tabular-nums-mono">
                        <div className="font-semibold text-[#E6ECF5]">
                          Max {item.longest_consecutive_repeat}× in a row
                        </div>
                        <div className="text-[10px] text-[#8B98AB]">
                          Back-to-back events: {item.repeat_occurrences}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="rounded border border-dashed border-[#263040] bg-[#0A0D12] py-10 text-center text-xs text-[#8B98AB]">
                  No consecutive repeated numbers observed in this range.
                </div>
              )}
            </div>
          </div>
        </>
      )}
    </div>
  );
};
