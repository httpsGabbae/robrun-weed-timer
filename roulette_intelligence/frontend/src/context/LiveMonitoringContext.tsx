import React, {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  AutoRecalledScreenLayoutNotice,
  DetectionModeType,
  GameProfileRecord,
  LiveCaptureConfiguration,
  NormalizedRegionBox,
  RecognitionEventLogEntry,
  RecognitionProcessFrameResponse,
  RobRunRegionKey,
  RouletteSessionRecord,
  RouletteSpinRecord,
  TemplateBankSummary,
} from "../types/rouletteDomainTypes";
import {
  computeDollyTableCropBounds,
  DEFAULT_ROBRUN_TABLE_QUAD,
  normalizeTableQuad,
} from "../components/InteractiveTableQuadCalibrator";
import {
  buildLiveWebSocketUrl,
  DEFAULT_CAPTURE_FPS,
  getConnectedBackendInfo,
  IS_REMOTE_CLOUD_API,
  notifyAuthExpired,
  rouletteApiClient,
} from "../services/rouletteIntelligenceApiClient";

const CAPTURE_CONFIG_STORAGE_KEY = "roulette_intelligence_capture_config_v1";
const DRAFT_CALIBRATION_STORAGE_PREFIX = "roulette_intelligence_draft_calibration_v1_";

interface PersistedDraftCalibration {
  regions?: Partial<Record<RobRunRegionKey, NormalizedRegionBox>>;
  detectionMode?: DetectionModeType;
  tableQuad?: [number, number][];
  zeroColumnRatio?: number;
}

