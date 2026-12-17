import React, { useEffect, useMemo, useState } from "react";
import { Download, Eye, Plus, Search, X } from "lucide-react";
import { RouletteSpinRecord } from "../types/rouletteDomainTypes";
import {
  buildAuthenticatedAssetUrl,
  rouletteApiClient,
} from "../services/rouletteIntelligenceApiClient";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import {
  classifyRouletteNumber,
  formatTimestampCompact,
} from "../utils/rouletteNumberClassification";
import { RouletteNumberBadge } from "../components/RouletteNumberBadge";
import { RouletteNumberSelectorKeypad } from "../components/RouletteNumberSelectorKeypad";
import { SpinInspectionModal } from "../components/SpinInspectionModal";

export const SpinHistoryManagementPage: React.FC = () => {
  const {
    sessions,
    activeSession,
    activeProfile,
    dataRefreshToken,
    triggerGlobalDataRefresh,
  } = useLiveMonitoring();

  const [spins, setSpins] = useState<RouletteSpinRecord[]>([]);
  const [selectedSessionFilter, setSelectedSessionFilter] = useState<string>("all");
  const [colorFilter, setColorFilter] = useState<string>("all");
  const [statusFilter, setStatusFilter] = useState<string>("all");
  const [numberSearchQuery, setNumberSearchQuery] = useState<string>("");
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [inspectedSpin, setInspectedSpin] = useState<RouletteSpinRecord | null>(null);
  const [isManualModalOpen, setIsManualModalOpen] = useState<boolean>(false);
  const [manualNumber, setManualNumber] = useState<string>("");
  const [manualSessionId, setManualSessionId] = useState<number>(activeSession?.id ?? 0);
  const [isSavingManual, setIsSavingManual] = useState<boolean>(false);

  useEffect(() => {
    if (activeSession && manualSessionId === 0) {
      setManualSessionId(activeSession.id);
    }
  }, [activeSession, manualSessionId]);

  useEffect(() => {
    let cancelled = false;
    setIsLoading(true);
    setErrorMessage(null);

    const sessionIdNumber =
      selectedSessionFilter === "all" ? undefined : Number(selectedSessionFilter);

    rouletteApiClient
      .listSpins({
        session_id: sessionIdNumber,
        winning_color: colorFilter === "all" ? undefined : colorFilter,
        verification_status: statusFilter === "all" ? undefined : statusFilter,
        limit: 500,
      })
      .then((records) => {
        if (!cancelled) setSpins(records);
      })
      .catch((error) => {
        if (!cancelled) {
          setErrorMessage(error instanceof Error ? error.message : "Failed to load spins.");
        }
      })
      .finally(() => {
        if (!cancelled) setIsLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [selectedSessionFilter, colorFilter, statusFilter, dataRefreshToken]);

  const filteredSpins = useMemo(() => {
    const query = numberSearchQuery.trim();
    if (!query) return spins;
    return spins.filter(
      (spin) =>
        spin.winning_number === query ||
        String(spin.sequence_number).includes(query) ||
        spin.winning_color.includes(query.toLowerCase())
    );
  }, [spins, numberSearchQuery]);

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

  const handleCreateManualSpin = async () => {
    const targetSessionId = manualSessionId || activeSession?.id;
    if (!targetSessionId || !manualNumber) return;
    setIsSavingManual(true);
    try {
      await rouletteApiClient.createManualSpin({
        session_id: targetSessionId,
        winning_number: manualNumber,
        verification_status: "manual",
      });
      setManualNumber("");
      setIsManualModalOpen(false);
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to log manual spin.");
    } finally {
      setIsSavingManual(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#E6ECF5]">Spin History</h2>
          <p className="text-xs text-[#8B98AB]">
            Complete searchable ledger of detected and manual roulette outcomes with screenshot audit.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => setIsManualModalOpen(true)}
            className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110"
          >
            <Plus className="h-3.5 w-3.5" />
            Manual Spin Entry
          </button>
          <a
            href={buildAuthenticatedAssetUrl(
              selectedSessionFilter === "all"
                ? "/api/exports/spins.csv"
                : `/api/exports/spins.csv?session_id=${selectedSessionFilter}`
            )}
            download
            className="inline-flex items-center gap-1.5 rounded border border-[#263040] bg-[#1A212C] px-3.5 py-1.5 text-xs font-medium text-[#E6ECF5] hover:bg-[#263040]"
          >
            <Download className="h-3.5 w-3.5" />
            Export CSV
          </a>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-2.5 rounded-lg border border-[#263040] bg-[#131820] p-3">
        <div className="relative min-w-[180px] flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[#8B98AB]" />
          <input
            type="text"
            value={numberSearchQuery}
            onChange={(event) => setNumberSearchQuery(event.target.value)}
            placeholder="Search number (e.g. 17, 00) or seq..."
            className="w-full rounded border border-[#263040] bg-[#0A0D12] py-1.5 pl-8 pr-3 text-xs text-[#E6ECF5] placeholder-[#8B98AB] focus:border-[#4B5563] focus:outline-none"
          />
        </div>

        <select
          value={selectedSessionFilter}
          onChange={(event) => setSelectedSessionFilter(event.target.value)}
          className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
        >
          <option value="all">All Sessions</option>
          {sessions.map((session) => (
            <option key={session.id} value={String(session.id)}>
              {session.name}
            </option>
          ))}
        </select>

        <select
          value={colorFilter}
          onChange={(event) => setColorFilter(event.target.value)}
          className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
        >
          <option value="all">All Colors</option>
          <option value="red">Red</option>
          <option value="black">Black</option>
          <option value="green">Green</option>
        </select>

        <select
          value={statusFilter}
          onChange={(event) => setStatusFilter(event.target.value)}
          className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
        >
          <option value="all">All Statuses</option>
          <option value="auto_verified">Auto Verified</option>
          <option value="user_confirmed">User Confirmed</option>
          <option value="user_corrected">User Corrected</option>
          <option value="pending">Pending</option>
          <option value="manual">Manual</option>
        </select>

        <span className="ml-auto text-xs tabular-nums-mono text-[#8B98AB]">
          {filteredSpins.length} spins
        </span>
      </div>

      {errorMessage && (
        <div className="rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-4 py-2 text-xs text-[#EF4444]">
          {errorMessage}
        </div>
      )}

      {/* Table */}
      <div className="overflow-hidden rounded-lg border border-[#263040] bg-[#131820]">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#263040] bg-[#1A212C] text-[10px] font-semibold uppercase tracking-wider text-[#8B98AB]">
                <th className="px-4 py-2.5">Seq</th>
                <th className="px-4 py-2.5">Result</th>
                <th className="px-4 py-2.5">Properties</th>
                <th className="px-4 py-2.5">Session</th>
                <th className="px-4 py-2.5">Status</th>
                <th className="px-4 py-2.5">Confidence</th>
                <th className="px-4 py-2.5">Detected At</th>
                <th className="px-4 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#263040]">
              {isLoading ? (
                <tr>
                  <td colSpan={8} className="px-4 py-10 text-center text-[#8B98AB]">
                    Loading persisted spins...
                  </td>
                </tr>
              ) : filteredSpins.length === 0 ? (
                <tr>
                  <td colSpan={8} className="px-4 py-10 text-center text-[#8B98AB]">
                    No spin records match the current filters.
                  </td>
                </tr>
              ) : (
                filteredSpins.map((spin) => {
                  const props = classifyRouletteNumber(spin.winning_number);
                  const sessionObj = sessions.find((item) => item.id === spin.session_id);
                  return (
                    <tr key={spin.id} className="hover:bg-[#1A212C]/50">
                      <td className="px-4 py-2.5 tabular-nums-mono text-[#8B98AB]">
                        #{spin.sequence_number}
                      </td>
                      <td className="px-4 py-2.5">
                        <RouletteNumberBadge winningNumber={spin.winning_number} size="sm" />
                      </td>
                      <td className="px-4 py-2.5 text-[#E6ECF5]">
                        {props.parity} · {props.range} · {props.dozen}
                      </td>
                      <td className="px-4 py-2.5 text-[#8B98AB]">
                        {sessionObj?.name ?? `Session #${spin.session_id}`}
                      </td>
                      <td className="px-4 py-2.5">
                        <span
                          className={`rounded border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                            spin.verification_status === "pending"
                              ? "border-[#D97706]/40 bg-[#D97706]/10 text-[#D97706]"
                              : "border-[#16A34A]/40 bg-[#16A34A]/10 text-[#16A34A]"
                          }`}
                        >
                          {spin.verification_status.replace("_", " ")}
                        </span>
                      </td>
                      <td className="px-4 py-2.5 tabular-nums-mono text-[#E6ECF5]">
                        {typeof spin.confidence === "number"
                          ? `${spin.confidence.toFixed(1)}%`
                          : "—"}
                      </td>
                      <td className="px-4 py-2.5 tabular-nums-mono text-[#8B98AB]">
                        {formatTimestampCompact(spin.detected_at)}
                      </td>
                      <td className="px-4 py-2.5 text-right">
                        <button
                          type="button"
                          onClick={() => setInspectedSpin(spin)}
                          className="inline-flex items-center gap-1 rounded border border-[#263040] bg-[#1A212C] px-2.5 py-1 text-[11px] text-[#E6ECF5] hover:bg-[#263040]"
                        >
                          <Eye className="h-3 w-3" />
                          Inspect / Edit
                        </button>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Manual Spin Modal */}
      {isManualModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4">
          <div className="w-full max-w-lg rounded-lg border border-[#263040] bg-[#131820] shadow-2xl">
            <div className="flex items-center justify-between border-b border-[#263040] px-5 py-3.5">
              <h3 className="text-sm font-semibold text-[#E6ECF5]">Manual Spin Entry</h3>
              <button
                type="button"
                onClick={() => setIsManualModalOpen(false)}
                className="rounded p-1 text-[#8B98AB] hover:bg-[#1A212C] hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <div className="p-5 space-y-4">
              <div>
                <label className="mb-1 block text-xs text-[#8B98AB]">Target Session</label>
                <select
                  value={manualSessionId || activeSession?.id || ""}
                  onChange={(event) => setManualSessionId(Number(event.target.value))}
                  className="w-full rounded border border-[#263040] bg-[#0A0D12] px-3 py-2 text-xs text-[#E6ECF5]"
                >
                  {sessions.map((session) => (
                    <option key={session.id} value={session.id}>
                      {session.name} ({session.status})
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-2 block text-xs text-[#8B98AB]">
                  Select Winning Number ({activeProfile?.roulette_variant ?? "european"})
                </label>
                <RouletteNumberSelectorKeypad
                  variant={activeProfile?.roulette_variant ?? "european"}
                  customNumbers={activeProfile?.recognition_settings?.custom_numbers}
                  selectedNumber={manualNumber}
                  onSelectNumber={setManualNumber}
                />
              </div>

              <div className="flex justify-end gap-2 border-t border-[#263040] pt-4">
                <button
                  type="button"
                  onClick={() => setIsManualModalOpen(false)}
                  className="rounded border border-[#263040] bg-[#1A212C] px-4 py-1.5 text-xs text-[#8B98AB] hover:text-white"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  disabled={!manualNumber || isSavingManual || sessions.length === 0}
                  onClick={handleCreateManualSpin}
                  className="rounded bg-[#16A34A] px-4 py-1.5 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-40"
                >
                  {isSavingManual ? "Saving..." : `Record Spin #${manualNumber || "?"}`}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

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
