import React, { useEffect, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  BrainCircuit,
  FolderClock,
  History,
  LayoutDashboard,
  LogOut,
  Radio,
  Settings,
  Sliders,
  Square,
  User,
  Wallet,
  Wifi,
  WifiOff,
} from "lucide-react";
import { NavigationPageId } from "../types/rouletteDomainTypes";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import {
  getConnectedBackendInfo,
  rouletteApiClient,
} from "../services/rouletteIntelligenceApiClient";

interface SidebarNavigationLayoutProps {
  activePage: NavigationPageId;
  onSelectPage: (pageId: NavigationPageId) => void;
  authEnabled?: boolean;
  authenticatedUsername?: string | null;
  onSignOut?: () => void;
  children: React.ReactNode;
}

const NAVIGATION_ITEMS: Array<{
  id: NavigationPageId;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "dashboard", label: "Dashboard", icon: LayoutDashboard },
  { id: "live-monitor", label: "Live Monitor", icon: Radio },
  { id: "spin-history", label: "Spin History", icon: History },
  { id: "analytics", label: "Analytics", icon: BarChart3 },
  { id: "betting-tracker", label: "Betting Tracker", icon: Wallet },
  { id: "sessions", label: "Sessions", icon: FolderClock },
  { id: "learning-center", label: "Learning Center", icon: BrainCircuit },
  { id: "game-profiles", label: "Game Profiles", icon: Sliders },
  { id: "settings", label: "Settings", icon: Settings },
];