function loadSavedDraftCalibration(profileId: number): PersistedDraftCalibration | null {
  try {
    const raw = localStorage.getItem(`${DRAFT_CALIBRATION_STORAGE_PREFIX}${profileId}`);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as PersistedDraftCalibration;
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch {
    return null;
  }
}

function persistDraftCalibration(profileId: number | undefined, draft: PersistedDraftCalibration): void {
  if (!profileId) return;
  try {
    localStorage.setItem(`${DRAFT_CALIBRATION_STORAGE_PREFIX}${profileId}`, JSON.stringify(draft));
  } catch {
    // Ignore storage quota errors
  }
}

const DEFAULT_CAPTURE_CONFIG: LiveCaptureConfiguration = {
  fps: DEFAULT_CAPTURE_FPS,
  frameDiffThreshold: 3.5,
  stabilityFrames: 3,
  autoSendFullFrameForRobRun: !IS_REMOTE_CLOUD_API,
};

function loadSavedCaptureConfig(): LiveCaptureConfiguration {
  try {
    const raw = localStorage.getItem(CAPTURE_CONFIG_STORAGE_KEY);
    if (!raw) return DEFAULT_CAPTURE_CONFIG;
    const parsed = JSON.parse(raw) as Partial<LiveCaptureConfiguration>;
    return {
      fps: typeof parsed.fps === "number" ? Math.min(5, Math.max(0.5, parsed.fps)) : DEFAULT_CAPTURE_CONFIG.fps,
      frameDiffThreshold:
        typeof parsed.frameDiffThreshold === "number"
          ? Math.min(30, Math.max(0.5, parsed.frameDiffThreshold))
          : DEFAULT_CAPTURE_CONFIG.frameDiffThreshold,
      stabilityFrames:
        typeof parsed.stabilityFrames === "number"
          ? Math.min(10, Math.max(1, Math.round(parsed.stabilityFrames)))
          : DEFAULT_CAPTURE_CONFIG.stabilityFrames,
      autoSendFullFrameForRobRun:
        typeof parsed.autoSendFullFrameForRobRun === "boolean"
          ? parsed.autoSendFullFrameForRobRun
          : DEFAULT_CAPTURE_CONFIG.autoSendFullFrameForRobRun,
    };
  } catch {
    return DEFAULT_CAPTURE_CONFIG;
  }
}

export function extractProfileRegions(
  profile: GameProfileRecord | null
): Partial<Record<RobRunRegionKey, NormalizedRegionBox>> {
  if (!profile) return {};
  const regions: Partial<Record<RobRunRegionKey, NormalizedRegionBox>> = {
    winning_number: {
      x: profile.region_x,
      y: profile.region_y,
      width: profile.region_width,
      height: profile.region_height,
    },
  };

  const savedRegions: Partial<Record<RobRunRegionKey, NormalizedRegionBox>> = {
    ...(profile.recognition_settings?.secondary_regions ?? {}),
    ...(profile.recognition_settings?.robrun_regions ?? {}),
    ...(profile.recognition_settings?.regions ?? {}),
  };
  (Object.keys(savedRegions) as RobRunRegionKey[]).forEach((regionKey) => {
    const candidate = savedRegions[regionKey];
    if (
      regionKey !== "winning_number" &&
      candidate &&
      typeof candidate.x === "number" &&
      typeof candidate.y === "number" &&
      typeof candidate.width === "number" &&
      typeof candidate.height === "number"
    ) {
      regions[regionKey] = { ...candidate };
    }
  });

  return regions;
}

export function extractProfileDetectionMode(profile: GameProfileRecord | null): DetectionModeType {
  const configuredMode = profile?.recognition_settings?.detection_mode;
  if (configuredMode === "dolly_marker" || configuredMode === "ocr_badge") {
    return configuredMode;
  }
  if (profile?.game_identifier === "robrun_roulette") {
    return "dolly_marker";
  }
  return "ocr_badge";
}

export function extractProfileTableQuad(profile: GameProfileRecord | null): [number, number][] {
  return normalizeTableQuad(profile?.recognition_settings?.table_quad);
}

export function extractProfileZeroColumnRatio(profile: GameProfileRecord | null): number {
  const rawRatio = profile?.recognition_settings?.zero_column_ratio;
  if (typeof rawRatio === "number" && Number.isFinite(rawRatio) && rawRatio > 0) {
    return Math.max(0.2, Math.min(2.0, rawRatio));
  }
  return 1.0;
}

export type WebSocketHealthStatus = "connected" | "connecting" | "disconnected";

interface PendingConfirmationItem {
  id: string;
  detectedNumber: string | null;
  confidence: number;
  recognitionLogId: number | null;
  learningSampleId: number | null;
  spinId: number | null;
  screenshotPath: string | null;
  timestamp: string;
}

interface LiveMonitoringContextValue {
  profiles: GameProfileRecord[];
  sessions: RouletteSessionRecord[];
  activeProfile: GameProfileRecord | null;
  activeSession: RouletteSessionRecord | null;
  setActiveProfileId: (profileId: number) => void;
  setActiveSessionId: (sessionId: number) => void;
  refreshProfilesAndSessions: () => Promise<void>;
  backendReachable: boolean;
  backendErrorMessage: string | null;
  websocketStatus: WebSocketHealthStatus;
  mediaStream: MediaStream | null;
  isMonitoring: boolean;
  screenShareError: string | null;
  captureConfig: LiveCaptureConfiguration;
  updateCaptureConfig: (nextConfig: Partial<LiveCaptureConfiguration>) => void;
  draftRegions: Partial<Record<RobRunRegionKey, NormalizedRegionBox>>;
  setDraftRegionBox: (regionKey: RobRunRegionKey, box: NormalizedRegionBox) => void;
  draftDetectionMode: DetectionModeType;
  setDraftDetectionMode: (mode: DetectionModeType) => void;
  draftTableQuad: [number, number][];
  setDraftTableQuad: (quad: [number, number][]) => void;
  draftZeroColumnRatio: number;
  setDraftZeroColumnRatio: (ratio: number) => void;
  saveDraftCalibrationToProfile: () => Promise<void>;
  liveVideoDimensions: { width: number; height: number };
  setLiveVideoDimensions: (width: number, height: number) => void;
  autoRecalledLayoutNotice: AutoRecalledScreenLayoutNotice | null;
  templateBankSummary: TemplateBankSummary | null;
  refreshTemplateBankSummary: () => Promise<void>;
  croppedPreviewDataUrl: string | null;
  latestRecognition: RecognitionProcessFrameResponse | null;
  lastActionableRecognition: RecognitionProcessFrameResponse | null;
  recentDetectedSpins: RouletteSpinRecord[];
  pendingConfirmations: PendingConfirmationItem[];
  eventLog: RecognitionEventLogEntry[];
  clearEventLog: () => void;
  skippedUnchangedFrameCount: number;
  sentFrameCount: number;
  startScreenMonitoring: () => Promise<void>;
  stopScreenMonitoring: (reason?: string) => void;
  testRecognitionOnCurrentCrop: () => Promise<RecognitionProcessFrameResponse | null>;
  forceCaptureSpin: () => Promise<RecognitionProcessFrameResponse | null>;
  confirmPendingOrLatestResult: (overrideItem?: PendingConfirmationItem) => Promise<void>;
  correctPendingOrLatestResult: (
    correctedNumber: string,
    overrideItem?: PendingConfirmationItem
  ) => Promise<void>;
  resetLiveDetectorState: () => Promise<void>;
  dataRefreshToken: number;
  triggerGlobalDataRefresh: () => void;
}

const LiveMonitoringContext = createContext<LiveMonitoringContextValue | null>(null);

export const LiveMonitoringProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [profiles, setProfiles] = useState<GameProfileRecord[]>([]);
  const [sessions, setSessions] = useState<RouletteSessionRecord[]>([]);
  const [activeProfileId, setActiveProfileIdState] = useState<number | null>(null);
  const [activeSessionId, setActiveSessionIdState] = useState<number | null>(null);
  const [backendReachable, setBackendReachable] = useState<boolean>(true);
  const [backendErrorMessage, setBackendErrorMessage] = useState<string | null>(null);
  const [websocketStatus, setWebsocketStatus] = useState<WebSocketHealthStatus>("disconnected");

  const [mediaStream, setMediaStream] = useState<MediaStream | null>(null);
  const [screenShareError, setScreenShareError] = useState<string | null>(null);
  const [captureConfig, setCaptureConfig] = useState<LiveCaptureConfiguration>(loadSavedCaptureConfig);
  const [draftRegions, setDraftRegions] = useState<
    Partial<Record<RobRunRegionKey, NormalizedRegionBox>>
  >({});
  const [draftDetectionMode, setDraftDetectionModeState] =
    useState<DetectionModeType>("dolly_marker");
  const [draftTableQuad, setDraftTableQuadState] = useState<[number, number][]>(() =>
    DEFAULT_ROBRUN_TABLE_QUAD.map(([x, y]) => [x, y])
  );
  const [draftZeroColumnRatio, setDraftZeroColumnRatioState] = useState<number>(1.0);
  const [liveVideoDimensions, setLiveVideoDimensionsState] = useState<{
    width: number;
    height: number;
  }>({ width: 0, height: 0 });
  const [autoRecalledLayoutNotice, setAutoRecalledLayoutNotice] =
    useState<AutoRecalledScreenLayoutNotice | null>(null);
  const [templateBankSummary, setTemplateBankSummary] =
    useState<TemplateBankSummary | null>(null);
  const [croppedPreviewDataUrl, setCroppedPreviewDataUrl] = useState<string | null>(null);
  const [latestRecognition, setLatestRecognition] =
    useState<RecognitionProcessFrameResponse | null>(null);
  const [lastActionableRecognition, setLastActionableRecognition] =
    useState<RecognitionProcessFrameResponse | null>(null);
  const [recentDetectedSpins, setRecentDetectedSpins] = useState<RouletteSpinRecord[]>([]);
  const [pendingConfirmations, setPendingConfirmations] = useState<PendingConfirmationItem[]>([]);
  const [eventLog, setEventLog] = useState<RecognitionEventLogEntry[]>([]);
  const [skippedUnchangedFrameCount, setSkippedUnchangedFrameCount] = useState<number>(0);
  const [sentFrameCount, setSentFrameCount] = useState<number>(0);
  const [dataRefreshToken, setDataRefreshToken] = useState<number>(0);

  const hiddenVideoRef = useRef<HTMLVideoElement | null>(null);
  const cropCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const fullFrameCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const diffCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const previousDiffPixelsRef = useRef<Uint8ClampedArray | null>(null);
  const stabilizationFramesRemainingRef = useRef<number>(0);
  const lastFrameSentAtRef = useRef<number>(0);
  const isEnsuringSessionRef = useRef<boolean>(false);
  const latestDetectorStateRef = useRef<string>("IDLE");
  const lastAutoMatchKeyRef = useRef<string | null>(null);
  const lastHydratedProfileIdRef = useRef<number | null>(null);
  const hasUnsavedCalibrationEditsRef = useRef<boolean>(false);
  const isFrameInFlightRef = useRef<boolean>(false);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const activeProfileRef = useRef<GameProfileRecord | null>(null);
  const activeSessionRef = useRef<RouletteSessionRecord | null>(null);
  const draftRegionsRef = useRef<Partial<Record<RobRunRegionKey, NormalizedRegionBox>>>({});
  const draftDetectionModeRef = useRef<DetectionModeType>(draftDetectionMode);
  const draftTableQuadRef = useRef<[number, number][]>(draftTableQuad);
  const draftZeroColumnRatioRef = useRef<number>(draftZeroColumnRatio);
  const captureConfigRef = useRef<LiveCaptureConfiguration>(captureConfig);

  const appendEventLog = useCallback(
    (
      level: RecognitionEventLogEntry["level"],
      eventType: string,
      message: string,
      detectedNumber?: string | null,
      confidence?: number | null
    ) => {
      const entry: RecognitionEventLogEntry = {
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
        timestamp: new Date().toISOString(),
        level,
        eventType,
        message,
        detectedNumber,
        confidence,
      };
      setEventLog((previous) => [entry, ...previous].slice(0, 150));
    },
    []
  );

  const triggerGlobalDataRefresh = useCallback(() => {
    setDataRefreshToken((previous) => previous + 1);
  }, []);

  const activeProfile = useMemo(
    () => profiles.find((item) => item.id === activeProfileId) ?? profiles[0] ?? null,
    [profiles, activeProfileId]
  );

  const activeSession = useMemo(
    () =>
      sessions.find((item) => item.id === activeSessionId) ??
      sessions.find((item) => item.status === "active") ??
      sessions[0] ??
      null,
    [sessions, activeSessionId]
  );

  useEffect(() => {
    activeProfileRef.current = activeProfile;
  }, [activeProfile]);

  useEffect(() => {
    activeSessionRef.current = activeSession;
  }, [activeSession]);

  useEffect(() => {
    draftRegionsRef.current = draftRegions;
  }, [draftRegions]);

  useEffect(() => {
    draftDetectionModeRef.current = draftDetectionMode;
  }, [draftDetectionMode]);

  useEffect(() => {
    draftTableQuadRef.current = draftTableQuad;
  }, [draftTableQuad]);

  useEffect(() => {
    draftZeroColumnRatioRef.current = draftZeroColumnRatio;
  }, [draftZeroColumnRatio]);

  useEffect(() => {
    captureConfigRef.current = captureConfig;
  }, [captureConfig]);

  // Only hydrate calibration drafts when switching to a different profile (never on updated_at refresh
  // after spin confirmation or dolly color learning, which previously reset the user's dragged box!).
  useEffect(() => {
    if (!activeProfile) return;
    if (lastHydratedProfileIdRef.current === activeProfile.id) {
      return;
    }
    lastHydratedProfileIdRef.current = activeProfile.id;
    hasUnsavedCalibrationEditsRef.current = false;

    const cachedDraft = loadSavedDraftCalibration(activeProfile.id);
    const baseRegions = extractProfileRegions(activeProfile);
    const baseMode = extractProfileDetectionMode(activeProfile);
    const baseQuad = extractProfileTableQuad(activeProfile);
    const baseZeroRatio = extractProfileZeroColumnRatio(activeProfile);

    setDraftRegions(cachedDraft?.regions ? { ...baseRegions, ...cachedDraft.regions } : baseRegions);
    setDraftDetectionModeState(
      cachedDraft?.detectionMode === "dolly_marker" || cachedDraft?.detectionMode === "ocr_badge"
        ? cachedDraft.detectionMode
        : baseMode
    );
    setDraftTableQuadState(
      Array.isArray(cachedDraft?.tableQuad) && cachedDraft.tableQuad.length === 4
        ? normalizeTableQuad(cachedDraft.tableQuad)
        : baseQuad
    );
    setDraftZeroColumnRatioState(
      typeof cachedDraft?.zeroColumnRatio === "number" && cachedDraft.zeroColumnRatio > 0
        ? Math.max(0.2, Math.min(2.0, cachedDraft.zeroColumnRatio))
        : baseZeroRatio
    );
    previousDiffPixelsRef.current = null;
  }, [activeProfile?.id]);

  const refreshProfilesAndSessions = useCallback(async () => {
    try {
      const [fetchedProfiles, fetchedSessions] = await Promise.all([
        rouletteApiClient.listProfiles(),
        rouletteApiClient.listSessions(),
      ]);
      setProfiles(fetchedProfiles);
      setSessions(fetchedSessions);
      setBackendReachable(true);
      setBackendErrorMessage(null);

      setActiveProfileIdState((previous) => {
        if (previous && fetchedProfiles.some((item) => item.id === previous)) return previous;
        return fetchedProfiles[0]?.id ?? null;
      });
      setActiveSessionIdState((previous) => {
        if (previous && fetchedSessions.some((item) => item.id === previous)) return previous;
        const active = fetchedSessions.find((item) => item.status === "active");
        return active?.id ?? fetchedSessions[0]?.id ?? null;
      });
    } catch (error) {
      setBackendReachable(false);
      const backendInfo = getConnectedBackendInfo();
      setBackendErrorMessage(
        error instanceof Error
          ? error.message
          : `Cannot reach backend API at ${backendInfo.hostDisplay}`
      );
    }
  }, []);

  const refreshTemplateBankSummary = useCallback(async () => {
    const profileId = activeProfileRef.current?.id;
    try {
      const summary = await rouletteApiClient.getTemplateBankSummary(profileId);
      setTemplateBankSummary(summary);
    } catch {
      // Keep existing summary if endpoint is temporarily unreachable
    }
  }, []);

  useEffect(() => {
    refreshProfilesAndSessions();
  }, [refreshProfilesAndSessions, dataRefreshToken]);

  useEffect(() => {
    refreshTemplateBankSummary();
  }, [activeProfile?.id, dataRefreshToken, refreshTemplateBankSummary]);

  const tryAutoRecallScreenLayout = useCallback(
    async (profileId: number, width: number, height: number) => {
      if (profileId <= 0 || width <= 0 || height <= 0) return;
      const streamId = mediaStreamRef.current?.id ?? "nostream";
      const matchKey = `${profileId}:${width}x${height}:${streamId}`;
      if (lastAutoMatchKeyRef.current === matchKey) return;
      lastAutoMatchKeyRef.current = matchKey;

      try {
        const matchResponse = await rouletteApiClient.matchScreenLayout(profileId, width, height);
        if (!matchResponse.matched || !matchResponse.layout) {
          setAutoRecalledLayoutNotice(null);
          return;
        }

        const matchedLayout = matchResponse.layout;
        const recalledRegions: Partial<Record<RobRunRegionKey, NormalizedRegionBox>> = {
          ...(matchedLayout.secondary_regions ?? {}),
          winning_number: {
            x: matchedLayout.region_x,
            y: matchedLayout.region_y,
            width: matchedLayout.region_width,
            height: matchedLayout.region_height,
          },
        };
        setDraftRegions(recalledRegions);
        const recalledQuad =
          Array.isArray(matchedLayout.table_quad) && matchedLayout.table_quad.length === 4
            ? normalizeTableQuad(matchedLayout.table_quad)
            : null;
        if (recalledQuad) {
          setDraftTableQuadState(recalledQuad);
        }
        const recalledZeroRatio =
          typeof matchedLayout.zero_column_ratio === "number" &&
          Number.isFinite(matchedLayout.zero_column_ratio) &&
          matchedLayout.zero_column_ratio > 0
            ? matchedLayout.zero_column_ratio
            : null;
        if (recalledZeroRatio !== null) {
          setDraftZeroColumnRatioState(recalledZeroRatio);
        }
        const recalledDetectionMode =
          matchedLayout.detection_mode === "dolly_marker" ||
          matchedLayout.detection_mode === "ocr_badge"
            ? matchedLayout.detection_mode
            : null;
        if (recalledDetectionMode) {
          setDraftDetectionModeState(recalledDetectionMode);
        }
        previousDiffPixelsRef.current = null;

        // Sync recalled table quad/mode to the active backend profile so dolly homography matches immediately
        if (recalledQuad && activeProfileRef.current?.id === profileId) {
          const currentSavedQuad = extractProfileTableQuad(activeProfileRef.current);
          const currentSavedMode = extractProfileDetectionMode(activeProfileRef.current);
          const quadChanged = JSON.stringify(currentSavedQuad) !== JSON.stringify(recalledQuad);
          const modeChanged =
            recalledDetectionMode !== null && recalledDetectionMode !== currentSavedMode;
          if (quadChanged || modeChanged) {
            rouletteApiClient
              .updateProfile(profileId, {
                recognition_settings: {
                  table_quad: recalledQuad,
                  ...(recalledZeroRatio !== null ? { zero_column_ratio: recalledZeroRatio } : {}),
                  ...(recalledDetectionMode ? { detection_mode: recalledDetectionMode } : {}),
                },
              })
              .then((syncedProfile) => {
                setProfiles((previous) =>
                  previous.map((item) => (item.id === syncedProfile.id ? syncedProfile : item))
                );
              })
              .catch(() => {});
          }
        }

        setAutoRecalledLayoutNotice({
          streamWidth: width,
          streamHeight: height,
          matchedWidth: matchedLayout.screen_width,
          matchedHeight: matchedLayout.screen_height,
          matchType: matchResponse.match_type,
          sourceLabel: matchedLayout.source_label ?? null,
        });

        appendEventLog(
          "success",
          "layout_auto_recalled",
          `Auto-recalled ${matchResponse.match_type} screen layout for ${width}×${height}px.`
        );
      } catch {
        // Non-fatal: fall back to current profile coordinates
      }
    },
    [appendEventLog]
  );

  useEffect(() => {
    if (
      mediaStream &&
      activeProfile?.id &&
      liveVideoDimensions.width > 0 &&
      liveVideoDimensions.height > 0
    ) {
      tryAutoRecallScreenLayout(
        activeProfile.id,
        liveVideoDimensions.width,
        liveVideoDimensions.height
      );
    }
  }, [
    mediaStream,
    activeProfile?.id,
    liveVideoDimensions.width,
    liveVideoDimensions.height,
    tryAutoRecallScreenLayout,
  ]);

  useEffect(() => {
    if (!activeSession) {
      setRecentDetectedSpins([]);
      return;
    }
    rouletteApiClient
      .listSpins({ session_id: activeSession.id, limit: 20 })
      .then((spins) => setRecentDetectedSpins(spins))
      .catch(() => {});
  }, [activeSession?.id, dataRefreshToken]);

  // Persistent WebSocket /ws/live connection with 25s ping heartbeat and automatic reconnect
  useEffect(() => {
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let heartbeatTimer: number | null = null;
    let isDisposed = false;

    const clearHeartbeat = () => {
      if (heartbeatTimer !== null) {
        window.clearInterval(heartbeatTimer);
        heartbeatTimer = null;
      }
    };

    const connectWebSocket = () => {
      if (isDisposed) return;
      clearHeartbeat();
      setWebsocketStatus("connecting");
      const wsUrl = buildLiveWebSocketUrl();

      try {
        socket = new WebSocket(wsUrl);
      } catch {
        setWebsocketStatus("disconnected");
        return;
      }

      socket.onopen = () => {
        if (isDisposed) return;
        setWebsocketStatus("connected");
        setBackendReachable(true);
        appendEventLog("info", "ws_connected", "Live telemetry WebSocket connected.");
        heartbeatTimer = window.setInterval(() => {
          if (socket && socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: "ping" }));
          }
        }, 25000);
      };

      socket.onmessage = (messageEvent) => {
        if (isDisposed) return;
        try {
          const envelope = JSON.parse(messageEvent.data as string) as Record<string, unknown>;
          const eventType = String(
            envelope.event_type ?? envelope.event ?? envelope.type ?? "event"
          );
          const eventData = (envelope.payload ?? envelope.data ?? envelope) as Record<
            string,
            unknown
          >;

          if (eventType === "pong") {
            return;
          }
          if (eventType === "ping") {
            if (socket && socket.readyState === WebSocket.OPEN) {
              socket.send(JSON.stringify({ type: "pong" }));
            }
            return;
          }

          if (eventType === "template_bank_updated") {
            const totalTemplates = Number(eventData.total_templates ?? 0);
            const coveredCount = Number(
              eventData.covered_count ??
                (Array.isArray(eventData.covered_numbers) ? eventData.covered_numbers.length : 0)
            );
            appendEventLog(
              "success",
              "template_bank_updated",
              `Continuous template bank updated (${totalTemplates} templates across ${coveredCount} numbers).`
            );
            refreshTemplateBankSummary();
          } else if (eventType === "spin_recorded" || eventType === "new_spin" || eventType === "spin_updated") {
            const spinObj = (eventData.spin ?? eventData) as Record<string, unknown>;
            const winningNumber = String(spinObj.winning_number ?? eventData.detected_number ?? "");
            appendEventLog(
              "success",
              eventType,
              `Spin ${eventType === "spin_updated" ? "updated" : "recorded"}: #${winningNumber}`,
              winningNumber,
              typeof spinObj.confidence === "number" ? spinObj.confidence : null
            );
            triggerGlobalDataRefresh();
          } else if (eventType === "spin_deleted" || eventType === "session_updated" || eventType === "bet_updated") {
            triggerGlobalDataRefresh();
          } else if (eventType === "recognition_error" || eventType === "error") {
            const warnings = Array.isArray(eventData.warnings) ? eventData.warnings.join("; ") : "";
            appendEventLog(
              "error",
              eventType,
              String(
                eventData.message ??
                  eventData.detail ??
                  warnings ??
                  eventData.validation_status ??
                  "Recognition pipeline error"
              )
            );
          } else if (eventType === "dataset_progress" || eventType === "learning_progress") {
            const verifiedCount = Number(eventData.verified_count ?? 0);
            appendEventLog(
              "info",
              eventType,
              `Learning dataset updated: ${verifiedCount} / 100 verified samples`
            );
            triggerGlobalDataRefresh();
          } else if (eventType === "recognition_update") {
            const decision = (eventData.lifecycle_decision ?? {}) as Record<string, unknown>;
            const recognition = (eventData.recognition ?? {}) as Record<string, unknown>;
            if (decision.requires_confirmation && decision.detected_number) {
              appendEventLog(
                "warning",
                eventType,
                `Confirmation requested for number ${String(decision.detected_number)}`,
                String(decision.detected_number),
                typeof recognition.confidence === "number" ? recognition.confidence : null
              );
            }
          }
        } catch {
          // Ignore non-JSON heartbeat frames
        }
      };

      socket.onerror = () => {
        if (isDisposed) return;
        setWebsocketStatus("disconnected");
      };

      socket.onclose = (closeEvent) => {
        clearHeartbeat();
        if (isDisposed) return;
        setWebsocketStatus("disconnected");
        if (closeEvent.code === 4401) {
          notifyAuthExpired();
          return;
        }
        reconnectTimer = window.setTimeout(connectWebSocket, 3000);
      };
    };

    connectWebSocket();

    return () => {
      isDisposed = true;
      clearHeartbeat();
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (socket && socket.readyState <= WebSocket.OPEN) {
        socket.close();
      }
    };
  }, [appendEventLog, triggerGlobalDataRefresh, refreshTemplateBankSummary]);

  const stopScreenMonitoring = useCallback(
    (reason = "Stopped by user") => {
      const currentStream = mediaStreamRef.current;
      if (currentStream) {
        currentStream.getTracks().forEach((track) => {
          track.onended = null;
          track.stop();
        });
        mediaStreamRef.current = null;
      }
      if (hiddenVideoRef.current) {
        hiddenVideoRef.current.onloadedmetadata = null;
        hiddenVideoRef.current.srcObject = null;
      }
      previousDiffPixelsRef.current = null;
      stabilizationFramesRemainingRef.current = 0;
      lastAutoMatchKeyRef.current = null;
      setMediaStream(null);
      setLiveVideoDimensionsState({ width: 0, height: 0 });
      setAutoRecalledLayoutNotice(null);
      appendEventLog("info", "monitoring_stopped", `Screen monitoring stopped (${reason}).`);
    },
    [appendEventLog]
  );

  const captureCurrentCroppedAndFullFrames = useCallback(
    (options?: { allowFullFrame?: boolean }): {
      croppedBase64: string;
      fullBase64: string | null;
      cropBounds: NormalizedRegionBox | null;
      detectionMode: DetectionModeType;
      videoWidth: number;
      videoHeight: number;
      diffScore: number;
      significantChangedPixels: number;
    } | null => {
      const videoNode = hiddenVideoRef.current;
      if (
        !videoNode ||
        videoNode.readyState < 2 ||
        videoNode.videoWidth === 0 ||
        videoNode.videoHeight === 0
      ) {
        return null;
      }

      const videoWidth = videoNode.videoWidth;
      const videoHeight = videoNode.videoHeight;
      const currentDetectionMode = draftDetectionModeRef.current;

      if (!cropCanvasRef.current) {
        cropCanvasRef.current = document.createElement("canvas");
      }
      const cropCanvas = cropCanvasRef.current;

      let sourceX = 0;
      let sourceY = 0;
      let sourceW = 0;
      let sourceH = 0;
      let actualCropBounds: NormalizedRegionBox | null = null;
      let jpegQuality = 0.82;

      if (currentDetectionMode === "dolly_marker") {
        const rawTableBounds = computeDollyTableCropBounds(
          draftTableQuadRef.current,
          draftZeroColumnRatioRef.current
        );
        sourceX = Math.max(0, Math.floor(rawTableBounds.x * videoWidth));
        sourceY = Math.max(0, Math.floor(rawTableBounds.y * videoHeight));
        sourceW = Math.max(
          16,
          Math.min(videoWidth - sourceX, Math.ceil(rawTableBounds.width * videoWidth))
        );
        sourceH = Math.max(
          16,
          Math.min(videoHeight - sourceY, Math.ceil(rawTableBounds.height * videoHeight))
        );
        actualCropBounds = {
          x: sourceX / videoWidth,
          y: sourceY / videoHeight,
          width: sourceW / videoWidth,
          height: sourceH / videoHeight,
        };

        const maxDollyCropWidth = 960;
        const scale = sourceW > maxDollyCropWidth ? maxDollyCropWidth / sourceW : 1;
        cropCanvas.width = Math.max(16, Math.round(sourceW * scale));
        cropCanvas.height = Math.max(16, Math.round(sourceH * scale));
        jpegQuality = 0.8;
      } else {
        const winningRegion = draftRegionsRef.current.winning_number ?? {
          x: 0.42,
          y: 0.05,
          width: 0.16,
          height: 0.14,
        };
        sourceX = Math.max(0, Math.floor(winningRegion.x * videoWidth));
        sourceY = Math.max(0, Math.floor(winningRegion.y * videoHeight));
        sourceW = Math.max(
          8,
          Math.min(videoWidth - sourceX, Math.floor(winningRegion.width * videoWidth))
        );
        sourceH = Math.max(
          8,
          Math.min(videoHeight - sourceY, Math.floor(winningRegion.height * videoHeight))
        );
        cropCanvas.width = sourceW;
        cropCanvas.height = sourceH;
      }

      const cropCtx = cropCanvas.getContext("2d", { willReadFrequently: true });
      if (!cropCtx) return null;

      cropCtx.drawImage(
        videoNode,
        sourceX,
        sourceY,
        sourceW,
        sourceH,
        0,
        0,
        cropCanvas.width,
        cropCanvas.height
      );

      // Client-side frame-diff calculation on a 48x48 downsampled canvas
      if (!diffCanvasRef.current) {
        diffCanvasRef.current = document.createElement("canvas");
        diffCanvasRef.current.width = 48;
        diffCanvasRef.current.height = 48;
      }
      const diffCanvas = diffCanvasRef.current;
      const diffCtx = diffCanvas.getContext("2d", { willReadFrequently: true });
      let diffScore = 100;
      let significantChangedPixels = 48 * 48;
      if (diffCtx) {
        diffCtx.drawImage(cropCanvas, 0, 0, 48, 48);
        const currentPixels = diffCtx.getImageData(0, 0, 48, 48).data;
        const previousPixels = previousDiffPixelsRef.current;
        if (previousPixels && previousPixels.length === currentPixels.length) {
          let totalAbsoluteDiff = 0;
          let changedPixelCount = 0;
          const totalChannels = currentPixels.length;
          for (let index = 0; index < totalChannels; index += 4) {
            const currGray =
              currentPixels[index] * 0.299 +
              currentPixels[index + 1] * 0.587 +
              currentPixels[index + 2] * 0.114;
            const prevGray =
              previousPixels[index] * 0.299 +
              previousPixels[index + 1] * 0.587 +
              previousPixels[index + 2] * 0.114;
            totalAbsoluteDiff += Math.abs(currGray - prevGray);

            const rgbManhattanDiff =
              Math.abs(currentPixels[index] - previousPixels[index]) +
              Math.abs(currentPixels[index + 1] - previousPixels[index + 1]) +
              Math.abs(currentPixels[index + 2] - previousPixels[index + 2]);
            if (rgbManhattanDiff >= 45) {
              changedPixelCount += 1;
            }
          }
          diffScore = totalAbsoluteDiff / (48 * 48);
          significantChangedPixels = changedPixelCount;
        }
        previousDiffPixelsRef.current = new Uint8ClampedArray(currentPixels);
      }

      const croppedDataUrl = cropCanvas.toDataURL("image/jpeg", jpegQuality);
      setCroppedPreviewDataUrl(croppedDataUrl);

      let fullBase64: string | null = null;
      const shouldCaptureFullFrame =
        currentDetectionMode === "ocr_badge" &&
        Boolean(options?.allowFullFrame) &&
        captureConfigRef.current.autoSendFullFrameForRobRun &&
        !IS_REMOTE_CLOUD_API;
      const hasSecondaryRegions = Object.keys(draftRegionsRef.current).some(
        (key) => key !== "winning_number"
      );
      if (shouldCaptureFullFrame && hasSecondaryRegions) {
        if (!fullFrameCanvasRef.current) {
          fullFrameCanvasRef.current = document.createElement("canvas");
        }
        const fullCanvas = fullFrameCanvasRef.current;
        const maxFullWidth = 1280;
        const scale = videoWidth > maxFullWidth ? maxFullWidth / videoWidth : 1;
        fullCanvas.width = Math.round(videoWidth * scale);
        fullCanvas.height = Math.round(videoHeight * scale);
        const fullCtx = fullCanvas.getContext("2d");
        if (fullCtx) {
          fullCtx.drawImage(videoNode, 0, 0, fullCanvas.width, fullCanvas.height);
          fullBase64 = fullCanvas.toDataURL("image/jpeg", 0.82);
        }
      }

      return {
        croppedBase64: croppedDataUrl,
        fullBase64,
        cropBounds: actualCropBounds,
        detectionMode: currentDetectionMode,
        videoWidth,
        videoHeight,
        diffScore,
        significantChangedPixels,
      };
    },
    []
  );

  const handleRecognitionResponse = useCallback(
    (response: RecognitionProcessFrameResponse) => {
      latestDetectorStateRef.current = String(response.detector_state ?? "IDLE");
      setLatestRecognition(response);
      if (
        response.detected_number ||
        response.spin?.id ||
        response.learning_sample_id ||
        response.recognition_log_id
      ) {
        setLastActionableRecognition(response);
      } else if (response.validation_status === "wheel_or_camera_away") {
        setLastActionableRecognition(null);
      }

      const shouldQueueForVerification =
        Boolean(response.detected_number) &&
        (response.requires_confirmation ||
          (response.spin_recorded && Boolean(response.learning_sample_id)));

      if (shouldQueueForVerification && response.detected_number) {
        const confirmationId = `${response.recognition_log_id ?? Date.now()}-${response.detected_number}`;
        setPendingConfirmations((previous) => {
          if (previous.some((item) => item.id === confirmationId)) return previous;
          return [
            {
              id: confirmationId,
              detectedNumber: response.detected_number,
              confidence: response.confidence,
              recognitionLogId: response.recognition_log_id ?? null,
              learningSampleId: response.learning_sample_id ?? null,
              spinId: response.spin?.id ?? null,
              screenshotPath: response.screenshot_path ?? null,
              timestamp: new Date().toISOString(),
            },
            ...previous,
          ].slice(0, 20);
        });
      }

      if (response.spin_recorded && response.spin) {
        setRecentDetectedSpins((previous) => {
          if (previous.some((item) => item.id === response.spin?.id)) return previous;
          return [response.spin!, ...previous].slice(0, 20);
        });
        appendEventLog(
          "success",
          "spin_detected",
          `Recorded winning number ${response.spin.winning_number} (${response.confidence.toFixed(1)}% via ${response.recognition_method})`,
          response.spin.winning_number,
          response.confidence
        );
        triggerGlobalDataRefresh();
      } else if (response.validation_status === "ocr_unavailable") {
        appendEventLog(
          "error",
          "ocr_unavailable",
          "Local OCR engine unavailable on backend. Verify rapidocr-onnxruntime installation."
        );
      } else if (response.chip_occlusion_detected) {
        appendEventLog(
          "warning",
          "chip_occluded",
          "Chip occlusion detected over calibrated region — frame ignored."
        );
      }
    },
    [appendEventLog, triggerGlobalDataRefresh]
  );

  const ensureActiveSessionForLiveCapture = useCallback(async (): Promise<RouletteSessionRecord | null> => {
    if (activeSessionRef.current) return activeSessionRef.current;
    const profile = activeProfileRef.current;
    if (!profile || isEnsuringSessionRef.current) return null;

    isEnsuringSessionRef.current = true;
    try {
      const timestampLabel = new Date().toLocaleString([], {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
      const created = await rouletteApiClient.createSession({
        name: `Live ROB RUN Session (${timestampLabel})`,
        game_profile_id: profile.id,
        starting_bankroll: 0,
        currency: "USD",
      });
      setSessions((previous) => [created, ...previous.filter((item) => item.id !== created.id)]);
      setActiveSessionIdState(created.id);
      activeSessionRef.current = created;
      appendEventLog(
        "success",
        "session_auto_created",
        `Auto-started session "${created.name}" so live spins record immediately.`
      );
      return created;
    } catch (error) {
      const msg = error instanceof Error ? error.message : "Could not auto-start a live session.";
      appendEventLog("warning", "session_auto_create_failed", msg);
      return null;
    } finally {
      isEnsuringSessionRef.current = false;
    }
  }, [appendEventLog]);

  // Periodic screen frame extraction loop when monitoring is active (strict crop-only low-bandwidth gating)
  useEffect(() => {
    if (!mediaStream) return;

    const intervalMs = Math.max(200, Math.round(1000 / captureConfig.fps));

    const timerId = window.setInterval(async () => {
      if (isFrameInFlightRef.current) return;
      const profile = activeProfileRef.current;
      if (!profile) return;
      let session = activeSessionRef.current;
      if (!session) {
        session = await ensureActiveSessionForLiveCapture();
        if (!session) return;
      }

      const captured = captureCurrentCroppedAndFullFrames({ allowFullFrame: false });
      if (!captured) return;

      const nowMs = Date.now();
      const msSinceLastSend = nowMs - lastFrameSentAtRef.current;
      const isDollyCapture = captured.detectionMode === "dolly_marker";
      const frameChanged = isDollyCapture
        ? captured.diffScore >= 0.35 || captured.significantChangedPixels >= 1
        : captured.diffScore >= captureConfigRef.current.frameDiffThreshold;
      const periodicDollyScanDue = isDollyCapture && msSinceLastSend >= 1500;

      if (frameChanged || periodicDollyScanDue) {
        stabilizationFramesRemainingRef.current = Math.max(
          2,
          captureConfigRef.current.stabilityFrames
        );
      } else {
        const detectorState = latestDetectorStateRef.current;
        const needsStabilizationFollowup =
          stabilizationFramesRemainingRef.current > 0 &&
          detectorState !== "RESULT_RECORDED";
        if (!needsStabilizationFollowup) {
          setSkippedUnchangedFrameCount((count) => count + 1);
          return;
        }
        stabilizationFramesRemainingRef.current -= 1;
      }

      isFrameInFlightRef.current = true;
      lastFrameSentAtRef.current = nowMs;
      try {
        setSentFrameCount((count) => count + 1);
        const response = await rouletteApiClient.processRecognitionFrame({
          cropped_frame_base64: captured.croppedBase64,
          full_frame_base64: null,
          profile_id: profile.id,
          session_id: session.id,
          force_capture: false,
          screen_width: captured.videoWidth,
          screen_height: captured.videoHeight,
          crop_bounds: captured.cropBounds,
          detection_mode: captured.detectionMode,
          table_quad: isDollyCapture ? draftTableQuadRef.current : null,
          zero_column_ratio: isDollyCapture ? draftZeroColumnRatioRef.current : null,
        });
        setBackendReachable(true);
        setBackendErrorMessage(null);
        handleRecognitionResponse(response);
      } catch (error) {
        const message =
          error instanceof Error ? error.message : "Failed to send frame to backend.";
        setBackendErrorMessage(message);
        appendEventLog("error", "frame_upload_failed", message);
      } finally {
        isFrameInFlightRef.current = false;
      }
    }, intervalMs);

    return () => {
      window.clearInterval(timerId);
    };
  }, [
    mediaStream,
    captureConfig.fps,
    captureCurrentCroppedAndFullFrames,
    ensureActiveSessionForLiveCapture,
    handleRecognitionResponse,
    appendEventLog,
  ]);

  const startScreenMonitoring = useCallback(async () => {
    setScreenShareError(null);

    if (
      typeof navigator === "undefined" ||
      !navigator.mediaDevices ||
      typeof navigator.mediaDevices.getDisplayMedia !== "function"
    ) {
      const unsupportedMessage =
        "Browser screen capture (getDisplayMedia) is unavailable. Open ROULETTE INTELLIGENCE in Chrome, Edge, or Firefox on http://127.0.0.1:5173 or http://localhost:5173.";
      setScreenShareError(unsupportedMessage);
      appendEventLog("error", "unsupported_browser", unsupportedMessage);
      return;
    }

    try {
      const videoConstraints: MediaTrackConstraints & { cursor?: string } = {
        cursor: "never",
      };
      const stream = await navigator.mediaDevices.getDisplayMedia({
        video: videoConstraints,
        audio: false,
      });

      const videoTrack = stream.getVideoTracks()[0];
      if (!videoTrack) {
        stream.getTracks().forEach((track) => track.stop());
        throw new Error("No video track returned by screen share picker.");
      }

      videoTrack.addEventListener("ended", () => {
        stopScreenMonitoring("Browser Stop Sharing button clicked");
      });

      if (!hiddenVideoRef.current) {
        const hiddenVideo = document.createElement("video");
        hiddenVideo.muted = true;
        hiddenVideo.playsInline = true;
        hiddenVideo.autoplay = true;
        hiddenVideoRef.current = hiddenVideo;
      }
      hiddenVideoRef.current.onloadedmetadata = () => {
        const node = hiddenVideoRef.current;
        if (!node || node.videoWidth <= 0 || node.videoHeight <= 0) return;
        setLiveVideoDimensionsState({ width: node.videoWidth, height: node.videoHeight });
        if (activeProfileRef.current?.id) {
          tryAutoRecallScreenLayout(
            activeProfileRef.current.id,
            node.videoWidth,
            node.videoHeight
          );
        }
      };
      hiddenVideoRef.current.srcObject = stream;
      await hiddenVideoRef.current.play().catch(() => {});

      mediaStreamRef.current = stream;
      previousDiffPixelsRef.current = null;
      stabilizationFramesRemainingRef.current = Math.max(3, captureConfigRef.current.stabilityFrames);
      lastFrameSentAtRef.current = 0;
      lastAutoMatchKeyRef.current = null;
      setAutoRecalledLayoutNotice(null);
      setMediaStream(stream);
      setLatestRecognition(null);
      setLastActionableRecognition(null);
      setSkippedUnchangedFrameCount(0);
      setSentFrameCount(0);
      void ensureActiveSessionForLiveCapture();

      if (
        hiddenVideoRef.current.videoWidth > 0 &&
        hiddenVideoRef.current.videoHeight > 0
      ) {
        const initialWidth = hiddenVideoRef.current.videoWidth;
        const initialHeight = hiddenVideoRef.current.videoHeight;
        setLiveVideoDimensionsState({ width: initialWidth, height: initialHeight });
        if (activeProfileRef.current?.id) {
          tryAutoRecallScreenLayout(activeProfileRef.current.id, initialWidth, initialHeight);
        }
      }
      appendEventLog(
        "success",
        "monitoring_started",
        `Live screen capture active (${videoTrack.label || "selected display"}).`
      );
    } catch (error) {
      let friendlyMessage = "Screen share failed.";
      if (error instanceof DOMException) {
        if (error.name === "NotAllowedError" || error.name === "AbortError") {
          friendlyMessage =
            "Screen capture permission was cancelled or denied. Click Start Monitoring to try again.";
        } else {
          friendlyMessage = `${error.name}: ${error.message}`;
        }
      } else if (error instanceof Error) {
        friendlyMessage = error.message;
      }
      setScreenShareError(friendlyMessage);
      appendEventLog("warning", "monitoring_denied", friendlyMessage);
    }
  }, [appendEventLog, ensureActiveSessionForLiveCapture, stopScreenMonitoring, tryAutoRecallScreenLayout]);

  const testRecognitionOnCurrentCrop = useCallback(async () => {
    const profile = activeProfileRef.current;
    if (!profile) {
      appendEventLog("warning", "test_crop", "Select a game profile before testing recognition.");
      return null;
    }
    const captured = captureCurrentCroppedAndFullFrames({ allowFullFrame: true });
    if (!captured) {
      appendEventLog("warning", "test_crop", "Start screen monitoring first to capture a live frame.");
      return null;
    }

    try {
      const isDollyCapture = captured.detectionMode === "dolly_marker";
      const response = await rouletteApiClient.testRecognitionCrop({
        cropped_frame_base64: captured.croppedBase64,
        full_frame_base64: captured.fullBase64,
        profile_id: profile.id,
        screen_width: captured.videoWidth,
        screen_height: captured.videoHeight,
        crop_bounds: captured.cropBounds,
        detection_mode: captured.detectionMode,
        table_quad: isDollyCapture ? draftTableQuadRef.current : null,
        zero_column_ratio: isDollyCapture ? draftZeroColumnRatioRef.current : null,
      });
      setLatestRecognition(response);
      if (response.detected_number) {
        setLastActionableRecognition(response);
      }
      appendEventLog(
        "info",
        "test_crop_complete",
        `Test recognition: ${response.detected_number ?? "Unreadable"} (${response.confidence.toFixed(
          1
        )}% · ${response.processing_time_ms.toFixed(1)}ms)`,
        response.detected_number,
        response.confidence
      );
      return response;
    } catch (error) {
      const msg = error instanceof Error ? error.message : "Test recognition failed.";
      appendEventLog("error", "test_crop_failed", msg);
      return null;
    }
  }, [captureCurrentCroppedAndFullFrames, appendEventLog]);

  const forceCaptureSpin = useCallback(async () => {
    const profile = activeProfileRef.current;
    let session = activeSessionRef.current;
    if (!profile) {
      appendEventLog("warning", "force_capture", "Active game profile required.");
      return null;
    }
    if (!session) {
      session = await ensureActiveSessionForLiveCapture();
      if (!session) {
        appendEventLog("warning", "force_capture", "Active session required.");
        return null;
      }
    }
    const captured = captureCurrentCroppedAndFullFrames({ allowFullFrame: true });
    if (!captured) {
      appendEventLog("warning", "force_capture", "Start screen monitoring first to capture a live frame.");
      return null;
    }

    try {
      const isDollyCapture = captured.detectionMode === "dolly_marker";
      const response = await rouletteApiClient.processRecognitionFrame({
        cropped_frame_base64: captured.croppedBase64,
        full_frame_base64: captured.fullBase64,
        profile_id: profile.id,
        session_id: session.id,
        force_capture: true,
        screen_width: captured.videoWidth,
        screen_height: captured.videoHeight,
        crop_bounds: captured.cropBounds,
        detection_mode: captured.detectionMode,
        table_quad: isDollyCapture ? draftTableQuadRef.current : null,
        zero_column_ratio: isDollyCapture ? draftZeroColumnRatioRef.current : null,
      });
      handleRecognitionResponse(response);
      appendEventLog(
        "info",
        "force_capture",
        `Manual force capture executed: ${response.detected_number ?? "None"} (${response.confidence.toFixed(1)}%)`,
        response.detected_number,
        response.confidence
      );
      return response;
    } catch (error) {
      const msg = error instanceof Error ? error.message : "Force capture failed.";
      appendEventLog("error", "force_capture_failed", msg);
      return null;
    }
  }, [captureCurrentCroppedAndFullFrames, handleRecognitionResponse, appendEventLog]);

  const confirmPendingOrLatestResult = useCallback(
    async (overrideItem?: PendingConfirmationItem) => {
      const session = activeSessionRef.current;
      const profile = activeProfileRef.current;
      if (!session) {
        throw new Error(
          "Create or select an active Session in the top bar before confirming a result."
        );
      }

      const fallbackPending = pendingConfirmations[0];
      const fallbackRecognition =
        latestRecognition?.detected_number ||
        latestRecognition?.spin?.id ||
        latestRecognition?.learning_sample_id ||
        latestRecognition?.recognition_log_id
          ? latestRecognition
          : lastActionableRecognition;
      const fallbackUnconfirmedSpin = recentDetectedSpins.find(
        (spin) => spin.verification_status !== "user_confirmed"
      );

      const targetLogId =
        overrideItem?.recognitionLogId ??
        fallbackPending?.recognitionLogId ??
        fallbackRecognition?.recognition_log_id ??
        fallbackUnconfirmedSpin?.recognition_log_id ??
        null;
      const targetSampleId =
        overrideItem?.learningSampleId ??
        fallbackPending?.learningSampleId ??
        fallbackRecognition?.learning_sample_id ??
        null;
      const targetSpinId =
        overrideItem?.spinId ??
        fallbackPending?.spinId ??
        fallbackRecognition?.spin?.id ??
        fallbackUnconfirmedSpin?.id ??
        null;
      const targetNumber =
        overrideItem?.detectedNumber ??
        fallbackPending?.detectedNumber ??
        fallbackRecognition?.detected_number ??
        fallbackUnconfirmedSpin?.winning_number ??
        undefined;

      if (targetSpinId !== null || targetSampleId !== null || targetLogId !== null) {
        await rouletteApiClient.confirmRecognitionResult({
          session_id: session.id,
          profile_id: profile?.id,
          recognition_log_id: targetLogId,
          learning_sample_id: targetSampleId,
          spin_id: targetSpinId,
          confirmed_number: targetNumber,
        });
      } else if (targetNumber) {
        const createdSpin = await rouletteApiClient.createManualSpin({
          session_id: session.id,
          winning_number: targetNumber,
          verification_status: "user_confirmed",
        });
        setRecentDetectedSpins((previous) =>
          [createdSpin, ...previous.filter((item) => item.id !== createdSpin.id)].slice(0, 20)
        );
      } else {
        throw new Error(
          "No detected number available to confirm yet. Wait for a dolly/number detection or click Force Capture."
        );
      }

      if (overrideItem) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.id !== overrideItem.id)
        );
      } else if (fallbackPending) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.id !== fallbackPending.id)
        );
      } else if (targetLogId !== null) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.recognitionLogId !== targetLogId)
        );
      }

      setLastActionableRecognition(null);
      if (targetSpinId !== null) {
        setRecentDetectedSpins((previous) =>
          previous.map((item) =>
            item.id === targetSpinId
              ? { ...item, verification_status: "user_confirmed" }
              : item
          )
        );
      }

      appendEventLog(
        "success",
        "result_confirmed",
        `Confirmed winning number ${targetNumber ?? "result"} and saved to verified dataset.`,
        targetNumber
      );
      triggerGlobalDataRefresh();
    },
    [
      latestRecognition,
      lastActionableRecognition,
      pendingConfirmations,
      recentDetectedSpins,
      appendEventLog,
      triggerGlobalDataRefresh,
    ]
  );

  const correctPendingOrLatestResult = useCallback(
    async (correctedNumber: string, overrideItem?: PendingConfirmationItem) => {
      const session = activeSessionRef.current;
      const profile = activeProfileRef.current;
      if (!session) {
        throw new Error(
          "Create or select an active Session in the top bar before recording a correction."
        );
      }

      const fallbackPending = pendingConfirmations[0];
      const fallbackRecognition =
        latestRecognition?.detected_number ||
        latestRecognition?.spin?.id ||
        latestRecognition?.learning_sample_id ||
        latestRecognition?.recognition_log_id
          ? latestRecognition
          : lastActionableRecognition;
      const fallbackRecentSpin = recentDetectedSpins[0];

      const targetLogId =
        overrideItem?.recognitionLogId ??
        fallbackPending?.recognitionLogId ??
        fallbackRecognition?.recognition_log_id ??
        fallbackRecentSpin?.recognition_log_id ??
        null;
      const targetSampleId =
        overrideItem?.learningSampleId ??
        fallbackPending?.learningSampleId ??
        fallbackRecognition?.learning_sample_id ??
        null;
      const targetSpinId =
        overrideItem?.spinId ??
        fallbackPending?.spinId ??
        fallbackRecognition?.spin?.id ??
        fallbackRecentSpin?.id ??
        null;

      if (targetSpinId !== null || targetSampleId !== null || targetLogId !== null) {
        await rouletteApiClient.correctRecognitionResult({
          session_id: session.id,
          profile_id: profile?.id,
          recognition_log_id: targetLogId,
          learning_sample_id: targetSampleId,
          spin_id: targetSpinId,
          corrected_number: correctedNumber,
        });
      } else {
        const createdSpin = await rouletteApiClient.createManualSpin({
          session_id: session.id,
          winning_number: correctedNumber,
          verification_status: "user_corrected",
        });
        setRecentDetectedSpins((previous) =>
          [createdSpin, ...previous.filter((item) => item.id !== createdSpin.id)].slice(0, 20)
        );
      }

      if (overrideItem) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.id !== overrideItem.id)
        );
      } else if (fallbackPending) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.id !== fallbackPending.id)
        );
      } else if (targetLogId !== null) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.recognitionLogId !== targetLogId)
        );
      }

      setLastActionableRecognition(null);
      appendEventLog(
        "warning",
        "result_corrected",
        `Corrected winning number to ${correctedNumber} and logged verified correction.`,
        correctedNumber
      );
      triggerGlobalDataRefresh();
    },
    [
      latestRecognition,
      lastActionableRecognition,
      pendingConfirmations,
      recentDetectedSpins,
      appendEventLog,
      triggerGlobalDataRefresh,
    ]
  );

  const resetLiveDetectorState = useCallback(async () => {
    const profile = activeProfileRef.current;
    const session = activeSessionRef.current;
    await rouletteApiClient.resetRecognitionState({
      profile_id: profile?.id,
      session_id: session?.id,
      reason: "manual_reset",
    });
    previousDiffPixelsRef.current = null;
    setLatestRecognition(null);
    setLastActionableRecognition(null);
    appendEventLog("info", "detector_reset", "Spin lifecycle state machine reset to IDLE.");
  }, [appendEventLog]);

  const setDraftRegionBox = useCallback(
    (regionKey: RobRunRegionKey, box: NormalizedRegionBox) => {
      hasUnsavedCalibrationEditsRef.current = true;
      setDraftRegions((previous) => {
        const nextRegions = {
          ...previous,
          [regionKey]: box,
        };
        persistDraftCalibration(activeProfileRef.current?.id, {
          regions: nextRegions,
          detectionMode: draftDetectionModeRef.current,
          tableQuad: draftTableQuadRef.current,
          zeroColumnRatio: draftZeroColumnRatioRef.current,
        });
        return nextRegions;
      });
    },
    []
  );

  const setDraftDetectionMode = useCallback((mode: DetectionModeType) => {
    hasUnsavedCalibrationEditsRef.current = true;
    setDraftDetectionModeState(mode);
    previousDiffPixelsRef.current = null;
    persistDraftCalibration(activeProfileRef.current?.id, {
      regions: draftRegionsRef.current,
      detectionMode: mode,
      tableQuad: draftTableQuadRef.current,
      zeroColumnRatio: draftZeroColumnRatioRef.current,
    });
  }, []);

  const setDraftTableQuad = useCallback((quad: [number, number][]) => {
    hasUnsavedCalibrationEditsRef.current = true;
    const normalized = normalizeTableQuad(quad);
    setDraftTableQuadState(normalized);
    previousDiffPixelsRef.current = null;
    persistDraftCalibration(activeProfileRef.current?.id, {
      regions: draftRegionsRef.current,
      detectionMode: draftDetectionModeRef.current,
      tableQuad: normalized,
      zeroColumnRatio: draftZeroColumnRatioRef.current,
    });
  }, []);

  const setDraftZeroColumnRatio = useCallback((ratio: number) => {
    hasUnsavedCalibrationEditsRef.current = true;
    const safeRatio = Number.isFinite(ratio) ? Math.max(0.2, Math.min(2.0, ratio)) : 1.0;
    setDraftZeroColumnRatioState(safeRatio);
    previousDiffPixelsRef.current = null;
    persistDraftCalibration(activeProfileRef.current?.id, {
      regions: draftRegionsRef.current,
      detectionMode: draftDetectionModeRef.current,
      tableQuad: draftTableQuadRef.current,
      zeroColumnRatio: safeRatio,
    });
  }, []);

  const saveDraftCalibrationToProfile = useCallback(async () => {
    const profile = activeProfileRef.current;
    if (!profile) return;

    const winningRegion = draftRegionsRef.current.winning_number ?? {
      x: profile.region_x,
      y: profile.region_y,
      width: profile.region_width,
      height: profile.region_height,
    };

    const secondaryRegions: Partial<
      Record<Exclude<RobRunRegionKey, "winning_number">, NormalizedRegionBox>
    > = {};
    (Object.keys(draftRegionsRef.current) as RobRunRegionKey[]).forEach((key) => {
      if (key !== "winning_number" && draftRegionsRef.current[key]) {
        secondaryRegions[key] = draftRegionsRef.current[key];
      }
    });

    const effectiveWidth =
      liveVideoDimensions.width > 0 ? liveVideoDimensions.width : profile.screen_width;
    const effectiveHeight =
      liveVideoDimensions.height > 0 ? liveVideoDimensions.height : profile.screen_height;
    const currentDetectionMode = draftDetectionModeRef.current;
    const currentTableQuad = normalizeTableQuad(draftTableQuadRef.current);
    const currentZeroRatio = draftZeroColumnRatioRef.current;

    const updated = await rouletteApiClient.updateProfile(profile.id, {
      screen_width: effectiveWidth,
      screen_height: effectiveHeight,
      region_x: winningRegion.x,
      region_y: winningRegion.y,
      region_width: winningRegion.width,
      region_height: winningRegion.height,
      calibration_status: "calibrated",
      recognition_settings: {
        ...profile.recognition_settings,
        detection_mode: currentDetectionMode,
        table_quad: currentTableQuad,
        zero_column_ratio: currentZeroRatio,
        regions: {
          ...draftRegionsRef.current,
          winning_number: winningRegion,
        },
        secondary_regions: secondaryRegions,
      },
    });

    const sourceLabel = mediaStreamRef.current?.getVideoTracks()[0]?.label || undefined;
    if (effectiveWidth > 0 && effectiveHeight > 0) {
      await rouletteApiClient
        .rememberScreenLayout(profile.id, {
          screen_width: effectiveWidth,
          screen_height: effectiveHeight,
          region_x: winningRegion.x,
          region_y: winningRegion.y,
          region_width: winningRegion.width,
          region_height: winningRegion.height,
          secondary_regions: secondaryRegions,
          table_quad: currentTableQuad,
          zero_column_ratio: currentZeroRatio,
          detection_mode: currentDetectionMode,
          source_label: sourceLabel,
        })
        .catch(() => {});
    }

    hasUnsavedCalibrationEditsRef.current = false;
    persistDraftCalibration(updated.id, {
      regions: { ...draftRegionsRef.current, winning_number: winningRegion },
      detectionMode: currentDetectionMode,
      tableQuad: currentTableQuad,
      zeroColumnRatio: currentZeroRatio,
    });

    setProfiles((previous) =>
      previous.map((item) => (item.id === updated.id ? updated : item))
    );
    appendEventLog(
      "success",
      "calibration_saved",
      `Saved & remembered ${
        currentDetectionMode === "dolly_marker" ? "Golden Dolly 4-corner" : "OCR region"
      } layout (${effectiveWidth}×${effectiveHeight}) for "${updated.name}".`
    );
  }, [liveVideoDimensions, appendEventLog]);

  const updateCaptureConfig = useCallback((nextConfig: Partial<LiveCaptureConfiguration>) => {
    setCaptureConfig((previous) => {
      const merged = { ...previous, ...nextConfig };
      try {
        localStorage.setItem(CAPTURE_CONFIG_STORAGE_KEY, JSON.stringify(merged));
      } catch {
        // Ignore storage quota errors
      }
      return merged;
    });
  }, []);

  const setActiveProfileId = useCallback((profileId: number) => {
    setActiveProfileIdState(profileId);
  }, []);

  const setActiveSessionId = useCallback((sessionId: number) => {
    setActiveSessionIdState(sessionId);
  }, []);

  const setLiveVideoDimensions = useCallback((width: number, height: number) => {
    setLiveVideoDimensionsState({ width, height });
  }, []);

  const clearEventLog = useCallback(() => {
    setEventLog([]);
  }, []);

  useEffect(() => {
    return () => {
      if (mediaStreamRef.current) {
        mediaStreamRef.current.getTracks().forEach((track) => track.stop());
      }
    };
  }, []);

  const value: LiveMonitoringContextValue = {
    profiles,
    sessions,
    activeProfile,
    activeSession,
    setActiveProfileId,
    setActiveSessionId,
    refreshProfilesAndSessions,
    backendReachable,
    backendErrorMessage,
    websocketStatus,
    mediaStream,
    isMonitoring: Boolean(mediaStream),
    screenShareError,
    captureConfig,
    updateCaptureConfig,
    draftRegions,
    setDraftRegionBox,
    draftDetectionMode,
    setDraftDetectionMode,
    draftTableQuad,
    setDraftTableQuad,
    draftZeroColumnRatio,
    setDraftZeroColumnRatio,
    saveDraftCalibrationToProfile,
    liveVideoDimensions,
    setLiveVideoDimensions,
    autoRecalledLayoutNotice,
    templateBankSummary,
    refreshTemplateBankSummary,
    croppedPreviewDataUrl,
    latestRecognition,
    lastActionableRecognition,
    recentDetectedSpins,
    pendingConfirmations,
    eventLog,
    clearEventLog,
    skippedUnchangedFrameCount,
    sentFrameCount,
    startScreenMonitoring,
    stopScreenMonitoring,
    testRecognitionOnCurrentCrop,
    forceCaptureSpin,
    confirmPendingOrLatestResult,
    correctPendingOrLatestResult,
    resetLiveDetectorState,
    dataRefreshToken,
    triggerGlobalDataRefresh,
  };

  return (
    <LiveMonitoringContext.Provider value={value}>
      {children}
    </LiveMonitoringContext.Provider>
  );
};

export function useLiveMonitoring(): LiveMonitoringContextValue {
  const context = useContext(LiveMonitoringContext);
  if (!context) {
    throw new Error("useLiveMonitoring must be used inside LiveMonitoringProvider");
  }
  return context;
}
