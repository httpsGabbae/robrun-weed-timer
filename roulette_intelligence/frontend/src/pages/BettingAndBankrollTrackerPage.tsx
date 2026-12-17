import React, { useEffect, useState } from "react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  Line,
  LineChart,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Check, Download, Plus, RefreshCcw, ShieldCheck, Trash2 } from "lucide-react";
import {
  AnalyticsDistributionResponse,
  AnalyticsFrequencyResponse,
  BankrollOverviewResponse,
  BetCategoryType,
  BetRecord,
  RouletteSpinRecord,
} from "../types/rouletteDomainTypes";
import { BetProbabilityAndObservedEdgeCard } from "../components/BetProbabilityAndObservedEdgeCard";
import {
  buildAuthenticatedAssetUrl,
  rouletteApiClient,
} from "../services/rouletteIntelligenceApiClient";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import {
  formatCurrencyAmount,
  formatSignedCurrencyAmount,
  formatTimestampCompact,
  ROULETTE_BET_CATEGORIES,
} from "../utils/rouletteNumberClassification";

export const BettingAndBankrollTrackerPage: React.FC = () => {
  const { activeSession, activeProfile, dataRefreshToken, triggerGlobalDataRefresh } = useLiveMonitoring();

  const [bankroll, setBankroll] = useState<BankrollOverviewResponse | null>(null);
  const [bets, setBets] = useState<BetRecord[]>([]);
  const [recentSpins, setRecentSpins] = useState<RouletteSpinRecord[]>([]);
  const [distribution, setDistribution] = useState<AnalyticsDistributionResponse | null>(null);
  const [frequency, setFrequency] = useState<AnalyticsFrequencyResponse | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  // Bankroll settings form
  const [startingBankrollInput, setStartingBankrollInput] = useState<string>("1000");
  const [currencyInput, setCurrencyInput] = useState<string>("USD");
  const [sessionBudgetInput, setSessionBudgetInput] = useState<string>("");

  // Bankroll manual transaction form
  const [transactionType, setTransactionType] = useState<"deposit" | "withdrawal" | "adjustment">(
    "deposit"
  );
  const [transactionAmount, setTransactionAmount] = useState<string>("");
  const [transactionNotes, setTransactionNotes] = useState<string>("");

  // Manual Bet Logger form
  const [betCategory, setBetCategory] = useState<BetCategoryType>("red");
  const [betSelection, setBetSelection] = useState<string>("red");
  const [stakeAmount, setStakeAmount] = useState<string>("25");
  const [payoutMultiplier, setPayoutMultiplier] = useState<string>("1");
  const [linkedSpinId, setLinkedSpinId] = useState<string>("");
  const [betNotes, setBetNotes] = useState<string>("");
  const [settleNumberByBetId, setSettleNumberByBetId] = useState<Record<number, string>>({});

  useEffect(() => {
    let cancelled = false;
    setErrorMessage(null);

    const sessionFilter = activeSession ? { session_id: activeSession.id } : {};

    Promise.all([
      rouletteApiClient.getBankrollOverview(activeSession?.id),
      rouletteApiClient.listBets(activeSession?.id),
      activeSession ? rouletteApiClient.listSpins({ session_id: activeSession.id, limit: 30 }) : Promise.resolve([]),
      rouletteApiClient.getAnalyticsDistribution({
        ...sessionFilter,
        variant: activeProfile?.roulette_variant,
      }),
      rouletteApiClient.getAnalyticsFrequency({
        ...sessionFilter,
        variant: activeProfile?.roulette_variant,
      }),
    ])
      .then(([bankrollRes, betsRes, spinsRes, distRes, freqRes]) => {
        if (cancelled) return;
        setBankroll(bankrollRes);
        setBets(betsRes);
        setRecentSpins(spinsRes);
        setDistribution(distRes);
        setFrequency(freqRes);
        setStartingBankrollInput(String(bankrollRes.starting_bankroll ?? 0));
        setCurrencyInput(bankrollRes.currency ?? "USD");
        setSessionBudgetInput(
          bankrollRes.session_budget !== null && bankrollRes.session_budget !== undefined
            ? String(bankrollRes.session_budget)
            : ""
        );
      })
      .catch((error) => {
        if (!cancelled) {
          setErrorMessage(error instanceof Error ? error.message : "Failed to load bankroll data.");
        }
      });

    return () => {
      cancelled = true;
    };
  }, [activeSession?.id, dataRefreshToken]);

  const handleCategoryChange = (nextCategory: BetCategoryType) => {
    setBetCategory(nextCategory);
    const definition = ROULETTE_BET_CATEGORIES.find((item) => item.category === nextCategory);
    if (definition) {
      setPayoutMultiplier(String(definition.defaultMultiplier));
      setBetSelection(definition.presetSelections?.[0] ?? "");
    }
  };

  const handleSelectProbabilityOption = (nextCategory: BetCategoryType, nextSelection: string) => {
    setBetCategory(nextCategory);
    const definition = ROULETTE_BET_CATEGORIES.find((item) => item.category === nextCategory);
    if (definition) {
      setPayoutMultiplier(String(definition.defaultMultiplier));
    }
    setBetSelection(nextSelection);
    setStatusMessage(`Loaded ${nextCategory.replace("_", " ")} (${nextSelection}) into Manual Bet Logger.`);
  };

  const handleSaveBankrollSettings = async (event: React.FormEvent) => {
    event.preventDefault();
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await rouletteApiClient.updateBankrollSettings({
        session_id: activeSession?.id ?? null,
        starting_bankroll: Number(startingBankrollInput) || 0,
        currency: currencyInput,
        session_budget: sessionBudgetInput ? Number(sessionBudgetInput) : null,
      });
      setStatusMessage("Bankroll configuration updated.");
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to save bankroll settings.");
    }
  };

  const handleSubmitTransaction = async (event: React.FormEvent) => {
    event.preventDefault();
    const numericAmount = Number(transactionAmount);
    if (!Number.isFinite(numericAmount) || numericAmount === 0) return;
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await rouletteApiClient.createBankrollTransaction({
        session_id: activeSession?.id ?? null,
        transaction_type: transactionType,
        amount: numericAmount,
        notes: transactionNotes || undefined,
      });
      setTransactionAmount("");
      setTransactionNotes("");
      setStatusMessage("Bankroll ledger transaction recorded.");
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to add transaction.");
    }
  };

  const handleCreateBet = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!activeSession) {
      setErrorMessage("Create or select an active session before logging a bet.");
      return;
    }
    const stake = Number(stakeAmount);
    const multiplier = Number(payoutMultiplier);
    if (!Number.isFinite(stake) || stake <= 0 || !betSelection.trim()) {
      setErrorMessage("Enter a valid positive stake and bet selection.");
      return;
    }
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      await rouletteApiClient.createBet({
        session_id: activeSession.id,
        spin_id: linkedSpinId ? Number(linkedSpinId) : null,
        bet_category: betCategory,
        bet_selection: betSelection.trim(),
        stake_amount: stake,
        payout_multiplier: Number.isFinite(multiplier) ? multiplier : undefined,
        notes: betNotes || undefined,
      });
      setBetNotes("");
      setStatusMessage("Manual bet logged and deducted cleanly from bankroll.");
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to log bet.");
    }
  };

  const handleSettleBet = async (betId: number) => {
    const winningNumber = (settleNumberByBetId[betId] ?? "").trim();
    if (!winningNumber) {
      setErrorMessage("Enter a winning number (e.g. 0, 00, 17) to settle the bet.");
      return;
    }
    setErrorMessage(null);
    try {
      await rouletteApiClient.settleBet(betId, { winning_number: winningNumber });
      setStatusMessage(`Bet #${betId} settled against winning number ${winningNumber}.`);
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to settle bet.");
    }
  };

  const handleRefundBet = async (betId: number) => {
    setErrorMessage(null);
    try {
      await rouletteApiClient.refundBet(betId);
      setStatusMessage(`Bet #${betId} refunded to bankroll.`);
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to refund bet.");
    }
  };

  const handleDeleteBet = async (betId: number) => {
    setErrorMessage(null);
    try {
      await rouletteApiClient.deleteBet(betId);
      setStatusMessage(`Bet #${betId} removed.`);
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to delete bet.");
    }
  };

  const currency = bankroll?.currency ?? activeSession?.currency ?? "USD";
  const selectedCategoryDef = ROULETTE_BET_CATEGORIES.find((item) => item.category === betCategory);

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-lg font-semibold text-[#E6ECF5]">Betting & Bankroll Tracker</h2>
            <span className="inline-flex items-center gap-1 rounded border border-[#D97706]/50 bg-[#D97706]/15 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#D97706]">
              <ShieldCheck className="h-3 w-3" />
              Manual Bet Ledger (Separate From Verified Game Spins)
            </span>
          </div>
          <p className="text-xs text-[#8B98AB]">
            Track personal stakes, exact payout settlement math, ROI, and bankroll ledger without
            polluting verified roulette spin analytics.
          </p>
        </div>

        <a
          href={buildAuthenticatedAssetUrl(
            activeSession
              ? `/api/exports/bets.csv?session_id=${activeSession.id}`
              : "/api/exports/bets.csv"
          )}
          download
          className="inline-flex items-center gap-1.5 rounded border border-[#263040] bg-[#1A212C] px-3.5 py-1.5 text-xs font-medium text-[#E6ECF5] hover:bg-[#263040]"
        >
          <Download className="h-3.5 w-3.5" />
          Export Bets CSV
        </a>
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

      {/* Exact Bet Probability & Recorded-Spin Comparison (1-click fills Bet Logger) */}
      <BetProbabilityAndObservedEdgeCard
        distribution={distribution}
        frequency={frequency}
        variant={activeProfile?.roulette_variant}
        onSelectBet={handleSelectProbabilityOption}
      />

      {/* Financial KPI Cards */}
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4 xl:grid-cols-8">
        {[
          {
            label: "Current Bankroll",
            value: formatCurrencyAmount(bankroll?.current_bankroll ?? 0, currency),
            tone: "text-[#E6ECF5]",
          },
          {
            label: "Total Wagered",
            value: formatCurrencyAmount(bankroll?.total_wagered ?? 0, currency),
            tone: "text-[#E6ECF5]",
          },
          {
            label: "Total Returns",
            value: formatCurrencyAmount(bankroll?.total_returns ?? 0, currency),
            tone: "text-[#E6ECF5]",
          },
          {
            label: "Net P/L",
            value: formatSignedCurrencyAmount(bankroll?.net_profit_loss ?? 0, currency),
            tone:
              (bankroll?.net_profit_loss ?? 0) >= 0 ? "text-[#16A34A]" : "text-[#EF4444]",
          },
          {
            label: "Win Rate",
            value: `${(bankroll?.win_rate ?? 0).toFixed(1)}%`,
            tone: "text-[#16A34A]",
          },
          {
            label: "Loss Rate",
            value: `${(bankroll?.loss_rate ?? 0).toFixed(1)}%`,
            tone: "text-[#EF4444]",
          },
          {
            label: "ROI",
            value: `${(bankroll?.roi_percent ?? 0) >= 0 ? "+" : ""}${(
              bankroll?.roi_percent ?? 0
            ).toFixed(1)}%`,
            tone: (bankroll?.roi_percent ?? 0) >= 0 ? "text-[#16A34A]" : "text-[#EF4444]",
          },
          {
            label: "Largest Win / Loss",
            value: `${formatCurrencyAmount(bankroll?.largest_win ?? 0, currency)} / ${formatCurrencyAmount(
              Math.abs(bankroll?.largest_loss ?? 0),
              currency
            )}`,
            tone: "text-[#E6ECF5]",
          },
        ].map((kpi) => (
          <div key={kpi.label} className="rounded-lg border border-[#263040] bg-[#131820] p-3">
            <div className="text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
              {kpi.label}
            </div>
            <div className={`mt-1.5 text-sm font-bold tabular-nums-mono ${kpi.tone}`}>
              {kpi.value}
            </div>
          </div>
        ))}
      </div>

      {/* Forms Row: Manual Bet Logger + Bankroll Config & Ledger Transaction */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <form
          onSubmit={handleCreateBet}
          className="xl:col-span-2 rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3"
        >
          <div className="flex items-center justify-between border-b border-[#263040] pb-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Manual Bet Logger (All 13 Roulette Categories)
            </h3>
            <span className="text-[11px] text-[#8B98AB]">Record Source: MANUAL_BET</span>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Bet Category</span>
              <select
                value={betCategory}
                onChange={(event) => handleCategoryChange(event.target.value as BetCategoryType)}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
              >
                {ROULETTE_BET_CATEGORIES.map((item) => (
                  <option key={item.category} value={item.category}>
                    {item.label}
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Selection</span>
              {selectedCategoryDef?.presetSelections ? (
                <select
                  value={betSelection}
                  onChange={(event) => setBetSelection(event.target.value)}
                  className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
                >
                  {selectedCategoryDef.presetSelections.map((preset) => (
                    <option key={preset} value={preset}>
                      {preset}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  value={betSelection}
                  onChange={(event) => setBetSelection(event.target.value)}
                  placeholder={selectedCategoryDef?.selectionPlaceholder ?? "Selection"}
                  className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
                />
              )}
            </label>

            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Stake ({currency})</span>
              <input
                type="number"
                step="0.01"
                min="0.01"
                value={stakeAmount}
                onChange={(event) => setStakeAmount(event.target.value)}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
              />
            </label>

            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Payout Multiplier (X:1)</span>
              <input
                type="number"
                step="0.5"
                min="0.5"
                value={payoutMultiplier}
                onChange={(event) => setPayoutMultiplier(event.target.value)}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
              />
            </label>

            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Link to Spin (Optional)</span>
              <select
                value={linkedSpinId}
                onChange={(event) => setLinkedSpinId(event.target.value)}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
              >
                <option value="">Unlinked / Settle Later</option>
                {recentSpins.map((spin) => (
                  <option key={spin.id} value={String(spin.id)}>
                    Spin #{spin.sequence_number} — Result {spin.winning_number} ({spin.winning_color})
                  </option>
                ))}
              </select>
            </label>

            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Notes (Optional)</span>
              <input
                type="text"
                value={betNotes}
                onChange={(event) => setBetNotes(event.target.value)}
                placeholder="Strategy or table note"
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
              />
            </label>
          </div>

          <div className="flex justify-end">
            <button
              type="submit"
              className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-4 py-1.5 text-xs font-semibold text-white hover:brightness-110"
            >
              <Plus className="h-3.5 w-3.5" />
              Log Manual Bet
            </button>
          </div>
        </form>

        <div className="space-y-4">
          <form
            onSubmit={handleSaveBankrollSettings}
            className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-2.5"
          >
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Bankroll Configuration
            </h3>
            <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1 text-[11px] text-[#8B98AB]">
                <span>Starting Bankroll</span>
                <input
                  type="number"
                  step="0.01"
                  value={startingBankrollInput}
                  onChange={(event) => setStartingBankrollInput(event.target.value)}
                  className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2 py-1 text-xs tabular-nums-mono text-[#E6ECF5]"
                />
              </label>
              <label className="space-y-1 text-[11px] text-[#8B98AB]">
                <span>Currency</span>
                <select
                  value={currencyInput}
                  onChange={(event) => setCurrencyInput(event.target.value)}
                  className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2 py-1 text-xs text-[#E6ECF5]"
                >
                  <option value="USD">USD ($)</option>
                  <option value="PHP">PHP (₱)</option>
                  <option value="EUR">EUR (€)</option>
                  <option value="GBP">GBP (£)</option>
                  <option value="CHIPS">CHIPS</option>
                </select>
              </label>
            </div>
            <label className="block space-y-1 text-[11px] text-[#8B98AB]">
              <span>Session Budget Limit (Optional)</span>
              <input
                type="number"
                step="0.01"
                value={sessionBudgetInput}
                onChange={(event) => setSessionBudgetInput(event.target.value)}
                placeholder="No cap"
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2 py-1 text-xs tabular-nums-mono text-[#E6ECF5]"
              />
            </label>
            <button
              type="submit"
              className="w-full rounded border border-[#263040] bg-[#1A212C] py-1.5 text-xs font-semibold text-[#E6ECF5] hover:bg-[#263040]"
            >
              Update Bankroll Settings
            </button>
          </form>

          <form
            onSubmit={handleSubmitTransaction}
            className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-2.5"
          >
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Deposit / Withdrawal / Adjustment
            </h3>
            <div className="grid grid-cols-2 gap-2">
              <select
                value={transactionType}
                onChange={(event) =>
                  setTransactionType(event.target.value as "deposit" | "withdrawal" | "adjustment")
                }
                className="rounded border border-[#263040] bg-[#0A0D12] px-2 py-1 text-xs text-[#E6ECF5]"
              >
                <option value="deposit">Deposit (+)</option>
                <option value="withdrawal">Withdrawal (-)</option>
                <option value="adjustment">Adjustment (+/-)</option>
              </select>
              <input
                type="number"
                step="0.01"
                value={transactionAmount}
                onChange={(event) => setTransactionAmount(event.target.value)}
                placeholder="Amount"
                className="rounded border border-[#263040] bg-[#0A0D12] px-2 py-1 text-xs tabular-nums-mono text-[#E6ECF5]"
              />
            </div>
            <input
              type="text"
              value={transactionNotes}
              onChange={(event) => setTransactionNotes(event.target.value)}
              placeholder="Ledger note"
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2 py-1 text-xs text-[#E6ECF5]"
            />
            <button
              type="submit"
              className="w-full rounded border border-[#263040] bg-[#1A212C] py-1.5 text-xs font-semibold text-[#E6ECF5] hover:bg-[#263040]"
            >
              Record Transaction
            </button>
          </form>
        </div>
      </div>

      {/* Financial Charts */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Bankroll Progression
          </h3>
          {bankroll?.bankroll_progression && bankroll.bankroll_progression.length > 0 ? (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={bankroll.bankroll_progression}>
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
                  <Line type="monotone" dataKey="balance" stroke="#16A34A" strokeWidth={2} />
                </LineChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-56 items-center justify-center rounded border border-dashed border-[#263040] bg-[#0A0D12] text-xs text-[#8B98AB]">
              No bankroll ledger points yet.
            </div>
          )}
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Bet Category Net P/L Performance
          </h3>
          {bankroll?.category_performance && bankroll.category_performance.length > 0 ? (
            <div className="h-56 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={bankroll.category_performance}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#263040" vertical={false} />
                  <XAxis dataKey="category" tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <YAxis tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#131820",
                      borderColor: "#263040",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="net_profit_loss" radius={[2, 2, 0, 0]}>
                    {bankroll.category_performance.map((entry) => (
                      <Cell
                        key={entry.category}
                        fill={entry.net_profit_loss >= 0 ? "#16A34A" : "#EF4444"}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-56 items-center justify-center rounded border border-dashed border-[#263040] bg-[#0A0D12] text-xs text-[#8B98AB]">
              Log and settle bets to analyze category performance.
            </div>
          )}
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Session Net P/L Comparison
          </h3>
          {bankroll?.session_pnl && bankroll.session_pnl.length > 0 ? (
            <div className="h-52 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={bankroll.session_pnl}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#263040" vertical={false} />
                  <XAxis dataKey="session_name" tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <YAxis tick={{ fill: "#8B98AB", fontSize: 10 }} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#131820",
                      borderColor: "#263040",
                      fontSize: "12px",
                    }}
                  />
                  <Bar dataKey="net_profit_loss">
                    {bankroll.session_pnl.map((item) => (
                      <Cell
                        key={item.session_id}
                        fill={item.net_profit_loss >= 0 ? "#16A34A" : "#EF4444"}
                      />
                    ))}
                  </Bar>
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-52 items-center justify-center rounded border border-dashed border-[#263040] bg-[#0A0D12] text-xs text-[#8B98AB]">
              No settled session bets yet.
            </div>
          )}
        </div>

        <div className="rounded-lg border border-[#263040] bg-[#131820] p-4">
          <h3 className="mb-3 text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Win / Loss Distribution
          </h3>
          {bankroll?.win_loss_distribution &&
          bankroll.win_loss_distribution.some((item) => item.value > 0) ? (
            <div className="h-52 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={bankroll.win_loss_distribution}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    innerRadius={42}
                    outerRadius={72}
                  >
                    {bankroll.win_loss_distribution.map((entry) => (
                      <Cell
                        key={entry.name}
                        fill={
                          entry.name.toLowerCase().includes("won")
                            ? "#16A34A"
                            : entry.name.toLowerCase().includes("lost")
                            ? "#EF4444"
                            : "#D97706"
                        }
                      />
                    ))}
                  </Pie>
                  <Tooltip
                    contentStyle={{
                      backgroundColor: "#131820",
                      borderColor: "#263040",
                      fontSize: "12px",
                    }}
                  />
                </PieChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <div className="flex h-52 items-center justify-center rounded border border-dashed border-[#263040] bg-[#0A0D12] text-xs text-[#8B98AB]">
              No settled wins or losses recorded yet.
            </div>
          )}
        </div>
      </div>

      {/* Bets Table */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] overflow-hidden">
        <div className="border-b border-[#263040] px-4 py-3 flex items-center justify-between">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Manual Bet History
          </h3>
          <span className="text-xs tabular-nums-mono text-[#8B98AB]">{bets.length} records</span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#263040] bg-[#1A212C] text-[10px] uppercase tracking-wider text-[#8B98AB]">
                <th className="px-3 py-2">Category</th>
                <th className="px-3 py-2">Selection</th>
                <th className="px-3 py-2">Stake</th>
                <th className="px-3 py-2">Mult</th>
                <th className="px-3 py-2">Status</th>
                <th className="px-3 py-2">Net P/L</th>
                <th className="px-3 py-2">Placed</th>
                <th className="px-3 py-2 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#263040]">
              {bets.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-8 text-center text-[#8B98AB]">
                    No manual bets logged in this session.
                  </td>
                </tr>
              ) : (
                bets.map((bet) => (
                  <tr key={bet.id} className="hover:bg-[#1A212C]/40">
                    <td className="px-3 py-2 uppercase text-[#E6ECF5]">
                      {bet.bet_category.replace("_", " ")}
                    </td>
                    <td className="px-3 py-2 font-semibold tabular-nums-mono text-[#E6ECF5]">
                      {bet.bet_selection}
                    </td>
                    <td className="px-3 py-2 tabular-nums-mono text-[#E6ECF5]">
                      {formatCurrencyAmount(bet.stake_amount, currency)}
                    </td>
                    <td className="px-3 py-2 tabular-nums-mono text-[#8B98AB]">
                      {bet.payout_multiplier}:1
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                          bet.status === "won"
                            ? "border-[#16A34A]/40 bg-[#16A34A]/10 text-[#16A34A]"
                            : bet.status === "lost"
                            ? "border-[#EF4444]/40 bg-[#EF4444]/10 text-[#EF4444]"
                            : "border-[#D97706]/40 bg-[#D97706]/10 text-[#D97706]"
                        }`}
                      >
                        {bet.status}
                      </span>
                    </td>
                    <td
                      className={`px-3 py-2 tabular-nums-mono font-semibold ${
                        bet.net_profit_loss > 0
                          ? "text-[#16A34A]"
                          : bet.net_profit_loss < 0
                          ? "text-[#EF4444]"
                          : "text-[#8B98AB]"
                      }`}
                    >
                      {formatSignedCurrencyAmount(bet.net_profit_loss, currency)}
                    </td>
                    <td className="px-3 py-2 tabular-nums-mono text-[#8B98AB]">
                      {formatTimestampCompact(bet.placed_at)}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <div className="inline-flex items-center gap-1.5">
                        {bet.status === "pending" && (
                          <>
                            <input
                              type="text"
                              placeholder="Win #"
                              value={settleNumberByBetId[bet.id] ?? ""}
                              onChange={(event) =>
                                setSettleNumberByBetId((prev) => ({
                                  ...prev,
                                  [bet.id]: event.target.value,
                                }))
                              }
                              className="w-14 rounded border border-[#263040] bg-[#0A0D12] px-1.5 py-0.5 text-[11px] tabular-nums-mono text-[#E6ECF5]"
                            />
                            <button
                              type="button"
                              onClick={() => handleSettleBet(bet.id)}
                              className="rounded bg-[#16A34A] p-1 text-white hover:brightness-110"
                              title="Settle bet against winning number"
                            >
                              <Check className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => handleRefundBet(bet.id)}
                              className="rounded border border-[#263040] bg-[#1A212C] p-1 text-[#8B98AB] hover:text-white"
                              title="Refund stake"
                            >
                              <RefreshCcw className="h-3 w-3" />
                            </button>
                          </>
                        )}
                        <button
                          type="button"
                          onClick={() => handleDeleteBet(bet.id)}
                          className="rounded border border-[#EF4444]/40 bg-[#EF4444]/10 p-1 text-[#EF4444] hover:bg-[#EF4444]/20"
                          title="Delete bet"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Bankroll Ledger History */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] overflow-hidden">
        <div className="border-b border-[#263040] px-4 py-3">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
            Bankroll Ledger Transactions
          </h3>
        </div>
        <div className="max-h-60 overflow-y-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead className="sticky top-0 bg-[#1A212C] text-[10px] uppercase tracking-wider text-[#8B98AB]">
              <tr>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Amount</th>
                <th className="px-3 py-2">Balance After</th>
                <th className="px-3 py-2">Notes</th>
                <th className="px-3 py-2">Timestamp</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#263040]">
              {(bankroll?.transactions ?? []).length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-6 text-center text-[#8B98AB]">
                    No bankroll ledger entries recorded yet.
                  </td>
                </tr>
              ) : (
                (bankroll?.transactions ?? []).map((tx) => (
                  <tr key={tx.id}>
                    <td className="px-3 py-1.5 uppercase text-[#E6ECF5]">
                      {tx.transaction_type.replace("_", " ")}
                    </td>
                    <td
                      className={`px-3 py-1.5 tabular-nums-mono font-semibold ${
                        tx.amount >= 0 ? "text-[#16A34A]" : "text-[#EF4444]"
                      }`}
                    >
                      {formatSignedCurrencyAmount(tx.amount, currency)}
                    </td>
                    <td className="px-3 py-1.5 tabular-nums-mono text-[#E6ECF5]">
                      {formatCurrencyAmount(tx.balance_after, currency)}
                    </td>
                    <td className="px-3 py-1.5 text-[#8B98AB]">{tx.notes ?? "—"}</td>
                    <td className="px-3 py-1.5 tabular-nums-mono text-[#8B98AB]">
                      {formatTimestampCompact(tx.created_at)}
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
