import React, { useState } from "react";
import { Activity, Eye, EyeOff, Lock, Server, User } from "lucide-react";
import {
  getConnectedBackendInfo,
  getStoredAuthUsername,
  rouletteApiClient,
  storeAuthSession,
} from "../services/rouletteIntelligenceApiClient";

interface PrivateAccessLoginGateProps {
  onAuthenticated: (username: string) => void;
  sessionExpiredNotice?: string | null;
}

export const PrivateAccessLoginGate: React.FC<PrivateAccessLoginGateProps> = ({
  onAuthenticated,
  sessionExpiredNotice,
}) => {
  const [displayNameInput, setDisplayNameInput] = useState<string>(
    () => getStoredAuthUsername() ?? ""
  );
  const [passcodeInput, setPasscodeInput] = useState<string>("");
  const [showPasscode, setShowPasscode] = useState<boolean>(false);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [loginError, setLoginError] = useState<string | null>(null);

  const backendInfo = getConnectedBackendInfo();

  const handleSubmitLogin = async (event: React.FormEvent) => {
    event.preventDefault();
    const trimmedPasscode = passcodeInput.trim();
    if (!trimmedPasscode) {
      setLoginError("Enter the team passcode to continue.");
      return;
    }

    setIsSubmitting(true);
    setLoginError(null);
    try {
      const response = await rouletteApiClient.loginWithPasscode({
        passcode: trimmedPasscode,
        display_name: displayNameInput.trim() || undefined,
      });
      const resolvedUsername = response.username || displayNameInput.trim() || "member";
      storeAuthSession(response.token, resolvedUsername);
      onAuthenticated(resolvedUsername);
    } catch (error) {
      setLoginError(
        error instanceof Error
          ? error.message
          : "Authentication failed. Verify your passcode and try again."
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="flex min-h-screen w-screen items-center justify-center bg-[#0A0D12] px-4 text-[#E6ECF5]">
      <div className="w-full max-w-md rounded-lg border border-[#263040] bg-[#131820] shadow-2xl">
        <div className="border-b border-[#263040] px-6 py-5">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded border border-[#263040] bg-[#1A212C]">
              <Activity className="h-5 w-5 text-[#16A34A]" />
            </div>
            <div>
              <h1 className="text-sm font-bold tracking-[0.14em] text-[#E6ECF5]">
                ROULETTE INTELLIGENCE
              </h1>
              <p className="text-[11px] text-[#8B98AB]">
                Private Friends-Only Workspace · Passcode Protected
              </p>
            </div>
          </div>
        </div>

        <form onSubmit={handleSubmitLogin} className="space-y-4 px-6 py-5">
          {sessionExpiredNotice && !loginError && (
            <div className="rounded border border-[#D97706]/50 bg-[#D97706]/10 px-3 py-2 text-xs text-[#D97706]">
              {sessionExpiredNotice}
            </div>
          )}

          {loginError && (
            <div className="rounded border border-[#EF4444]/50 bg-[#EF4444]/10 px-3 py-2 text-xs text-[#EF4444]">
              {loginError}
            </div>
          )}

          <label className="block space-y-1.5 text-xs">
            <span className="flex items-center gap-1.5 text-[#8B98AB]">
              <User className="h-3.5 w-3.5" />
              Display Name (Optional)
            </span>
            <input
              type="text"
              value={displayNameInput}
              onChange={(event) => setDisplayNameInput(event.target.value)}
              placeholder="e.g. Alex, Sam, TableHost"
              autoComplete="username"
              maxLength={48}
              className="w-full rounded border border-[#263040] bg-[#0A0D12] px-3 py-2 text-xs text-[#E6ECF5] placeholder-[#4B5563] focus:border-[#16A34A] focus:outline-none"
            />
          </label>

          <label className="block space-y-1.5 text-xs">
            <span className="flex items-center gap-1.5 text-[#8B98AB]">
              <Lock className="h-3.5 w-3.5" />
              Team Passcode
            </span>
            <div className="relative">
              <input
                type={showPasscode ? "text" : "password"}
                value={passcodeInput}
                onChange={(event) => setPasscodeInput(event.target.value)}
                placeholder="Enter shared team passcode"
                autoComplete="current-password"
                autoFocus
                className="w-full rounded border border-[#263040] bg-[#0A0D12] py-2 pl-3 pr-10 text-xs text-[#E6ECF5] placeholder-[#4B5563] focus:border-[#16A34A] focus:outline-none"
              />
              <button
                type="button"
                onClick={() => setShowPasscode((previous) => !previous)}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-1 text-[#8B98AB] hover:text-[#E6ECF5]"
                aria-label={showPasscode ? "Hide passcode" : "Show passcode"}
              >
                {showPasscode ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
              </button>
            </div>
          </label>

          <button
            type="submit"
            disabled={isSubmitting}
            className="w-full rounded bg-[#16A34A] px-4 py-2.5 text-xs font-semibold tracking-wide text-white hover:brightness-110 disabled:opacity-50"
          >
            {isSubmitting ? "Verifying Access..." : "Unlock Workspace"}
          </button>

          <div className="flex items-center justify-between border-t border-[#263040] pt-3 text-[11px] text-[#8B98AB]">
            <span className="inline-flex items-center gap-1.5">
              <Server className="h-3.5 w-3.5 text-[#16A34A]" />
              {backendInfo.label}
            </span>
            <span className="tabular-nums-mono text-[#E6ECF5]">{backendInfo.hostDisplay}</span>
          </div>
        </form>
      </div>
    </div>
  );
};
