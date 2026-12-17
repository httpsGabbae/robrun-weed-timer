import React from "react";
import { Clock, Flame, Snowflake } from "lucide-react";
import { AnalyticsFrequencyResponse, NumberFrequencyItem } from "../types/rouletteDomainTypes";
import { RouletteNumberBadge } from "./RouletteNumberBadge";

interface HotColdOverdueNumbersCardProps {
  frequency: AnalyticsFrequencyResponse | null;
  compact?: boolean;
}

function formatAbsenceGap(item: NumberFrequencyItem, totalSpins: number): string {
  if (item.never_seen || item.spins_since_last_seen === null) {
    return `Never (${totalSpins} spins)`;
  }
  if (item.spins_since_last_seen === 0) {
    return "Just hit";
  }
  if (item.spins_since_last_seen === 1) {
    return "1 spin ago";
  }
  return `${item.spins_since_last_seen} spins ago`;
}

export const HotColdOverdueNumbersCard: React.FC<HotColdOverdueNumbersCardProps> = ({
  frequency,
  compact = false,
}) => {
  const totalSpins = frequency?.total_spins ?? 0;
  const theoreticalPercent = frequency?.theoretical_percent ?? 2.7;
  const hotNumbers = frequency?.hot_numbers ?? [];
  const coldNumbers = frequency?.cold_numbers ?? [];
  const overdueNumbers = frequency?.most_overdue_numbers ?? [];

  if (totalSpins === 0) {
    return (
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
        <div className="flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Hot, Cold &amp; Most-Overdue Numbers (Historical)
          </h3>
          <span className="text-[11px] tabular-nums-mono text-[#8B98AB]">0 spins</span>
        </div>
        <div className="mt-3 rounded border border-dashed border-[#263040] bg-[#0A0D12] py-5 text-center text-xs text-[#8B98AB]">
          Record spins to calculate exact historical frequency and spin-gap rankings.
        </div>
      </div>
    );
  }

  const columns: Array<{
    title: string;
    subtitle: string;
    icon: React.ReactNode;
    accentClass: string;
    items: NumberFrequencyItem[];
    mode: "hot" | "cold" | "overdue";
  }> = [
    {
      title: "Hot Numbers",
      subtitle: "Highest observed hits",
      icon: <Flame className="h-3.5 w-3.5 text-[#EF4444]" />,
      accentClass: "border-[#EF4444]/30",
      items: hotNumbers,
      mode: "hot",
    },
    {
      title: "Cold Numbers",
      subtitle: "Lowest observed hits",
      icon: <Snowflake className="h-3.5 w-3.5 text-[#38BDF8]" />,
      accentClass: "border-[#38BDF8]/30",
      items: coldNumbers,
      mode: "cold",
    },
    {
      title: "Most Overdue",
      subtitle: "Longest gap since last hit",
      icon: <Clock className="h-3.5 w-3.5 text-[#D97706]" />,
      accentClass: "border-[#D97706]/30",
      items: overdueNumbers,
      mode: "overdue",
    },
  ];

  return (
    <div className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Hot, Cold &amp; Most-Overdue Numbers (Historical Stats)
          </h3>
          <p className="text-[11px] text-[#8B98AB]">
            Exact persisted counts &amp; gaps over{" "}
            <span className="tabular-nums-mono text-[#E6ECF5]">{totalSpins}</span> spins ·
            Theoretical baseline{" "}
            <span className="tabular-nums-mono text-[#E6ECF5]">
              {theoreticalPercent.toFixed(2)}%
            </span>{" "}
            per pocket (independent events, not a prediction)
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-3 lg:grid-cols-3">
        {columns.map((column) => (
          <div
            key={column.title}
            className={`rounded-md border ${column.accentClass} bg-[#0A0D12] p-3 space-y-2`}
          >
            <div className="flex items-center justify-between border-b border-[#263040] pb-2">
              <div className="flex items-center gap-1.5">
                {column.icon}
                <span className="text-xs font-semibold text-[#E6ECF5]">{column.title}</span>
              </div>
              <span className="text-[10px] text-[#8B98AB]">{column.subtitle}</span>
            </div>

            <div className="space-y-1.5">
              {column.items.slice(0, compact ? 5 : 5).map((item) => (
                <div
                  key={`${column.mode}-${item.number}`}
                  className="flex items-center justify-between rounded border border-[#263040]/80 bg-[#131820] px-2.5 py-1.5"
                >
                  <div className="flex items-center gap-2.5">
                    <RouletteNumberBadge winningNumber={item.number} size="sm" />
                    <div>
                      <div className="text-xs font-semibold tabular-nums-mono text-[#E6ECF5]">
                        {item.count}×{" "}
                        <span className="font-normal text-[#8B98AB]">
                          ({item.observed_percent.toFixed(1)}%)
                        </span>
                      </div>
                      <div className="text-[10px] tabular-nums-mono text-[#8B98AB]">
                        {formatAbsenceGap(item, totalSpins)}
                      </div>
                    </div>
                  </div>
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold tabular-nums-mono ${
                      item.deviation_percent > 0
                        ? "border-[#16A34A]/40 bg-[#16A34A]/10 text-[#16A34A]"
                        : item.deviation_percent < 0
                        ? "border-[#D97706]/40 bg-[#D97706]/10 text-[#D97706]"
                        : "border-[#263040] bg-[#1A212C] text-[#8B98AB]"
                    }`}
                  >
                    {item.deviation_percent >= 0 ? "+" : ""}
                    {item.deviation_percent.toFixed(1)}%
                  </span>
                </div>
              ))}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
};
