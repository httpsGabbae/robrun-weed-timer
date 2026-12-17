import React, { useEffect, useState } from "react";
import { AlertCircle, CheckCircle2, Download, Pause, Play, Plus, Square } from "lucide-react";
import { SessionAnalyticsSummaryItem } from "../types/rouletteDomainTypes";
import {
  buildAuthenticatedAssetUrl,
  rouletteApiClient,
} from "../services/rouletteIntelligenceApiClient";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import {
  formatCurrencyAmount,
  formatSignedCurrencyAmount,
  formatTimestampCompact,
} from "../utils/rouletteNumberClassification";

export const SessionManagementPage: React.FC = () => {
  const {
    profiles,
    sessions,
    activeProfile,
    activeSession,
    setActiveSessionId,
    dataRefreshToken,
    triggerGlobalDataRefresh,
  } = useLiveMonitoring();

  const [sessionAnalytics, setSessionAnalytics] = useState<SessionAnalyticsSummaryItem[]>([]);
  const [newSessionName, setNewSessionName] = useState<string>("");
  const [newSessionProfileId, setNewSessionProfileId] = useState<number>(activeProfile?.id ?? 0);
  const [newStartingBankroll, setNewStartingBankroll] = useState<string>("1000");
  const [newCurrency, setNewCurrency] = useState<string>("USD");
  const [newSessionBudget, setNewSessionBudget] = useState<string>("");
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  useEffect(() => {
    if (activeProfile && newSessionProfileId === 0) {
      setNewSessionProfileId(activeProfile.id);
    }
  }, [activeProfile, newSessionProfileId]);

  useEffect(() => {
    rouletteApiClient
      .getAnalyticsSessions()
      .then(setSessionAnalytics)
      .catch(() => {});
  }, [dataRefreshToken]);

  const recoverableSessions = sessions.filter(
    (session) => session.status === "active" || session.status === "paused"
  );

  const handleCreateSession = async (event: React.FormEvent) => {
    event.preventDefault();
    const profileId = newSessionProfileId || activeProfile?.id;
    if (!profileId || !newSessionName.trim()) {
      setErrorMessage("Enter a session name and select a game profile.");
      return;
    }
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const created = await rouletteApiClient.createSession({
        name: newSessionName.trim(),
        game_profile_id: profileId,
        starting_bankroll: Number(newStartingBankroll) || 0,
        currency: newCurrency,
        session_budget: newSessionBudget ? Number(newSessionBudget) : null,
      });
      setNewSessionName("");
      setActiveSessionId(created.id);
      setStatusMessage(`Started session "${created.name}".`);
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to create session.");
    }
  };

  const handlePauseSession = async (sessionId: number) => {
    await rouletteApiClient.pauseSession(sessionId);
    triggerGlobalDataRefresh();
  };

  const handleResumeSession = async (sessionId: number) => {
    await rouletteApiClient.resumeSession(sessionId);
    setActiveSessionId(sessionId);
    triggerGlobalDataRefresh();
  };

  const handleEndSession = async (sessionId: number) => {
    await rouletteApiClient.endSession(sessionId);
    triggerGlobalDataRefresh();
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#E6ECF5]">Session Management</h2>
          <p className="text-xs text-[#8B98AB]">
            Create, pause, resume, end, recover, and export historical roulette sessions.
          </p>
        </div>

        <a
          href={buildAuthenticatedAssetUrl("/api/exports/sessions.csv")}
          download
          className="inline-flex items-center gap-1.5 rounded border border-[#263040] bg-[#1A212C] px-3.5 py-1.5 text-xs font-medium text-[#E6ECF5] hover:bg-[#263040]"
        >
          <Download className="h-3.5 w-3.5" />
          Export Sessions CSV
        </a>
      </div>

      {/* Recoverable Unfinished Sessions Banner */}
      {recoverableSessions.length > 0 && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-[#D97706]/50 bg-[#D97706]/10 px-4 py-3 text-xs">
          <div className="flex items-center gap-2 text-[#D97706]">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>
              <strong>{recoverableSessions.length} unfinished session(s)</strong> persisted in
              SQLite can be resumed cleanly after browser refresh or restart.
            </span>
          </div>
          <div className="flex flex-wrap gap-2">
            {recoverableSessions.slice(0, 3).map((session) => (
              <button
                key={session.id}
                type="button"
                onClick={() => handleResumeSession(session.id)}
                className="rounded border border-[#D97706]/60 bg-[#131820] px-2.5 py-1 text-[11px] font-semibold text-[#E6ECF5] hover:bg-[#1A212C]"
              >
                Resume “{session.name}”
              </button>
            ))}
          </div>
        </div>
      )}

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

      {/* Start New Session Form */}
      <form
        onSubmit={handleCreateSession}
        className="rounded-lg border border-[#263040] bg-[#131820] p-4 space-y-3"
      >
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
          Create & Start New Session
        </h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <label className="space-y-1 text-xs">
            <span className="text-[#8B98AB]">Session Name</span>
            <input
              type="text"
              value={newSessionName}
              onChange={(event) => setNewSessionName(event.target.value)}
              placeholder="e.g. ROB RUN Table 1 Evening"
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
            />
          </label>
          <label className="space-y-1 text-xs">
            <span className="text-[#8B98AB]">Game Profile</span>
            <select
              value={newSessionProfileId || activeProfile?.id || ""}
              onChange={(event) => setNewSessionProfileId(Number(event.target.value))}
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
            >
              {profiles.map((profile) => (
                <option key={profile.id} value={profile.id}>
                  {profile.name}
                </option>
              ))}
            </select>
          </label>
          <label className="space-y-1 text-xs">
            <span className="text-[#8B98AB]">Starting Bankroll</span>
            <input
              type="number"
              step="0.01"
              value={newStartingBankroll}
              onChange={(event) => setNewStartingBankroll(event.target.value)}
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
            />
          </label>
          <label className="space-y-1 text-xs">
            <span className="text-[#8B98AB]">Currency</span>
            <select
              value={newCurrency}
              onChange={(event) => setNewCurrency(event.target.value)}
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
            >
              <option value="USD">USD</option>
              <option value="PHP">PHP</option>
              <option value="EUR">EUR</option>
              <option value="GBP">GBP</option>
              <option value="CHIPS">CHIPS</option>
            </select>
          </label>
          <label className="space-y-1 text-xs">
            <span className="text-[#8B98AB]">Budget Limit (Optional)</span>
            <input
              type="number"
              step="0.01"
              value={newSessionBudget}
              onChange={(event) => setNewSessionBudget(event.target.value)}
              placeholder="Optional"
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
            />
          </label>
        </div>
        <div className="flex justify-end">
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-4 py-1.5 text-xs font-semibold text-white hover:brightness-110"
          >
            <Plus className="h-3.5 w-3.5" />
            Start Session
          </button>
        </div>
      </form>

      {/* Sessions List Table */}
      <div className="overflow-hidden rounded-lg border border-[#263040] bg-[#131820]">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#263040] bg-[#1A212C] text-[10px] uppercase tracking-wider text-[#8B98AB]">
                <th className="px-4 py-2.5">Session</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Spins</th>
                <th className="px-4 py-2.5">Bets / Win Rate</th>
                <th className="px-4 py-2.5">Starting Bankroll</th>
                <th className="px-4 py-2.5">Net P/L</th>
                <th className="px-4 py-2.5">Started</th>
                <th className="px-4 py-2.5 text-right">Controls</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#263040]">
              {sessions.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-10 text-center text-[#8B98AB]">
                    No sessions recorded yet. Create one above to begin tracking.
                  </td>
                </tr>
              ) : (
                sessions.map((session) => {
                  const summary = sessionAnalytics.find((item) => item.session_id === session.id);
                  const isCurrent = activeSession?.id === session.id;
                  return (
                    <tr
                      key={session.id}
                      className={`hover:bg-[#1A212C]/50 ${isCurrent ? "bg-[#1A212C]/30" : ""}`}
                    >
                      <td className="px-4 py-2.5">
                        <div className="font-semibold text-[#E6ECF5]">
                          {session.name}
                          {isCurrent && (
                            <span className="ml-2 rounded bg-[#16A34A]/15 px-1.5 py-0.5 text-[10px] text-[#16A34A]">
                              SELECTED
                            </span>
                          )}
                        </div>
                        <div className="text-[10px] text-[#8B98AB]">
                          Profile #
                          {profiles.find((p) => p.id === session.game_profile_id)?.name ??
                            session.game_profile_id}
                        </div>
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                            session.status === "active"
                              ? "border-[#16A34A]/40 bg-[#16A34A]/10 text-[#16A34A]"
                              : session.status === "paused"
                              ? "border-[#D97706]/40 bg-[#D97706]/10 text-[#D97706]"
                              : "border-[#263040] bg-[#1A212C] text-[#8B98AB]"
                          }`}
                        >
                          {session.status}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 tabular-nums-mono text-[#E6ECF5]">
                        {summary?.total_spins ?? session.total_spins ?? 0}
                      </td>
                      <td className="px-4 py-2.5 tabular-nums-mono text-[#8B98AB]">
                        {summary
                          ? `${summary.bet_count} bets · ${summary.win_rate.toFixed(1)}%`
                          : "—"}
                      </td>
                      <td className="px-4 py-2.5 tabular-nums-mono text-[#E6ECF5]">
                        {formatCurrencyAmount(session.starting_bankroll, session.currency)}
                      </td>
                      <td
                        className={`px-4 py-2.5 tabular-nums-mono font-semibold ${
                          (summary?.net_profit_loss ?? 0) >= 0 ? "text-[#16A34A]" : "text-[#EF4444]"
                        }`}
                      >
                        {formatSignedCurrencyAmount(
                          summary?.net_profit_loss ?? session.net_profit_loss ?? 0,
                          session.currency
                        )}
                      </td>
                      <td className="px-4 py-2.5 tabular-nums-mono text-[#8B98AB]">
                        {formatTimestampCompact(session.started_at)}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {!isCurrent && (
                            <button
                              type="button"
                              onClick={() => setActiveSessionId(session.id)}
                              className="inline-flex items-center gap-1 rounded border border-[#263040] bg-[#1A212C] px-2 py-1 text-[11px] text-[#E6ECF5] hover:bg-[#263040]"
                            >
                              <CheckCircle2 className="h-3 w-3" />
                              Select
                            </button>
                          )}
                          {session.status === "active" && (
                            <button
                              type="button"
                              onClick={() => handlePauseSession(session.id)}
                              className="rounded border border-[#D97706]/50 bg-[#D97706]/10 p-1 text-[#D97706] hover:bg-[#D97706]/20"
                              title="Pause session"
                            >
                              <Pause className="h-3.5 w-3.5" />
                            </button>
                          )}
                          {session.status === "paused" && (
                            <button
                              type="button"
                              onClick={() => handleResumeSession(session.id)}
                              className="rounded border border-[#16A34A]/50 bg-[#16A34A]/10 p-1 text-[#16A34A] hover:bg-[#16A34A]/20"
                              title="Resume session"
                            >
                              <Play className="h-3.5 w-3.5" />
                            </button>
                          )}
                          {session.status !== "ended" && (
                            <button
                              type="button"
                              onClick={() => handleEndSession(session.id)}
                              className="rounded border border-[#EF4444]/50 bg-[#EF4444]/10 p-1 text-[#EF4444] hover:bg-[#EF4444]/20"
                              title="End session"
                            >
                              <Square className="h-3.5 w-3.5" />
                            </button>
                          )}
                          <a
                            href={buildAuthenticatedAssetUrl(
                              `/api/exports/spins.csv?session_id=${session.id}`
                            )}
                            download
                            className="rounded border border-[#263040] bg-[#1A212C] p-1 text-[#8B98AB] hover:text-white"
                            title="Export session spins CSV"
                          >
                            <Download className="h-3.5 w-3.5" />
                          </a>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
