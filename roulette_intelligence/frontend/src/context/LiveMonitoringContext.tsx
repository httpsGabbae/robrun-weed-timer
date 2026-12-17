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
  GameProfileRecord,
  LiveCaptureConfiguration,
  NormalizedRegionBox,
  RecognitionEventLogEntry,
  RecognitionProcessFrameResponse,
  RobRunRegionKey,
  RouletteSessionRecord,
  RouletteSpinRecord,
} from "../types/rouletteDomainTypes";
import { rouletteApiClient } from "../services/rouletteIntelligenceApiClient";

const CAPTURE_CONFIG_STORAGE_KEY = "roulette_intelligence_capture_config_v1";

const DEFAULT_CAPTURE_CONFIG: LiveCaptureConfiguration = {
  fps: 2.5,
  frameDiffThreshold: 3.5,
  stabilityFrames: 3,
  autoSendFullFrameForRobRun: true,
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
  saveDraftCalibrationToProfile: () => Promise<void>;
  liveVideoDimensions: { width: number; height: number };
  setLiveVideoDimensions: (width: number, height: number) => void;
  croppedPreviewDataUrl: string | null;
  latestRecognition: RecognitionProcessFrameResponse | null;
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
  const [liveVideoDimensions, setLiveVideoDimensionsState] = useState<{
    width: number;
    height: number;
  }>({ width: 0, height: 0 });
  const [croppedPreviewDataUrl, setCroppedPreviewDataUrl] = useState<string | null>(null);
  const [latestRecognition, setLatestRecognition] =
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
  const isFrameInFlightRef = useRef<boolean>(false);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const activeProfileRef = useRef<GameProfileRecord | null>(null);
  const activeSessionRef = useRef<RouletteSessionRecord | null>(null);
  const draftRegionsRef = useRef<Partial<Record<RobRunRegionKey, NormalizedRegionBox>>>({});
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
    captureConfigRef.current = captureConfig;
  }, [captureConfig]);

  useEffect(() => {
    if (activeProfile) {
      setDraftRegions(extractProfileRegions(activeProfile));
    }
  }, [activeProfile?.id, activeProfile?.updated_at]);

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
      setBackendErrorMessage(
        error instanceof Error
          ? error.message
          : "Cannot reach backend API at http://127.0.0.1:8765"
      );
    }
  }, []);

  useEffect(() => {
    refreshProfilesAndSessions();
  }, [refreshProfilesAndSessions, dataRefreshToken]);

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

  // Persistent WebSocket /ws/live connection with automatic reconnect
  useEffect(() => {
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let isDisposed = false;

    const connectWebSocket = () => {
      if (isDisposed) return;
      setWebsocketStatus("connecting");
      const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
      const wsUrl = `${protocol}//${window.location.host}/ws/live`;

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

          if (eventType === "spin_recorded" || eventType === "new_spin" || eventType === "spin_updated") {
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

      socket.onclose = () => {
        if (isDisposed) return;
        setWebsocketStatus("disconnected");
        reconnectTimer = window.setTimeout(connectWebSocket, 3000);
      };
    };

    connectWebSocket();

    return () => {
      isDisposed = true;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (socket && socket.readyState <= WebSocket.OPEN) {
        socket.close();
      }
    };
  }, [appendEventLog, triggerGlobalDataRefresh]);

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
        hiddenVideoRef.current.srcObject = null;
      }
      previousDiffPixelsRef.current = null;
      setMediaStream(null);
      setLiveVideoDimensionsState({ width: 0, height: 0 });
      appendEventLog("info", "monitoring_stopped", `Screen monitoring stopped (${reason}).`);
    },
    [appendEventLog]
  );

  const captureCurrentCroppedAndFullFrames = useCallback((): {
    croppedBase64: string;
    fullBase64: string | null;
    videoWidth: number;
    videoHeight: number;
    diffScore: number;
  } | null => {
    const videoNode = hiddenVideoRef.current;
    if (!videoNode || videoNode.readyState < 2 || videoNode.videoWidth === 0 || videoNode.videoHeight === 0) {
      return null;
    }

    const videoWidth = videoNode.videoWidth;
    const videoHeight = videoNode.videoHeight;

    const winningRegion = draftRegionsRef.current.winning_number ?? {
      x: 0.42,
      y: 0.05,
      width: 0.16,
      height: 0.14,
    };

    const sourceX = Math.max(0, Math.floor(winningRegion.x * videoWidth));
    const sourceY = Math.max(0, Math.floor(winningRegion.y * videoHeight));
    const sourceW = Math.max(8, Math.min(videoWidth - sourceX, Math.floor(winningRegion.width * videoWidth)));
    const sourceH = Math.max(8, Math.min(videoHeight - sourceY, Math.floor(winningRegion.height * videoHeight)));

    if (!cropCanvasRef.current) {
      cropCanvasRef.current = document.createElement("canvas");
    }
    const cropCanvas = cropCanvasRef.current;
    cropCanvas.width = sourceW;
    cropCanvas.height = sourceH;
    const cropCtx = cropCanvas.getContext("2d", { willReadFrequently: true });
    if (!cropCtx) return null;

    cropCtx.drawImage(videoNode, sourceX, sourceY, sourceW, sourceH, 0, 0, sourceW, sourceH);

    // Client-side frame-diff calculation on a 48x48 downsampled canvas
    if (!diffCanvasRef.current) {
      diffCanvasRef.current = document.createElement("canvas");
      diffCanvasRef.current.width = 48;
      diffCanvasRef.current.height = 48;
    }
    const diffCanvas = diffCanvasRef.current;
    const diffCtx = diffCanvas.getContext("2d", { willReadFrequently: true });
    let diffScore = 100;
    if (diffCtx) {
      diffCtx.drawImage(cropCanvas, 0, 0, 48, 48);
      const currentPixels = diffCtx.getImageData(0, 0, 48, 48).data;
      const previousPixels = previousDiffPixelsRef.current;
      if (previousPixels && previousPixels.length === currentPixels.length) {
        let totalAbsoluteDiff = 0;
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
        }
        diffScore = totalAbsoluteDiff / (48 * 48);
      }
      previousDiffPixelsRef.current = new Uint8ClampedArray(currentPixels);
    }

    const croppedDataUrl = cropCanvas.toDataURL("image/png");
    setCroppedPreviewDataUrl(croppedDataUrl);

    let fullBase64: string | null = null;
    const hasSecondaryRegions = Object.keys(draftRegionsRef.current).some(
      (key) => key !== "winning_number"
    );
    if (captureConfigRef.current.autoSendFullFrameForRobRun && hasSecondaryRegions) {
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
      videoWidth,
      videoHeight,
      diffScore,
    };
  }, []);

  const handleRecognitionResponse = useCallback(
    (response: RecognitionProcessFrameResponse) => {
      setLatestRecognition(response);

      if (response.requires_confirmation && response.detected_number) {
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

  // Periodic screen frame extraction loop when monitoring is active
  useEffect(() => {
    if (!mediaStream) return;

    const intervalMs = Math.max(200, Math.round(1000 / captureConfig.fps));
    let skippedSinceLastSend = 0;

    const timerId = window.setInterval(async () => {
      if (isFrameInFlightRef.current) return;
      const profile = activeProfileRef.current;
      const session = activeSessionRef.current;
      if (!profile || !session) return;

      const captured = captureCurrentCroppedAndFullFrames();
      if (!captured) return;

      // Skip identical frames client-side (send periodic heartbeat every ~12 skips so state machine can stabilize)
      if (
        captured.diffScore < captureConfigRef.current.frameDiffThreshold &&
        skippedSinceLastSend < 12
      ) {
        skippedSinceLastSend += 1;
        setSkippedUnchangedFrameCount((count) => count + 1);
        return;
      }

      skippedSinceLastSend = 0;
      isFrameInFlightRef.current = true;
      try {
        setSentFrameCount((count) => count + 1);
        const response = await rouletteApiClient.processRecognitionFrame({
          cropped_frame_base64: captured.croppedBase64,
          full_frame_base64: captured.fullBase64,
          profile_id: profile.id,
          session_id: session.id,
          force_capture: false,
          screen_width: captured.videoWidth,
          screen_height: captured.videoHeight,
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
      hiddenVideoRef.current.srcObject = stream;
      await hiddenVideoRef.current.play().catch(() => {});

      mediaStreamRef.current = stream;
      previousDiffPixelsRef.current = null;
      setMediaStream(stream);
      setSkippedUnchangedFrameCount(0);
      setSentFrameCount(0);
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
  }, [appendEventLog, stopScreenMonitoring]);

  const testRecognitionOnCurrentCrop = useCallback(async () => {
    const profile = activeProfileRef.current;
    if (!profile) {
      appendEventLog("warning", "test_crop", "Select a game profile before testing recognition.");
      return null;
    }
    const captured = captureCurrentCroppedAndFullFrames();
    if (!captured) {
      appendEventLog("warning", "test_crop", "Start screen monitoring first to capture a live frame.");
      return null;
    }

    try {
      const response = await rouletteApiClient.testRecognitionCrop({
        cropped_frame_base64: captured.croppedBase64,
        full_frame_base64: captured.fullBase64,
        profile_id: profile.id,
        screen_width: captured.videoWidth,
        screen_height: captured.videoHeight,
      });
      setLatestRecognition(response);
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
    const session = activeSessionRef.current;
    if (!profile || !session) {
      appendEventLog("warning", "force_capture", "Active profile and session required.");
      return null;
    }
    const captured = captureCurrentCroppedAndFullFrames();
    if (!captured) {
      appendEventLog("warning", "force_capture", "Start screen monitoring first to capture a live frame.");
      return null;
    }

    try {
      const response = await rouletteApiClient.processRecognitionFrame({
        cropped_frame_base64: captured.croppedBase64,
        full_frame_base64: captured.fullBase64,
        profile_id: profile.id,
        session_id: session.id,
        force_capture: true,
        screen_width: captured.videoWidth,
        screen_height: captured.videoHeight,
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
      if (!session) return;

      const targetLogId = overrideItem?.recognitionLogId ?? latestRecognition?.recognition_log_id ?? null;
      const targetSampleId = overrideItem?.learningSampleId ?? latestRecognition?.learning_sample_id ?? null;
      const targetSpinId = overrideItem?.spinId ?? latestRecognition?.spin?.id ?? null;
      const targetNumber = overrideItem?.detectedNumber ?? latestRecognition?.detected_number ?? undefined;

      await rouletteApiClient.confirmRecognitionResult({
        session_id: session.id,
        profile_id: profile?.id,
        recognition_log_id: targetLogId,
        learning_sample_id: targetSampleId,
        spin_id: targetSpinId,
        confirmed_number: targetNumber,
      });

      if (overrideItem) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.id !== overrideItem.id)
        );
      } else if (targetLogId !== null) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.recognitionLogId !== targetLogId)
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
    [latestRecognition, appendEventLog, triggerGlobalDataRefresh]
  );

  const correctPendingOrLatestResult = useCallback(
    async (correctedNumber: string, overrideItem?: PendingConfirmationItem) => {
      const session = activeSessionRef.current;
      const profile = activeProfileRef.current;
      if (!session) return;

      const targetLogId = overrideItem?.recognitionLogId ?? latestRecognition?.recognition_log_id ?? null;
      const targetSampleId = overrideItem?.learningSampleId ?? latestRecognition?.learning_sample_id ?? null;
      const targetSpinId = overrideItem?.spinId ?? latestRecognition?.spin?.id ?? null;

      await rouletteApiClient.correctRecognitionResult({
        session_id: session.id,
        profile_id: profile?.id,
        recognition_log_id: targetLogId,
        learning_sample_id: targetSampleId,
        spin_id: targetSpinId,
        corrected_number: correctedNumber,
      });

      if (overrideItem) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.id !== overrideItem.id)
        );
      } else if (targetLogId !== null) {
        setPendingConfirmations((previous) =>
          previous.filter((item) => item.recognitionLogId !== targetLogId)
        );
      }

      appendEventLog(
        "warning",
        "result_corrected",
        `Corrected winning number to ${correctedNumber} and logged verified correction.`,
        correctedNumber
      );
      triggerGlobalDataRefresh();
    },
    [latestRecognition, appendEventLog, triggerGlobalDataRefresh]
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
    appendEventLog("info", "detector_reset", "Spin lifecycle state machine reset to IDLE.");
  }, [appendEventLog]);

  const setDraftRegionBox = useCallback(
    (regionKey: RobRunRegionKey, box: NormalizedRegionBox) => {
      setDraftRegions((previous) => ({
        ...previous,
        [regionKey]: box,
      }));
    },
    []
  );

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

    const updated = await rouletteApiClient.updateProfile(profile.id, {
      screen_width:
        liveVideoDimensions.width > 0 ? liveVideoDimensions.width : profile.screen_width,
      screen_height:
        liveVideoDimensions.height > 0 ? liveVideoDimensions.height : profile.screen_height,
      region_x: winningRegion.x,
      region_y: winningRegion.y,
      region_width: winningRegion.width,
      region_height: winningRegion.height,
      calibration_status: "calibrated",
      recognition_settings: {
        ...profile.recognition_settings,
        regions: {
          ...draftRegionsRef.current,
          winning_number: winningRegion,
        },
        secondary_regions: secondaryRegions,
      },
    });

    setProfiles((previous) =>
      previous.map((item) => (item.id === updated.id ? updated : item))
    );
    appendEventLog(
      "success",
      "calibration_saved",
      `Saved calibrated regions for profile "${updated.name}".`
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
    saveDraftCalibrationToProfile,
    liveVideoDimensions,
    setLiveVideoDimensions,
    croppedPreviewDataUrl,
    latestRecognition,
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
