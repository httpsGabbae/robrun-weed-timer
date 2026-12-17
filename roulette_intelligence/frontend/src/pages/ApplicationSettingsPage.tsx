import React, { useEffect, useState } from "react";
import { Archive, Cloud, Database, Download, HardDrive, ShieldCheck } from "lucide-react";
import { BackendHealthStatusResponse, BackupFileRecord } from "../types/rouletteDomainTypes";
import {
  buildAuthenticatedAssetUrl,
  getConnectedBackendInfo,
  rouletteApiClient,
} from "../services/rouletteIntelligenceApiClient";
import { useLiveMonitoring } from "../context/LiveMonitoringContext";
import { formatTimestampCompact } from "../utils/rouletteNumberClassification";

export const ApplicationSettingsPage: React.FC = () => {
  const { captureConfig, updateCaptureConfig } = useLiveMonitoring();

  const [backups, setBackups] = useState<BackupFileRecord[]>([]);
  const [healthStatus, setHealthStatus] = useState<BackendHealthStatusResponse | null>(null);
  const [isCreatingBackup, setIsCreatingBackup] = useState<boolean>(false);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const backendInfo = getConnectedBackendInfo();

  const loadBackupList = () => {
    rouletteApiClient
      .listBackups()
      .then(setBackups)
      .catch(() => {});
  };

  useEffect(() => {
    loadBackupList();
    rouletteApiClient
      .getBackendHealth()
      .then(setHealthStatus)
      .catch(() => {});
  }, []);

  const storageUsedMb =
    typeof healthStatus?.storage_used_mb === "number" ? healthStatus.storage_used_mb : null;
  const storageCapMb =
    typeof healthStatus?.storage_cap_mb === "number" ? healthStatus.storage_cap_mb : null;
  const storagePercent =
    storageUsedMb !== null && storageCapMb !== null && storageCapMb > 0
      ? Math.min(100, (storageUsedMb / storageCapMb) * 100)
      : 0;

  const handleCreateDatabaseBackup = async () => {
    setIsCreatingBackup(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const created = await rouletteApiClient.createDatabaseBackup();
      setStatusMessage(`SQLite database backup created: ${created.filename}`);
      loadBackupList();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Database backup failed.");
    } finally {
      setIsCreatingBackup(false);
    }
  };

  const handleCreateScreenshotsBackup = async () => {
    setIsCreatingBackup(true);
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const created = await rouletteApiClient.createScreenshotsBackup();
      setStatusMessage(`Screenshots archive created: ${created.filename}`);
      loadBackupList();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Screenshot backup failed.");
    } finally {
      setIsCreatingBackup(false);
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <h2 className="text-lg font-semibold text-[#E6ECF5]">Settings, Exports & Backups</h2>
        <p className="text-xs text-[#8B98AB]">
          Configure live capture defaults, export CSV/dataset archives, and manage local SQLite
          backups.
        </p>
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

      {/* Cloud Connection & Storage Usage */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-5 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Cloud className="h-4 w-4 text-[#16A34A]" />
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Backend Connection & Screenshot Storage Guard
            </h3>
          </div>
          <span className="rounded border border-[#263040] bg-[#0A0D12] px-2 py-0.5 text-[11px] font-medium text-[#E6ECF5]">
            {backendInfo.label} ·{" "}
            {healthStatus?.auth_enabled ? "Passcode Protected" : "Local Open Mode"}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          <div className="rounded border border-[#263040] bg-[#0A0D12] p-3 text-xs space-y-1">
            <div className="text-[10px] uppercase tracking-wider text-[#8B98AB]">
              Connected API Endpoint
            </div>
            <div className="break-all font-semibold tabular-nums-mono text-[#E6ECF5]">
              {backendInfo.apiBaseUrl || "Relative /api (Local Vite Proxy -> 127.0.0.1:8765)"}
            </div>
          </div>

          <div className="rounded border border-[#263040] bg-[#0A0D12] p-3 text-xs space-y-2">
            <div className="flex items-center justify-between">
              <span className="text-[10px] uppercase tracking-wider text-[#8B98AB]">
                Screenshot Volume Usage
              </span>
              <span className="font-semibold tabular-nums-mono text-[#E6ECF5]">
                {storageUsedMb !== null && storageCapMb !== null
                  ? `${storageUsedMb.toFixed(2)} MB / ${storageCapMb.toFixed(0)} MB`
                  : "Unavailable"}
              </span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded bg-[#1A212C]">
              <div
                className={`h-full transition-all ${
                  storagePercent >= 85
                    ? "bg-[#EF4444]"
                    : storagePercent >= 65
                    ? "bg-[#D97706]"
                    : "bg-[#16A34A]"
                }`}
                style={{ width: `${storagePercent}%` }}
              />
            </div>
            <p className="text-[10px] text-[#8B98AB]">
              When usage reaches the cap, oldest unverified screenshots auto-prune while verified
              learning templates are preserved.
            </p>
          </div>
        </div>
      </div>

      {/* Live Capture Defaults */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-5 space-y-4">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
          Live Screen Capture Defaults
        </h3>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <label className="space-y-1 text-xs">
            <span className="text-[#8B98AB]">Frame Extraction Rate (FPS)</span>
            <input
              type="number"
              min={0.5}
              max={5}
              step={0.5}
              value={captureConfig.fps}
              onChange={(event) => updateCaptureConfig({ fps: Number(event.target.value) })}
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-3 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
            />
            <span className="block text-[10px] text-[#8B98AB]">
              Recommended: 2.0–3.0 FPS for smooth spin detection with minimal CPU load.
            </span>
          </label>

          <label className="space-y-1 text-xs">
            <span className="text-[#8B98AB]">Client Frame-Diff Skip Threshold (0.5–30)</span>
            <input
              type="number"
              min={0.5}
              max={30}
              step={0.5}
              value={captureConfig.frameDiffThreshold}
              onChange={(event) =>
                updateCaptureConfig({ frameDiffThreshold: Number(event.target.value) })
              }
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-3 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
            />
            <span className="block text-[10px] text-[#8B98AB]">
              Frames below this grayscale pixel delta are skipped client-side.
            </span>
          </label>

          <label className="space-y-1 text-xs">
            <span className="text-[#8B98AB]">Stability Frames Window (1–10)</span>
            <input
              type="number"
              min={1}
              max={10}
              value={captureConfig.stabilityFrames}
              onChange={(event) =>
                updateCaptureConfig({ stabilityFrames: Number(event.target.value) })
              }
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-3 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
            />
            <span className="block text-[10px] text-[#8B98AB]">
              Consecutive consistent OCR reads required before locking a spin.
            </span>
          </label>
        </div>

        <label className="flex items-center gap-2 text-xs text-[#E6ECF5]">
          <input
            type="checkbox"
            checked={captureConfig.autoSendFullFrameForRobRun}
            onChange={(event) =>
              updateCaptureConfig({ autoSendFullFrameForRobRun: event.target.checked })
            }
            className="accent-[#16A34A]"
          />
          <span>
            Include downscaled full frame when ROB RUN HUD regions (countdown timer, total bet,
            chips) are calibrated
          </span>
        </label>
      </div>

      {/* Data Export Center */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-5 space-y-3">
        <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
          Data Export Center
        </h3>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
          {[
            { label: "Export Spins CSV", href: "/api/exports/spins.csv", desc: "All recorded spin outcomes" },
            { label: "Export Bets CSV", href: "/api/exports/bets.csv", desc: "Manual bets & P/L ledger" },
            { label: "Export Sessions CSV", href: "/api/exports/sessions.csv", desc: "Session summaries & bankroll" },
            { label: "Labeled Dataset ZIP", href: "/api/exports/dataset.zip", desc: "Verified screenshots + JSON" },
          ].map((item) => (
            <a
              key={item.label}
              href={buildAuthenticatedAssetUrl(item.href)}
              download
              className="flex flex-col justify-between rounded border border-[#263040] bg-[#0A0D12] p-3.5 hover:border-[#4B5563]"
            >
              <div>
                <div className="flex items-center justify-between text-xs font-semibold text-[#E6ECF5]">
                  <span>{item.label}</span>
                  <Download className="h-3.5 w-3.5 text-[#16A34A]" />
                </div>
                <p className="mt-1 text-[11px] text-[#8B98AB]">{item.desc}</p>
              </div>
            </a>
          ))}
        </div>
      </div>

      {/* Backup Center */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-5 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Local Backup Center
            </h3>
            <p className="text-[11px] text-[#8B98AB]">
              Create point-in-time SQLite database snapshots and screenshot archives stored under{" "}
              <span className="tabular-nums-mono">data/backups/</span>.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={isCreatingBackup}
              onClick={handleCreateDatabaseBackup}
              className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110 disabled:opacity-40"
            >
              <Database className="h-3.5 w-3.5" />
              Backup SQLite DB
            </button>
            <button
              type="button"
              disabled={isCreatingBackup}
              onClick={handleCreateScreenshotsBackup}
              className="inline-flex items-center gap-1.5 rounded border border-[#263040] bg-[#1A212C] px-3.5 py-1.5 text-xs font-semibold text-[#E6ECF5] hover:bg-[#263040] disabled:opacity-40"
            >
              <Archive className="h-3.5 w-3.5" />
              Archive Screenshots
            </button>
          </div>
        </div>

        <div className="overflow-hidden rounded border border-[#263040]">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-[#263040] bg-[#1A212C] text-[10px] uppercase tracking-wider text-[#8B98AB]">
                <th className="px-3 py-2">Filename</th>
                <th className="px-3 py-2">Type</th>
                <th className="px-3 py-2">Size</th>
                <th className="px-3 py-2">Created</th>
                <th className="px-3 py-2 text-right">Download</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#263040]">
              {backups.length === 0 ? (
                <tr>
                  <td colSpan={5} className="px-4 py-6 text-center text-[#8B98AB]">
                    No local backups created yet.
                  </td>
                </tr>
              ) : (
                backups.map((backup) => (
                  <tr key={backup.filename} className="bg-[#0A0D12]">
                    <td className="px-3 py-2 tabular-nums-mono text-[#E6ECF5]">
                      {backup.filename}
                    </td>
                    <td className="px-3 py-2 uppercase text-[#8B98AB]">{backup.backup_type}</td>
                    <td className="px-3 py-2 tabular-nums-mono text-[#8B98AB]">
                      {(backup.size_bytes / 1024).toFixed(1)} KB
                    </td>
                    <td className="px-3 py-2 tabular-nums-mono text-[#8B98AB]">
                      {formatTimestampCompact(backup.created_at)}
                    </td>
                    <td className="px-3 py-2 text-right">
                      <a
                        href={buildAuthenticatedAssetUrl(
                          `/api/backups/download/${encodeURIComponent(backup.filename)}`
                        )}
                        download
                        className="inline-flex items-center gap-1 rounded border border-[#263040] bg-[#1A212C] px-2.5 py-1 text-[11px] text-[#E6ECF5] hover:bg-[#263040]"
                      >
                        <Download className="h-3 w-3" />
                        Download
                      </a>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>

      {/* Secure Context & Windows Screen Sharing Notes */}
      <div className="rounded-lg border border-[#263040] bg-[#131820] p-5 space-y-2.5 text-xs text-[#8B98AB]">
        <div className="flex items-center gap-2 text-[#E6ECF5] font-semibold uppercase tracking-wider text-xs">
          <ShieldCheck className="h-4 w-4 text-[#16A34A]" />
          <span>Windows & Browser Secure Context Setup Notes</span>
        </div>
        <ul className="list-disc pl-5 space-y-1.5">
          <li>
            Always open the UI via{" "}
            <span className="tabular-nums-mono text-[#E6ECF5]">http://127.0.0.1:5173</span> or{" "}
            <span className="tabular-nums-mono text-[#E6ECF5]">http://localhost:5173</span> so
            Chromium/Edge/Firefox grants access to{" "}
            <span className="tabular-nums-mono text-[#E6ECF5]">
              navigator.mediaDevices.getDisplayMedia()
            </span>
            .
          </li>
          <li>
            Screen sharing is strictly video-only (<span className="tabular-nums-mono">audio: false</span>)
            and never resumes silently on reload — click <strong>Start Monitoring</strong> manually
            for each live session.
          </li>
          <li>
            If Windows hardware acceleration causes a black captured window for a browser-based
            roulette game, share the specific <strong>Browser Tab</strong> instead of the full
            window, or keep the roulette window visible (not minimized).
          </li>
          <li className="flex items-center gap-1.5">
            <HardDrive className="h-3.5 w-3.5 inline text-[#8B98AB]" />
            <span>
              One-click local startup on Windows:{" "}
              <span className="tabular-nums-mono text-[#E6ECF5]">
                start_roulette_intelligence.bat
              </span>{" "}
              (uses <span className="tabular-nums-mono">backend\.venv\Scripts\python.exe -m uvicorn</span>).
            </span>
          </li>
        </ul>
      </div>
    </div>
  );
};
