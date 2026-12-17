import React, { useState } from "react";
import { NavigationPageId } from "./types/rouletteDomainTypes";
import { LiveMonitoringProvider } from "./context/LiveMonitoringContext";
import { SidebarNavigationLayout } from "./components/SidebarNavigationLayout";
import { DashboardOverviewPage } from "./pages/DashboardOverviewPage";
import { LiveScreenMonitorPage } from "./pages/LiveScreenMonitorPage";
import { SpinHistoryManagementPage } from "./pages/SpinHistoryManagementPage";
import { StatisticalAnalyticsPage } from "./pages/StatisticalAnalyticsPage";
import { BettingAndBankrollTrackerPage } from "./pages/BettingAndBankrollTrackerPage";
import { SessionManagementPage } from "./pages/SessionManagementPage";
import { LearningCenterDatasetPage } from "./pages/LearningCenterDatasetPage";
import { GameProfileCalibrationPage } from "./pages/GameProfileCalibrationPage";
import { ApplicationSettingsPage } from "./pages/ApplicationSettingsPage";

export const App: React.FC = () => {
  const [activePage, setActivePage] = useState<NavigationPageId>("dashboard");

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
      <SidebarNavigationLayout activePage={activePage} onSelectPage={setActivePage}>
        {renderActivePage()}
      </SidebarNavigationLayout>
    </LiveMonitoringProvider>
  );
};

export default App;
