import React from "react";
import { Calculator, Target } from "lucide-react";
import {
  AnalyticsDistributionResponse,
  AnalyticsFrequencyResponse,
  BetCategoryType,
  DistributionBucketItem,
  RouletteVariantType,
} from "../types/rouletteDomainTypes";
import { RouletteNumberBadge } from "./RouletteNumberBadge";

interface BetProbabilityAndObservedEdgeCardProps {
  distribution: AnalyticsDistributionResponse | null;
  frequency: AnalyticsFrequencyResponse | null;
  variant?: RouletteVariantType;
  onSelectBet?: (betType: BetCategoryType, selection: string) => void;
}

interface ProbabilityRow {
  id: string;
  label: string;
  categoryLabel: string;
  payoutLabel: string;
  theoreticalPercent: number;
  observedCount: number | null;
  observedPercent: number | null;
  betType?: BetCategoryType;
  selection?: string;
}

function findBucket(
  buckets: DistributionBucketItem[] | undefined,
  labelCandidates: string[]
): DistributionBucketItem | undefined {
  if (!buckets) return undefined;
  const lowered = labelCandidates.map((item) => item.toLowerCase());
  return buckets.find((bucket) => lowered.includes(bucket.label.trim().toLowerCase()));
}

export const BetProbabilityAndObservedEdgeCard: React.FC<BetProbabilityAndObservedEdgeCardProps> = ({
  distribution,
  frequency,
  variant = "european",
  onSelectBet,
}) => {
  const slotCount = variant === "american" ? 38 : 37;
  const houseEdgePct = ((slotCount - 36) / slotCount) * 100;
  const totalSpins = distribution?.total_spins ?? frequency?.total_spins ?? 0;

  const twoDozenTheory = (24 / slotCount) * 100;
  const evenMoneyTheory = (18 / slotCount) * 100;
  const singleDozenTheory = (12 / slotCount) * 100;
  const straightUpTheory = (1 / slotCount) * 100;

  const redBucket = findBucket(distribution?.colors, ["red"]);
  const blackBucket = findBucket(distribution?.colors, ["black"]);
  const oddBucket = findBucket(distribution?.parity, ["odd"]);
  const evenBucket = findBucket(distribution?.parity, ["even"]);
  const lowBucket = findBucket(distribution?.ranges, ["low", "low (1-18)", "1-18"]);
  const highBucket = findBucket(distribution?.ranges, ["high", "high (19-36)", "19-36"]);

  const firstDozen = findBucket(distribution?.dozens, ["1st", "1st 12", "1st dozen"]);
  const secondDozen = findBucket(distribution?.dozens, ["2nd", "2nd 12", "2nd dozen"]);
  const thirdDozen = findBucket(distribution?.dozens, ["3rd", "3rd 12", "3rd dozen"]);

  const firstColumn = findBucket(distribution?.columns, ["1st", "1st col", "1st column"]);
  const secondColumn = findBucket(distribution?.columns, ["2nd", "2nd col", "2nd column"]);
  const thirdColumn = findBucket(distribution?.columns, ["3rd", "3rd col", "3rd column"]);

  // Compute the observed hit rates for the three 2-dozen combinations
  const twoDozenCombos = [
    {
      label: "1st 12 + 2nd 12 (1–24)",
      count: (firstDozen?.count ?? 0) + (secondDozen?.count ?? 0),
    },
    {
      label: "1st 12 + 3rd 12 (1–12, 25–36)",
      count: (firstDozen?.count ?? 0) + (thirdDozen?.count ?? 0),
    },
    {
      label: "2nd 12 + 3rd 12 (13–36)",
      count: (secondDozen?.count ?? 0) + (thirdDozen?.count ?? 0),
    },
  ].map((combo) => ({
    ...combo,
    observedPercent: totalSpins > 0 ? (combo.count / totalSpins) * 100 : null,
  }));
  const topObservedTwoDozen = [...twoDozenCombos].sort((a, b) => b.count - a.count)[0];

  const rows: ProbabilityRow[] = [
    {
      id: "two-dozens",
      label:
        totalSpins > 0
          ? `2 Dozens Combo (Top observed: ${topObservedTwoDozen.label})`
          : "Any 2 Dozens (2-chip combo)",
      categoryLabel: "24 numbers",
      payoutLabel: "+0.5× net",
      theoreticalPercent: twoDozenTheory,
      observedCount: totalSpins > 0 ? topObservedTwoDozen.count : null,
      observedPercent: topObservedTwoDozen.observedPercent,
    },
    {
      id: "red",
      label: "Red",
      categoryLabel: "Even-Money",
      payoutLabel: "1:1",
      theoreticalPercent: evenMoneyTheory,
      observedCount: totalSpins > 0 ? (redBucket?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (redBucket?.observed_percent ?? 0) : null,
      betType: "red",
      selection: "red",
    },
    {
      id: "black",
      label: "Black",
      categoryLabel: "Even-Money",
      payoutLabel: "1:1",
      theoreticalPercent: evenMoneyTheory,
      observedCount: totalSpins > 0 ? (blackBucket?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (blackBucket?.observed_percent ?? 0) : null,
      betType: "black",
      selection: "black",
    },
    {
      id: "odd",
      label: "Odd",
      categoryLabel: "Even-Money",
      payoutLabel: "1:1",
      theoreticalPercent: evenMoneyTheory,
      observedCount: totalSpins > 0 ? (oddBucket?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (oddBucket?.observed_percent ?? 0) : null,
      betType: "odd",
      selection: "odd",
    },
    {
      id: "even",
      label: "Even",
      categoryLabel: "Even-Money",
      payoutLabel: "1:1",
      theoreticalPercent: evenMoneyTheory,
      observedCount: totalSpins > 0 ? (evenBucket?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (evenBucket?.observed_percent ?? 0) : null,
      betType: "even",
      selection: "even",
    },
    {
      id: "low",
      label: "Low (1–18)",
      categoryLabel: "Even-Money",
      payoutLabel: "1:1",
      theoreticalPercent: evenMoneyTheory,
      observedCount: totalSpins > 0 ? (lowBucket?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (lowBucket?.observed_percent ?? 0) : null,
      betType: "low",
      selection: "1-18",
    },
    {
      id: "high",
      label: "High (19–36)",
      categoryLabel: "Even-Money",
      payoutLabel: "1:1",
      theoreticalPercent: evenMoneyTheory,
      observedCount: totalSpins > 0 ? (highBucket?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (highBucket?.observed_percent ?? 0) : null,
      betType: "high",
      selection: "19-36",
    },
    {
      id: "dozen-1",
      label: "1st 12 (1–12)",
      categoryLabel: "Dozen",
      payoutLabel: "2:1",
      theoreticalPercent: singleDozenTheory,
      observedCount: totalSpins > 0 ? (firstDozen?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (firstDozen?.observed_percent ?? 0) : null,
      betType: "dozen",
      selection: "1st",
    },
    {
      id: "dozen-2",
      label: "2nd 12 (13–24)",
      categoryLabel: "Dozen",
      payoutLabel: "2:1",
      theoreticalPercent: singleDozenTheory,
      observedCount: totalSpins > 0 ? (secondDozen?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (secondDozen?.observed_percent ?? 0) : null,
      betType: "dozen",
      selection: "2nd",
    },
    {
      id: "dozen-3",
      label: "3rd 12 (25–36)",
      categoryLabel: "Dozen",
      payoutLabel: "2:1",
      theoreticalPercent: singleDozenTheory,
      observedCount: totalSpins > 0 ? (thirdDozen?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (thirdDozen?.observed_percent ?? 0) : null,
      betType: "dozen",
      selection: "3rd",
    },
    {
      id: "col-1",
      label: "1st Column (1–34)",
      categoryLabel: "Column",
      payoutLabel: "2:1",
      theoreticalPercent: singleDozenTheory,
      observedCount: totalSpins > 0 ? (firstColumn?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (firstColumn?.observed_percent ?? 0) : null,
      betType: "column",
      selection: "1st",
    },
    {
      id: "col-2",
      label: "2nd Column (2–35)",
      categoryLabel: "Column",
      payoutLabel: "2:1",
      theoreticalPercent: singleDozenTheory,
      observedCount: totalSpins > 0 ? (secondColumn?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (secondColumn?.observed_percent ?? 0) : null,
      betType: "column",
      selection: "2nd",
    },
    {
      id: "col-3",
      label: "3rd Column (3–36)",
      categoryLabel: "Column",
      payoutLabel: "2:1",
      theoreticalPercent: singleDozenTheory,
      observedCount: totalSpins > 0 ? (thirdColumn?.count ?? 0) : null,
      observedPercent: totalSpins > 0 ? (thirdColumn?.observed_percent ?? 0) : null,
      betType: "column",
      selection: "3rd",
    },
  ];

  const hottestNumber = frequency?.hot_numbers?.[0] ?? null;
  const mostOverdueNumber = frequency?.most_overdue_numbers?.[0] ?? null;

  return (
    <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Calculator className="h-4 w-4 text-[#16A34A]" />
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Bet Probability &amp; Recorded-Spin Comparison
            </h3>
            <p className="text-[11px] text-[#8B98AB]">
              Exact {variant === "american" ? "American (38-pocket)" : "European (37-pocket)"} win
              odds vs. your{" "}
              <span className="tabular-nums-mono text-[#E6ECF5]">{totalSpins}</span> recorded spins
              · Uniform house edge{" "}
              <span className="tabular-nums-mono text-[#D97706]">-{houseEdgePct.toFixed(2)}%</span>
            </p>
          </div>
        </div>
      </div>

      {/* Highest-Probability Callouts */}
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="rounded border border-[#16A34A]/40 bg-[#16A34A]/10 p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#16A34A]">
            Highest 2-Chip Hit Rate
          </div>
          <div className="mt-1 text-lg font-bold tabular-nums-mono text-[#E6ECF5]">
            {twoDozenTheory.toFixed(2)}%{" "}
            <span className="text-xs font-normal text-[#8B98AB]">(24/{slotCount})</span>
          </div>
          <div className="mt-0.5 text-[11px] text-[#C8D3E1]">
            Equal stake on any <strong>2 Dozens</strong> (e.g.{" "}
            {totalSpins > 0 ? topObservedTwoDozen.label : "1st 12 + 2nd 12"}).
          </div>
        </div>

        <div className="rounded border border-[#38BDF8]/40 bg-[#38BDF8]/10 p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#38BDF8]">
            Highest Single-Bet Hit Rate
          </div>
          <div className="mt-1 text-lg font-bold tabular-nums-mono text-[#E6ECF5]">
            {evenMoneyTheory.toFixed(2)}%{" "}
            <span className="text-xs font-normal text-[#8B98AB]">(18/{slotCount})</span>
          </div>
          <div className="mt-0.5 text-[11px] text-[#C8D3E1]">
            Any <strong>1:1 Outside Bet</strong> (Red, Black, Odd, Even, 1–18, 19–36).
          </div>
        </div>

        <div className="rounded border border-[#263040] bg-[#0A0D12] p-3">
          <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
            Single-Number Snapshot ({straightUpTheory.toFixed(2)}% · 35:1)
          </div>
          {totalSpins > 0 && (hottestNumber || mostOverdueNumber) ? (
            <div className="mt-1.5 flex items-center justify-between gap-2 text-xs">
              {hottestNumber && (
                <div className="flex items-center gap-1.5">
                  <RouletteNumberBadge winningNumber={hottestNumber.number} size="sm" />
                  <div>
                    <div className="text-[10px] text-[#8B98AB]">Top Hot</div>
                    <div className="font-semibold tabular-nums-mono text-[#E6ECF5]">
                      {hottestNumber.count}× ({hottestNumber.observed_percent.toFixed(1)}%)
                    </div>
                  </div>
                </div>
              )}
              {mostOverdueNumber && (
                <div className="flex items-center gap-1.5">
                  <RouletteNumberBadge winningNumber={mostOverdueNumber.number} size="sm" />
                  <div>
                    <div className="text-[10px] text-[#8B98AB]">Longest Gap</div>
                    <div className="font-semibold tabular-nums-mono text-[#D97706]">
                      {mostOverdueNumber.never_seen
                        ? `0× / ${totalSpins}`
                        : `${mostOverdueNumber.spins_since_last_seen} ago`}
                    </div>
                  </div>
                </div>
              )}
            </div>
          ) : (
            <div className="mt-1.5 text-[11px] text-[#8B98AB]">
              Record spins to populate live hot &amp; overdue single numbers.
            </div>
          )}
        </div>
      </div>

      {/* Exact Table */}
      <div className="overflow-x-auto">
        <table className="w-full text-left text-xs">
          <thead>
            <tr className="border-b border-[#263040] text-[10px] uppercase tracking-wider text-[#8B98AB]">
              <th className="py-2 pr-3">Bet Option</th>
              <th className="py-2 px-2">Type</th>
              <th className="py-2 px-2">Payout</th>
              <th className="py-2 px-2 text-right">Exact Win Prob</th>
              <th className="py-2 px-2 text-right">Your Recorded Rate</th>
              <th className="py-2 px-2 text-right">Diff vs Theory</th>
              {onSelectBet && <th className="py-2 pl-2 text-right">Action</th>}
            </tr>
          </thead>
          <tbody className="divide-y divide-[#263040]/60">
            {rows.map((row) => {
              const diff =
                row.observedPercent !== null
                  ? row.observedPercent - row.theoreticalPercent
                  : null;
              return (
                <tr key={row.id} className="hover:bg-[#1A212C]/50">
                  <td className="py-2 pr-3 font-medium text-[#E6ECF5]">{row.label}</td>
                  <td className="py-2 px-2 text-[#8B98AB]">{row.categoryLabel}</td>
                  <td className="py-2 px-2 tabular-nums-mono text-[#E6ECF5]">{row.payoutLabel}</td>
                  <td className="py-2 px-2 text-right font-semibold tabular-nums-mono text-[#16A34A]">
                    {row.theoreticalPercent.toFixed(2)}%
                  </td>
                  <td className="py-2 px-2 text-right tabular-nums-mono text-[#E6ECF5]">
                    {row.observedPercent !== null && row.observedCount !== null
                      ? `${row.observedPercent.toFixed(1)}% (${row.observedCount}/${totalSpins})`
                      : "—"}
                  </td>
                  <td
                    className={`py-2 px-2 text-right tabular-nums-mono ${
                      diff === null
                        ? "text-[#8B98AB]"
                        : diff >= 0
                        ? "text-[#16A34A]"
                        : "text-[#D97706]"
                    }`}
                  >
                    {diff !== null ? `${diff >= 0 ? "+" : ""}${diff.toFixed(1)}%` : "—"}
                  </td>
                  {onSelectBet && (
                    <td className="py-2 pl-2 text-right">
                      {row.betType && row.selection ? (
                        <button
                          type="button"
                          onClick={() => onSelectBet(row.betType!, row.selection!)}
                          className="inline-flex items-center gap-1 rounded border border-[#263040] bg-[#1A212C] px-2 py-0.5 text-[11px] font-medium text-[#E6ECF5] hover:border-[#16A34A] hover:text-[#16A34A]"
                        >
                          <Target className="h-3 w-3" />
                          Use
                        </button>
                      ) : (
                        <span className="text-[10px] text-[#8B98AB]">2 bets</span>
                      )}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
};
