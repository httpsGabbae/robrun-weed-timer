import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Activity, ArrowRight, Play, Radio, TrendingDown, TrendingUp } from "lucide-react";
import {
  AnalyticsDistributionResponse,
  AnalyticsFrequencyResponse,
  AnalyticsOverviewResponse,
  BankrollOverviewResponse,
  NavigationPageId,
  RouletteSpinRecord,
} from "../types/rouletteDomainTypes";
import { rouletteApiClient } from "../services/rouletteIntelligenceApiClient";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import {
  classifyRouletteNumber,
  formatCurrencyAmount,
  formatSignedCurrencyAmount,
  formatTimestampCompact,
} from "../utils/rouletteNumberClassification";
import { RouletteNumberBadge } from "../components/RouletteNumberBadge";
import { SpinInspectionModal } from "../components/SpinInspectionModal";
import { HotColdOverdueNumbersCard } from "../components/HotColdOverdueNumbersCard";
import { BetProbabilityAndObservedEdgeCard } from "../components/BetProbabilityAndObservedEdgeCard";

interface DashboardOverviewPageProps {
  onNavigate: (pageId: NavigationPageId) => void;
}

export const DashboardOverviewPage: React.FC<DashboardOverviewPageProps> = ({ onNavigate }) => {
  const {
    activeSession,
    activeProfile,
    sessions,
    setActiveSessionId,
    isMonitoring,
    dataRefreshToken,
    triggerGlobalDataRefresh,
  } = useLiveMonitoring();

  const [overview, setOverview] = useState<AnalyticsOverviewResponse | null>(null);
  const [frequency, setFrequency] = useState<AnalyticsFrequencyResponse | null>(null);
  const [distribution, setDistribution] = useState<AnalyticsDistributionResponse | null>(null);
  const [bankroll, setBankroll] = useState<BankrollOverviewResponse | null>(null);
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [inspectedSpin, setInspectedSpin] = useState<RouletteSpinRecord | null>(null);

  useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    setLoadError(null);

    const sessionFilter = activeSession ? { session_id: activeSession.id } : {};

    Promise.all([
      rouletteApiClient.getAnalyticsOverview({
        ...sessionFilter,
        variant: activeProfile?.roulette_variant,
      }),
      rouletteApiClient.getAnalyticsFrequency({
        ...sessionFilter,
        variant: activeProfile?.roulette_variant,
      }),
      rouletteApiClient.getAnalyticsDistribution({
        ...sessionFilter,
        variant: activeProfile?.roulette_variant,
      }),
      rouletteApiClient.getBankrollOverview(activeSession?.id),
    ])
      .then(([overviewRes, freqRes, distRes, bankrollRes]) => {
        if (cancelled) return;
        setOverview(overviewRes);
        setFrequency(freqRes);
        setDistribution(distRes);
        setBankroll(bankrollRes);
      })
      .catch((error) => {
        if (cancelled) return;
        setLoadError(error instanceof Error ? error.message : "Failed to load dashboard metrics.");
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [activeSession?.id, activeProfile?.roulette_variant, dataRefreshToken]);

  const handleCorrectSpin = async (spinId: number, newNumber: string) => {
    await rouletteApiClient.updateSpin(spinId, {
      winning_number: newNumber,
      verification_status: "user_corrected",
    });
    triggerGlobalDataRefresh();
  };

  const handleDeleteSpin = async (spinId: number) => {
    await rouletteApiClient.deleteSpin(spinId);
    triggerGlobalDataRefresh();
  };

  const latestSpin = overview?.latest_spin ?? null;
  const latestProps = latestSpin ? classifyRouletteNumber(latestSpin.winning_number) : null;
  const currency = bankroll?.currency ?? activeSession?.currency ?? "USD";
  const topFrequencyBars = (frequency?.frequencies ?? []).filter((item) => item.count > 0);
  const displayFrequencyData =
    topFrequencyBars.length > 0
      ? (frequency?.frequencies ?? []).slice(0, 38)
      : [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#E6ECF5]">Operations Dashboard</h2>
          <p className="text-xs text-[#8B98AB]">
            Real-time overview computed strictly from persisted local SQLite spins and bankroll records.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          <select
            value={activeSession?.id ?? ""}
            onChange={(event) => {
              const id = Number(event.target.value);
              if (!Number.isNaN(id) && id > 0) setActiveSessionId(id);
            }}
            className="rounded border border-[#263040] bg-[#131820] px-3 py-1.5 text-xs text-[#E6ECF5]"
          >
            {sessions.length === 0 && <option value="">No sessions created</option>}
            {sessions.map((session) => (
              <option key={session.id} value={session.id}>
                Session: {session.name} ({session.status.toUpperCase()})
              </option>
            ))}
          </select>

          <button
            type="button"
            onClick={() => onNavigate("live-monitor")}
            className={`inline-flex items-center gap-2 rounded border px-3.5 py-1.5 text-xs font-semibold transition-colors ${
              isMonitoring
                ? "border-[#16A34A]/50 bg-[#16A34A]/15 text-[#16A34A]"
                : "border-[#263040] bg-[#1A212C] text-[#E6ECF5] hover:bg-[#263040]"
            }`}
          >
            {isMonitoring ? <Radio className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5" />}
            {isMonitoring ? "Live Monitor Active" : "Open Live Monitor"}
          </button>
        </div>
      </div>

      {loadError && (
        <div className="rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-4 py-2.5 text-xs text-[#EF4444]">
          {loadError}
        </div>
      )}

      {/* Top Hero: Latest Winning Result + Live Status */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2 rounded-lg border border-[#263040] bg-[#131820] p-5">
          <div className="flex items-center justify-between border-b border-[#263040] pb-3">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-[#8B98AB]">
              Latest Winning Result
            </span>
            {latestSpin && (
              <span className="text-xs tabular-nums-mono text-[#8B98AB]">
                Spin #{latestSpin.sequence_number} · {formatTimestampCompact(latestSpin.detected_at)}
              </span>
            )}
          </div>

          {latestSpin && latestProps ? (
            <div className="mt-4 flex flex-wrap items-center gap-6">
              <RouletteNumberBadge winningNumber={latestSpin.winning_number} size="xl" />
              <div className="grid flex-1 grid-cols-2 gap-3 sm:grid-cols-3">
                <div className="rounded border border-[#263040] bg-[#1A212C] px-3 py-2">
                  <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">Color</div>
                  <div className="mt-0.5 text-sm font-semibold uppercase text-[#E6ECF5]">
                    {latestProps.color}
                  </div>
                </div>
                <div className="rounded border border-[#263040] bg-[#1A212C] px-3 py-2">
                  <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">Parity</div>
                  <div className="mt-0.5 text-sm font-semibold text-[#E6ECF5]">
                    {latestProps.parity}
                  </div>
                </div>
                <div className="rounded border border-[#263040] bg-[#1A212C] px-3 py-2">
                  <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">Range</div>
                  <div className="mt-0.5 text-sm font-semibold text-[#E6ECF5]">
                    {latestProps.range}
                  </div>
                </div>
                <div className="rounded border border-[#263040] bg-[#1A212C] px-3 py-2">
                  <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">Dozen</div>
                  <div className="mt-0.5 text-sm font-semibold text-[#E6ECF5]">
                    {latestProps.dozen}
                  </div>
                </div>
                <div className="rounded border border-[#263040] bg-[#1A212C] px-3 py-2">
                  <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">Column</div>
                  <div className="mt-0.5 text-sm font-semibold text-[#E6ECF5]">
                    {latestProps.column}
                  </div>
                </div>
                <div className="rounded border border-[#263040] bg-[#1A212C] px-3 py-2">
                  <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">Status</div>
                  <div className="mt-0.5 text-xs font-semibold uppercase text-[#16A34A]">
                    {latestSpin.verification_status.replace("_", " ")}
                  </div>
                </div>
              </div>
            </div>
          ) : (
            <div className="mt-4 flex flex-col items-start justify-between gap-3 rounded border border-dashed border-[#263040] bg-[#0A0D12] p-5 sm:flex-row sm:items-center">
              <div>
                <div className="text-sm font-medium text-[#E6ECF5]">No spins recorded yet</div>
                <p className="mt-1 text-xs text-[#8B98AB]">
                  Start live screen monitoring or log a manual spin in Spin History to populate analytics.
                </p>
              </div>
              <button
                type="button"
                onClick={() => onNavigate("live-monitor")}
                className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-3.5 py-2 text-xs font-semibold text-white hover:brightness-110"
              >
                Start Live Capture <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          )}
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-5 flex flex-col justify-between">
          <div>
            <div className="flex items-center justify-between border-b border-[#263040] pb-3">
              <span className="text-[11px] font-semibold uppercase tracking-wider text-[#8B98AB]">
                Monitoring & Session Status
              </span>
              <span
                className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                  isMonitoring
                    ? "border-[#16A34A]/50 bg-[#16A34A]/15 text-[#16A34A]"
                    : "border-[#263040] bg-[#1A212C] text-[#8B98AB]"
                }`}
              >
                {isMonitoring ? "LIVE SHARING" : "STANDBY"}
              </span>
            </div>

            <div className="mt-4 space-y-2.5 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-[#8B98AB]">Active Session</span>
                <span className="font-medium text-[#E6ECF5]">
                  {activeSession ? activeSession.name : "None"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[#8B98AB]">Game Profile</span>
                <span className="font-medium text-[#E6ECF5]">
                  {activeProfile ? activeProfile.name : "None"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[#8B98AB]">Variant</span>
                <span className="uppercase font-medium text-[#E6ECF5]">
                  {activeProfile?.roulette_variant ?? "—"}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[#8B98AB]">Calibration</span>
                <span
                  className={`uppercase font-semibold ${
                    activeProfile?.calibration_status === "calibrated"
                      ? "text-[#16A34A]"
                      : "text-[#D97706]"
                  }`}
                >
                  {activeProfile?.calibration_status ?? "Uncalibrated"}
                </span>
              </div>
            </div>
          </div>

          <div className="mt-4 border-t border-[#263040] pt-3 flex items-center justify-between text-xs">
            <span className="text-[#8B98AB] flex items-center gap-1.5">
              <Activity className="h-3.5 w-3.5" />
              {isLoading ? "Syncing metrics..." : "100% database-backed"}
            </span>
            <button
              type="button"
              onClick={() => onNavigate("sessions")}
              className="text-xs font-medium text-[#E6ECF5] underline decoration-[#4B5563] underline-offset-4 hover:text-white"
            >
              Manage Sessions
            </button>
          </div>
        </div>
      </div>

      {/* Middle KPI Cards */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
        <div className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Total Spins
          </div>
          <div className="mt-1.5 text-xl font-bold tabular-nums-mono text-[#E6ECF5]">
            {overview?.total_spins ?? 0}
          </div>
          <div className="mt-0.5 text-[11px] text-[#8B98AB]">Recorded outcomes</div>
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Red %
          </div>
          <div className="mt-1.5 text-xl font-bold tabular-nums-mono text-[#DC2626]">
            {(overview?.red_percent ?? 0).toFixed(1)}%
          </div>
          <div className="mt-0.5 text-[11px] tabular-nums-mono text-[#8B98AB]">
            {overview?.red_count ?? 0} spins
          </div>
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Black %
          </div>
          <div className="mt-1.5 text-xl font-bold tabular-nums-mono text-[#E6ECF5]">
            {(overview?.black_percent ?? 0).toFixed(1)}%
          </div>
          <div className="mt-0.5 text-[11px] tabular-nums-mono text-[#8B98AB]">
            {overview?.black_count ?? 0} spins
          </div>
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Green %
          </div>
          <div className="mt-1.5 text-xl font-bold tabular-nums-mono text-[#15803D]">
            {(overview?.green_percent ?? 0).toFixed(1)}%
          </div>
          <div className="mt-0.5 text-[11px] tabular-nums-mono text-[#8B98AB]">
            {overview?.green_count ?? 0} spins
          </div>
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Odd / Even
          </div>
          <div className="mt-1.5 text-base font-bold tabular-nums-mono text-[#E6ECF5]">
            {(overview?.odd_percent ?? 0).toFixed(1)}% / {(overview?.even_percent ?? 0).toFixed(1)}%
          </div>
          <div className="mt-0.5 text-[11px] tabular-nums-mono text-[#8B98AB]">
            {overview?.odd_count ?? 0}O · {overview?.even_count ?? 0}E
          </div>
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Low / High
          </div>
          <div className="mt-1.5 text-base font-bold tabular-nums-mono text-[#E6ECF5]">
            {(overview?.low_percent ?? 0).toFixed(1)}% / {(overview?.high_percent ?? 0).toFixed(1)}%
          </div>
          <div className="mt-0.5 text-[11px] tabular-nums-mono text-[#8B98AB]">
            {overview?.low_count ?? 0}L · {overview?.high_count ?? 0}H
          </div>
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Color Streak
          </div>
          <div className="mt-1.5 text-base font-bold tabular-nums-mono text-[#E6ECF5]">
            {overview?.current_color_streak?.length
              ? `${overview.current_color_streak.length}× ${(
                  overview.current_color_streak.value ?? ""
                ).toUpperCase()}`
              : "—"}
          </div>
          <div className="mt-0.5 text-[11px] tabular-nums-mono text-[#8B98AB]">
            Max:{" "}
            {overview?.longest_color_streak?.length
              ? `${overview.longest_color_streak.length}× ${(
                  overview.longest_color_streak.value ?? ""
                ).toUpperCase()}`
              : "0"}
          </div>
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-3.5">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Bankroll / P/L
          </div>
          <div className="mt-1.5 text-base font-bold tabular-nums-mono text-[#E6ECF5]">
            {formatCurrencyAmount(bankroll?.current_bankroll ?? 0, currency)}
          </div>
          <div
            className={`mt-0.5 inline-flex items-center gap-1 text-[11px] font-semibold tabular-nums-mono ${
              (bankroll?.session_bankroll_change ?? 0) >= 0 ? "text-[#16A34A]" : "text-[#EF4444]"
            }`}
          >
            {(bankroll?.session_bankroll_change ?? 0) >= 0 ? (
              <TrendingUp className="h-3 w-3" />
            ) : (
              <TrendingDown className="h-3 w-3" />
            )}
            {formatSignedCurrencyAmount(bankroll?.session_bankroll_change ?? 0, currency)}
          </div>
        </div>
      </div>

      {/* Recent 20 Spins Horizontal Strip */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Recent Spins Strip (Click Any Spin to Inspect, Correct, or Delete)
            </h3>
            <p className="text-[11px] text-[#8B98AB]">
              Newest outcome on the left · Showing up to 20 most recent persisted spins
            </p>
          </div>
          <button
            type="button"
            onClick={() => onNavigate("spin-history")}
            className="text-xs text-[#8B98AB] hover:text-[#E6ECF5]"
          >
            Full History →
          </button>
        </div>

        {overview?.recent_spins && overview.recent_spins.length > 0 ? (
          <div className="flex items-center gap-2 overflow-x-auto pb-1">
            {overview.recent_spins.slice(0, 20).map((spin) => (
              <button
                key={spin.id}
                type="button"
                onClick={() => setInspectedSpin(spin)}
                className="group flex shrink-0 flex-col items-center gap-1 rounded border border-[#263040] bg-[#1A212C] p-2 hover:border-[#4B5563]"
              >
                <RouletteNumberBadge winningNumber={spin.winning_number} size="md" />
                <span className="text-[10px] tabular-nums-mono text-[#8B98AB] group-hover:text-[#E6ECF5]">
                  #{spin.sequence_number}
                </span>
              </button>
            ))}
          </div>
        ) : (
          <div className="rounded border border-dashed border-[#263040] bg-[#0A0D12] py-6 text-center text-xs text-[#8B98AB]">
            No spins recorded in this session yet.
          </div>
        )}
      </div>

      {/* Hot, Cold & Most-Overdue Historical Summary */}
      <HotColdOverdueNumbersCard frequency={frequency} compact />

      {/* Exact Bet Probability & Recorded-Spin Comparison */}
      <BetProbabilityAndObservedEdgeCard
        distribution={distribution}
        frequency={frequency}
        variant={activeProfile?.roulette_variant}
      />

      {/* Bottom Mini-Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Number Frequency Overview
            </h3>
            <button
              type="button"
              onClick={() => onNavigate("analytics")}
              className="text-xs text-[#8B98AB] hover:text-[#E6ECF5]"
            >
              Deep Analytics →
            </button>
          </div>

          {displayFrequencyData.length > 0 ? (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={displayFrequencyData} margin={{ top: 8, right: 8, left: -20, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#263040" vertical={false} />
                  <XAxis dataKey="number" tick={{ fill: "#8B98AB", fontSize: 10 }} interval={2} />
                  <YAxis allowDecimals={false} tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#131820",
                      borderColor: "#263040",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="count" radius={[2, 2, 0, 0]}>
                    {displayFrequencyData.map((item) => (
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
          ) : (
            <div className="flex h-56 items-center justify-center rounded border border-dashed border-[#263040] bg-[#0A0D12] text-xs text-[#8B98AB]">
              Number frequency chart will appear once spins are recorded.
            </div>
          )}
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Bankroll Progression
            </h3>
            <button
              type="button"
              onClick={() => onNavigate("betting-tracker")}
              className="text-xs text-[#8B98AB] hover:text-[#E6ECF5]"
            >
              Betting Tracker →
            </button>
          </div>

          {bankroll?.bankroll_progression && bankroll.bankroll_progression.length > 0 ? (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={bankroll.bankroll_progression}
                  margin={{ top: 8, right: 12, left: 0, bottom: 0 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="#263040" vertical={false} />
                  <XAxis dataKey="label" tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <YAxis tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#131820",
                      borderColor: "#263040",
                      fontSize: "12px",
                    }}
                  />
                  <Line
                    type="monotone"
                    dataKey="balance"
                    stroke="#16A34A"
                    strokeWidth={2}
                    dot={{ r: 3, fill: "#16A34A" }}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-56 items-center justify-center rounded border border-dashed border-[#263040] bg-[#0A0D12] text-xs text-[#8B98AB]">
              Log bets or bankroll transactions to visualize balance progression.
            </div>
          )}
        </div>
      </div>

      <SpinInspectionModal
        spin={inspectedSpin}
        variant={activeProfile?.roulette_variant ?? "european"}
        customNumbers={activeProfile?.recognition_settings?.custom_numbers}
        onClose={() => setInspectedSpin(null)}
        onCorrectSpin={handleCorrectSpin}
        onDeleteSpin={handleDeleteSpin}
      />
    </div>
  );
};
