import React, { useCallback, useEffect, useState } from "react";
import { Activity } from "lucide-react";
import { NavigationPageId } from "./types/rouletteDomainTypes";
import { LiveMonitoringProvider } from "./context/LiveMonitoringContext";
import { SidebarNavigationLayout } from "./components/SidebarNavigationLayout";
import { PrivateAccessLoginGate } from "./components/PrivateAccessLoginGate";
import { DashboardOverviewPage } from "./pages/DashboardOverviewPage";
import { LiveScreenMonitorPage } from "./pages/LiveScreenMonitorPage";
import { SpinHistoryManagementPage } from "./pages/SpinHistoryManagementPage";
import { StatisticalAnalyticsPage } from "./pages/StatisticalAnalyticsPage";
import { BettingAndBankrollTrackerPage } from "./pages/BettingAndBankrollTrackerPage";
import { SessionManagementPage } from "./pages/SessionManagementPage";
import { LearningCenterDatasetPage } from "./pages/LearningCenterDatasetPage";
import { GameProfileCalibrationPage } from "./pages/GameProfileCalibrationPage";
import { ApplicationSettingsPage } from "./pages/ApplicationSettingsPage";
import {
  clearStoredAuthSession,
  getStoredAuthUsername,
  registerAuthExpiredHandler,
  rouletteApiClient,
} from "./services/rouletteIntelligenceApiClient";

interface AuthGateState {
  isChecking: boolean;
  authEnabled: boolean;
  authenticated: boolean;
  username: string | null;
  expiredNotice: string | null;
}

export const App: React.FC = () => {
  const [activePage, setActivePage] = useState<NavigationPageId>("dashboard");
  const [authState, setAuthState] = useState<AuthGateState>({
    isChecking: true,
    authEnabled: false,
    authenticated: false,
    username: getStoredAuthUsername(),
    expiredNotice: null,
  });

  useEffect(() => {
    let isCancelled = false;

    rouletteApiClient
      .getAuthStatus()
      .then((status) => {
        if (isCancelled) return;
        setAuthState({
          isChecking: false,
          authEnabled: Boolean(status.auth_enabled),
          authenticated: Boolean(status.authenticated),
          username: status.username ?? getStoredAuthUsername(),
          expiredNotice: null,
        });
      })
      .catch(() => {
        if (isCancelled) return;
        setAuthState({
          isChecking: false,
          authEnabled: false,
          authenticated: true,
          username: getStoredAuthUsername(),
          expiredNotice: null,
        });
      });

    const unregister = registerAuthExpiredHandler(() => {
      setAuthState({
        isChecking: false,
        authEnabled: true,
        authenticated: false,
        username: null,
        expiredNotice: "Your session expired or was revoked. Enter the team passcode to sign in again.",
      });
    });

    return () => {
      isCancelled = true;
      unregister();
    };
  }, []);

  const handleAuthenticated = useCallback((username: string) => {
    setAuthState({
      isChecking: false,
      authEnabled: true,
      authenticated: true,
      username,
      expiredNotice: null,
    });
  }, []);

  const handleSignOut = useCallback(async () => {
    await rouletteApiClient.logoutSession();
    clearStoredAuthSession();
    setAuthState((previous) => ({
      isChecking: false,
      authEnabled: previous.authEnabled,
      authenticated: false,
      username: null,
      expiredNotice: null,
    }));
  }, []);

  if (authState.isChecking) {
    return (
      <div className="flex h-screen w-screen items-center justify-center bg-[#0A0D12] text-[#E6ECF5]">
        <div className="flex items-center gap-3 rounded-lg border border-[#263040] bg-[#131820] px-5 py-3.5 text-xs">
          <Activity className="h-4 w-4 animate-pulse text-[#16A34A]" />
          <span className="tracking-wide text-[#8B98AB]">Connecting to ROULETTE INTELLIGENCE...</span>
        </div>
      </div>
    );
  }

  if (authState.authEnabled && !authState.authenticated) {
    return (
      <PrivateAccessLoginGate
        onAuthenticated={handleAuthenticated}
        sessionExpiredNotice={authState.expiredNotice}
      />
    );
  }

  const renderActivePage = () => {
    switch (activePage) {
      case "dashboard":
        return <DashboardOverviewPage onNavigate={setActivePage} />;
      case "live-monitor":
        return <LiveScreenMonitorPage />;
      case "spin-history":
        return <SpinHistoryManagementPage />;
      case "analytics":
        return <StatisticalAnalyticsPage />;
      case "betting-tracker":
        return <BettingAndBankrollTrackerPage />;
      case "sessions":
        return <SessionManagementPage />;
      case "learning-center":
        return <LearningCenterDatasetPage />;
      case "game-profiles":
        return <GameProfileCalibrationPage />;
      case "settings":
        return <ApplicationSettingsPage />;
      default:
        return <DashboardOverviewPage onNavigate={setActivePage} />;
    }
  };

  return (
    <LiveMonitoringProvider>
      <SidebarNavigationLayout
        activePage={activePage}
        onSelectPage={setActivePage}
        authEnabled={authState.authEnabled}
        authenticatedUsername={authState.username}
        onSignOut={handleSignOut}
      >
        {renderActivePage()}
      </SidebarNavigationLayout>
    </LiveMonitoringProvider>
  );
};

export default App;