export const SidebarNavigationLayout: React.FC<SidebarNavigationLayoutProps> = ({
  activePage,
  onSelectPage,
  authEnabled = false,
  authenticatedUsername = null,
  onSignOut,
  children,
}) => {
  const {
    profiles,
    sessions,
    activeProfile,
    activeSession,
    setActiveProfileId,
    setActiveSessionId,
    isMonitoring,
    stopScreenMonitoring,
    websocketStatus,
    backendReachable,
    backendErrorMessage,
    pendingConfirmations,
  } = useLiveMonitoring();

  const backendInfo = getConnectedBackendInfo();
  const [storageWarning, setStorageWarning] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    rouletteApiClient
      .getBackendHealth()
      .then((health) => {
        if (cancelled) return;
        if (health.storage_persistent === false) {
          setStorageWarning(
            health.storage_warning ??
              "Ephemeral cloud disk detected — attach a Railway Volume at /data or set ROULETTE_DATABASE_URL so spins survive redeploys."
          );
        } else {
          setStorageWarning(null);
        }
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [backendReachable]);

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[#0A0D12] text-[#E6ECF5]">
      <aside className="flex w-60 shrink-0 flex-col border-r border-[#263040] bg-[#131820]">
        <div className="border-b border-[#263040] px-4 py-4">
          <div className="flex items-center gap-2">
            <div className="flex h-7 w-7 items-center justify-center rounded border border-[#263040] bg-[#1A212C]">
              <Activity className="h-4 w-4 text-[#16A34A]" />
            </div>
            <div>
              <h1 className="text-xs font-bold tracking-[0.12em] text-[#E6ECF5]">
                ROULETTE INTELLIGENCE
              </h1>
              <p className="text-[10px] leading-tight text-[#8B98AB]">
                Live Recognition · Analytics
              </p>
            </div>
          </div>
          <p className="mt-2 text-[10px] text-[#8B98AB]">
            Live Recognition. Historical Intelligence. Performance Tracking.
          </p>
        </div>

        <nav className="flex-1 overflow-y-auto px-2.5 py-3 space-y-1">
          {NAVIGATION_ITEMS.map((item) => {
            const IconComponent = item.icon;
            const isActive = activePage === item.id;
            const showLiveDot = item.id === "live-monitor" && isMonitoring;
            const showPendingBadge =
              item.id === "live-monitor" && pendingConfirmations.length > 0;

            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onSelectPage(item.id)}
                className={`flex w-full items-center justify-between rounded px-3 py-2 text-left text-xs font-medium transition-colors ${
                  isActive
                    ? "bg-[#1A212C] text-white border border-[#263040]"
                    : "text-[#8B98AB] hover:bg-[#1A212C]/50 hover:text-[#E6ECF5] border border-transparent"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <IconComponent
                    className={`h-4 w-4 ${isActive ? "text-[#E6ECF5]" : "text-[#8B98AB]"}`}
                  />
                  <span>{item.label}</span>
                </span>
                <span className="flex items-center gap-1.5">
                  {showPendingBadge && (
                    <span className="rounded bg-[#D97706]/20 px-1.5 py-0.5 text-[10px] font-semibold tabular-nums-mono text-[#D97706]">
                      {pendingConfirmations.length}
                    </span>
                  )}
                  {showLiveDot && (
                    <span className="h-2 w-2 rounded-full bg-[#16A34A]" title="Live Sharing" />
                  )}
                </span>
              </button>
            );
          })}
        </nav>

        <div className="border-t border-[#263040] px-4 py-3 text-[11px] text-[#8B98AB] space-y-2">
          <div className="space-y-1">
            <div className="flex items-center justify-between gap-2">
              <span>{backendInfo.label}</span>
              <span
                className="truncate tabular-nums-mono text-[#E6ECF5]"
                title={backendInfo.hostDisplay}
              >
                {backendInfo.hostDisplay}
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span>Storage</span>
              <span className="tabular-nums-mono text-[#E6ECF5]">
                {backendInfo.isRemoteCloud ? "SQLite Volume" : "SQLite Local"}
              </span>
            </div>
          </div>

          {authEnabled && (
            <div className="flex items-center justify-between gap-2 border-t border-[#263040] pt-2">
              <span className="inline-flex min-w-0 items-center gap-1.5 text-[#E6ECF5]">
                <User className="h-3.5 w-3.5 shrink-0 text-[#16A34A]" />
                <span className="truncate font-medium">
                  {authenticatedUsername ?? "Member"}
                </span>
              </span>
              {onSignOut && (
                <button
                  type="button"
                  onClick={onSignOut}
                  className="inline-flex shrink-0 items-center gap-1 rounded border border-[#263040] bg-[#1A212C] px-2 py-1 text-[10px] font-medium text-[#E6ECF5] hover:border-[#EF4444]/60 hover:text-[#EF4444]"
                  title="Sign out of private workspace"
                >
                  <LogOut className="h-3 w-3" />
                  Sign Out
                </button>
              )}
            </div>
          )}
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[#263040] bg-[#131820] px-5 py-2.5">
          <div className="flex flex-wrap items-center gap-3 text-xs">
            <div className="flex items-center gap-1.5">
              <span className="text-[11px] uppercase tracking-wider text-[#8B98AB]">Session</span>
              <select
                value={activeSession?.id ?? ""}
                onChange={(event) => {
                  const nextId = Number(event.target.value);
                  if (!Number.isNaN(nextId) && nextId > 0) setActiveSessionId(nextId);
                }}
                className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1 text-xs text-[#E6ECF5] focus:border-[#4B5563] focus:outline-none"
              >
                {sessions.length === 0 && <option value="">No sessions yet</option>}
                {sessions.map((session) => (
                  <option key={session.id} value={session.id}>
                    {session.name} ({session.status})
                  </option>
                ))}
              </select>
            </div>

            <div className="flex items-center gap-1.5">
              <span className="text-[11px] uppercase tracking-wider text-[#8B98AB]">Profile</span>
              <select
                value={activeProfile?.id ?? ""}
                onChange={(event) => {
                  const nextId = Number(event.target.value);
                  if (!Number.isNaN(nextId) && nextId > 0) setActiveProfileId(nextId);
                }}
                className="rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1 text-xs text-[#E6ECF5] focus:border-[#4B5563] focus:outline-none"
              >
                {profiles.length === 0 && <option value="">No profiles</option>}
                {profiles.map((profile) => (
                  <option key={profile.id} value={profile.id}>
                    {profile.name} ({profile.roulette_variant})
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="flex items-center gap-2.5 text-xs">
            <div
              className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-[11px] font-semibold tracking-wide ${
                isMonitoring
                  ? "border-[#16A34A]/50 bg-[#16A34A]/15 text-[#16A34A]"
                  : "border-[#263040] bg-[#1A212C] text-[#8B98AB]"
              }`}
            >
              <span
                className={`h-2 w-2 rounded-full ${
                  isMonitoring ? "bg-[#16A34A]" : "bg-[#4B5563]"
                }`}
              />
              {isMonitoring ? "LIVE SHARING" : "IDLE"}
            </div>

            <div
              className={`inline-flex items-center gap-1.5 rounded border px-2.5 py-1 text-[11px] font-medium ${
                websocketStatus === "connected"
                  ? "border-[#16A34A]/40 bg-[#16A34A]/10 text-[#16A34A]"
                  : websocketStatus === "connecting"
                  ? "border-[#D97706]/40 bg-[#D97706]/10 text-[#D97706]"
                  : "border-[#EF4444]/40 bg-[#EF4444]/10 text-[#EF4444]"
              }`}
              title="WebSocket /ws/live connection health"
            >
              {websocketStatus === "connected" ? (
                <Wifi className="h-3.5 w-3.5" />
              ) : (
                <WifiOff className="h-3.5 w-3.5" />
              )}
              <span>WS {websocketStatus.toUpperCase()}</span>
            </div>

            {isMonitoring && (
              <button
                type="button"
                onClick={() => stopScreenMonitoring("Stopped from top status bar")}
                className="inline-flex items-center gap-1.5 rounded border border-[#EF4444]/60 bg-[#EF4444]/15 px-2.5 py-1 text-[11px] font-semibold text-[#EF4444] hover:bg-[#EF4444]/25"
              >
                <Square className="h-3 w-3 fill-current" />
                Stop Monitoring
              </button>
            )}
          </div>
        </header>

        {!backendReachable && (
          <div className="border-b border-[#EF4444]/40 bg-[#EF4444]/10 px-5 py-2 text-xs text-[#EF4444]">
            Backend API unreachable ({backendErrorMessage ?? "connection refused"}).{" "}
            {backendInfo.isRemoteCloud ? (
              <>
                Verify Railway backend at{" "}
                <span className="tabular-nums-mono font-semibold">{backendInfo.hostDisplay}</span>{" "}
                is awake and reachable.
              </>
            ) : (
              <>
                Start FastAPI on{" "}
                <span className="tabular-nums-mono font-semibold">http://127.0.0.1:8765</span> or
                run{" "}
                <span className="tabular-nums-mono font-semibold">
                  start_roulette_intelligence.bat
                </span>
                .
              </>
            )}
          </div>
        )}

        {backendReachable && storageWarning && (
          <div className="flex items-center gap-2 border-b border-[#D97706]/50 bg-[#D97706]/15 px-5 py-2 text-xs text-[#F5C542]">
            <AlertTriangle className="h-4 w-4 shrink-0 text-[#D97706]" />
            <span>{storageWarning}</span>
          </div>
        )}

        <main className="flex-1 overflow-y-auto p-5">{children}</main>
      </div>
    </div>
  );
};
