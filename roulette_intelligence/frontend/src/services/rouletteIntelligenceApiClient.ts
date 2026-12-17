import {
  AnalyticsDistributionResponse,
  AnalyticsFrequencyResponse,
  AnalyticsOverviewResponse,
  AnalyticsStreaksResponse,
  AuthLoginResponse,
  AuthStatusResponse,
  BackendHealthStatusResponse,
  BackupFileRecord,
  BankrollOverviewResponse,
  BetCategoryType,
  BetRecord,
  DetectionModeType,
  DistributionBucketItem,
  GameProfilePayload,
  GameProfileRecord,
  LearningAccuracyMetrics,
  LearningEvaluationReport,
  LearningProgressSummary,
  LearningSampleRecord,
  MatchScreenLayoutResponse,
  NormalizedRegionBox,
  RecognitionProcessFrameResponse,
  RobRunRegionKey,
  RouletteColorType,
  RouletteSessionRecord,
  RouletteSpinRecord,
  RouletteVariantType,
  SessionAnalyticsSummaryItem,
  SpinVerificationStatusType,
  TemplateBankSummary,
} from "../types/rouletteDomainTypes";
import { ROULETTE_BET_CATEGORIES } from "../utils/rouletteNumberClassification";

export const AUTH_TOKEN_STORAGE_KEY = "roulette_intelligence_auth_token";
export const AUTH_USER_STORAGE_KEY = "roulette_intelligence_auth_user";

const viteEnvVariables =
  (import.meta as unknown as { env?: Record<string, string | undefined> }).env ?? {};

export const API_BASE_URL: string = (viteEnvVariables.VITE_API_BASE_URL ?? "")
  .trim()
  .replace(/\/+$/, "");

const EXPLICIT_WS_URL: string = (viteEnvVariables.VITE_WS_URL ?? "")
  .trim()
  .replace(/\/+$/, "");

export const IS_REMOTE_CLOUD_API: boolean =
  Boolean(API_BASE_URL) &&
  !/^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/i.test(API_BASE_URL);

const parsedConfiguredFps = Number(viteEnvVariables.VITE_DEFAULT_CAPTURE_FPS);
export const DEFAULT_CAPTURE_FPS: number =
  Number.isFinite(parsedConfiguredFps) && parsedConfiguredFps >= 0.5 && parsedConfiguredFps <= 5
    ? parsedConfiguredFps
    : IS_REMOTE_CLOUD_API
    ? 1.5
    : 2.5;

type AuthExpiredListener = () => void;
const authExpiredListeners = new Set<AuthExpiredListener>();

export function registerAuthExpiredHandler(listener: AuthExpiredListener): () => void {
  authExpiredListeners.add(listener);
  return () => {
    authExpiredListeners.delete(listener);
  };
}

export function notifyAuthExpired(): void {
  clearStoredAuthSession();
  authExpiredListeners.forEach((listener) => {
    try {
      listener();
    } catch {
      // Isolate individual listener errors
    }
  });
}

export function getStoredAuthToken(): string | null {
  try {
    const token = localStorage.getItem(AUTH_TOKEN_STORAGE_KEY);
    return token && token.trim().length > 0 ? token.trim() : null;
  } catch {
    return null;
  }
}

export function getStoredAuthUsername(): string | null {
  try {
    const username = localStorage.getItem(AUTH_USER_STORAGE_KEY);
    return username && username.trim().length > 0 ? username.trim() : null;
  } catch {
    return null;
  }
}

export function storeAuthSession(token: string, username: string): void {
  try {
    localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, token);
    localStorage.setItem(AUTH_USER_STORAGE_KEY, username);
  } catch {
    // Ignore storage write restrictions
  }
}

export function clearStoredAuthSession(): void {
  try {
    localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY);
    localStorage.removeItem(AUTH_USER_STORAGE_KEY);
  } catch {
    // Ignore storage errors
  }
}

export function getConnectedBackendInfo(): {
  isRemoteCloud: boolean;
  label: string;
  hostDisplay: string;
  apiBaseUrl: string;
} {
  if (API_BASE_URL) {
    let hostDisplay = API_BASE_URL;
    try {
      hostDisplay = new URL(API_BASE_URL).host;
    } catch {
      hostDisplay = API_BASE_URL.replace(/^https?:\/\//, "");
    }
    return {
      isRemoteCloud: IS_REMOTE_CLOUD_API,
      label: IS_REMOTE_CLOUD_API ? "Railway Cloud" : "Local Engine",
      hostDisplay,
      apiBaseUrl: API_BASE_URL,
    };
  }
  return {
    isRemoteCloud: false,
    label: "Local Engine",
    hostDisplay: "127.0.0.1:8765",
    apiBaseUrl: "",
  };
}

export function resolveApiUrl(relativePath: string): string {
  if (relativePath.startsWith("http://") || relativePath.startsWith("https://")) {
    return relativePath;
  }
  const normalizedPath = relativePath.startsWith("/") ? relativePath : `/${relativePath}`;
  return API_BASE_URL ? `${API_BASE_URL}${normalizedPath}` : normalizedPath;
}

export function buildAuthenticatedAssetUrl(relativePath: string): string {
  const resolvedUrl = resolveApiUrl(relativePath);
  const authToken = getStoredAuthToken();
  if (!authToken) {
    return resolvedUrl;
  }
  if (/[?&]token=/.test(resolvedUrl)) {
    return resolvedUrl;
  }
  const separator = resolvedUrl.includes("?") ? "&" : "?";
  return `${resolvedUrl}${separator}token=${encodeURIComponent(authToken)}`;
}

export function buildLiveWebSocketUrl(): string {
  let baseSocketUrl = "";
  if (EXPLICIT_WS_URL) {
    baseSocketUrl = EXPLICIT_WS_URL.includes("/ws")
      ? EXPLICIT_WS_URL
      : `${EXPLICIT_WS_URL}/ws/live`;
  } else if (API_BASE_URL) {
    const convertedOrigin = API_BASE_URL.replace(/^https:\/\//i, "wss://").replace(
      /^http:\/\//i,
      "ws://"
    );
    baseSocketUrl = `${convertedOrigin}/ws/live`;
  } else {
    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    baseSocketUrl = `${protocol}//${window.location.host}/ws/live`;
  }

  const authToken = getStoredAuthToken();
  if (!authToken) {
    return baseSocketUrl;
  }
  const separator = baseSocketUrl.includes("?") ? "&" : "?";
  return `${baseSocketUrl}${separator}token=${encodeURIComponent(authToken)}`;
}

export class ApiRequestError extends Error {
  status: number;
  detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiRequestError";
    this.status = status;
    this.detail = detail;
  }
}

async function requestJson<TResponse>(
  path: string,
  options: RequestInit = {}
): Promise<TResponse> {
  const headers = new Headers(options.headers ?? {});
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const authToken = getStoredAuthToken();
  if (authToken && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${authToken}`);
  }

  const response = await fetch(resolveApiUrl(path), {
    ...options,
    headers,
  });

  if (!response.ok) {
    let errorDetail = `HTTP ${response.status} ${response.statusText}`;
    try {
      const errorPayload = await response.json();
      if (typeof errorPayload?.detail === "string") {
        errorDetail = errorPayload.detail;
      } else if (Array.isArray(errorPayload?.detail)) {
        errorDetail = errorPayload.detail
          .map((item: { msg?: string }) => item?.msg ?? JSON.stringify(item))
          .join("; ");
      } else if (typeof errorPayload?.message === "string") {
        errorDetail = errorPayload.message;
      }
    } catch {
      const fallbackText = await response.text().catch(() => "");
      if (fallbackText) {
        errorDetail = fallbackText.slice(0, 300);
      }
    }

    if (response.status === 401 && !path.startsWith("/api/auth/login")) {
      notifyAuthExpired();
    }

    throw new ApiRequestError(response.status, errorDetail);
  }

  if (response.status === 204) {
    return undefined as TResponse;
  }

  return (await response.json()) as TResponse;
}

function buildQueryString(params: Record<string, string | number | boolean | null | undefined>): string {
  const searchParams = new URLSearchParams();
  Object.entries(params).forEach(([key, value]) => {
    if (value !== undefined && value !== null && value !== "") {
      searchParams.set(key, String(value));
    }
  });
  const encoded = searchParams.toString();
  return encoded ? `?${encoded}` : "";
}

export function buildScreenshotImageUrl(screenshotPath: string | null | undefined): string | null {
  if (!screenshotPath) return null;
  if (
    screenshotPath.startsWith("http://") ||
    screenshotPath.startsWith("https://") ||
    screenshotPath.startsWith("/api/screenshots/")
  ) {
    return buildAuthenticatedAssetUrl(screenshotPath);
  }
  const normalizedName = screenshotPath.replace(/\\/g, "/").split("/").pop();
  if (!normalizedName) return null;
  return buildAuthenticatedAssetUrl(`/api/screenshots/${encodeURIComponent(normalizedName)}`);
}

function normalizeSpinRecord(raw: Record<string, unknown>): RouletteSpinRecord {
  return {
    id: Number(raw.id ?? 0),
    session_id: Number(raw.session_id ?? 0),
    sequence_number: Number(raw.sequence_number ?? 0),
    winning_number: String(raw.winning_number ?? ""),
    winning_color: (String(raw.winning_color ?? "green") as RouletteColorType),
    detected_at: String(raw.detected_at ?? ""),
    verified_at: raw.verified_at ? String(raw.verified_at) : null,
    verification_status: String(raw.verification_status ?? "manual") as SpinVerificationStatusType,
    recognition_log_id:
      typeof raw.recognition_log_id === "number" ? raw.recognition_log_id : null,
    screenshot_path: (raw.screenshot_url ?? raw.screenshot_path ?? null) as string | null,
    confidence: typeof raw.confidence === "number" ? raw.confidence : null,
    recognition_method: raw.recognition_method ? String(raw.recognition_method) : null,
  };
}

function normalizeSessionRecord(raw: Record<string, unknown>): RouletteSessionRecord {
  return {
    id: Number(raw.id ?? 0),
    name: String(raw.name ?? ""),
    game_profile_id: Number(raw.game_profile_id ?? 0),
    starting_bankroll: Number(raw.starting_bankroll ?? 0),
    ending_bankroll: typeof raw.ending_bankroll === "number" ? raw.ending_bankroll : null,
    currency: String(raw.currency ?? "USD"),
    session_budget: typeof raw.session_budget === "number" ? raw.session_budget : null,
    status: String(raw.status ?? "active") as RouletteSessionRecord["status"],
    started_at: String(raw.started_at ?? ""),
    ended_at: raw.ended_at ? String(raw.ended_at) : null,
    total_spins: Number(raw.spin_count ?? raw.total_spins ?? 0),
    net_profit_loss: Number(raw.net_profit ?? raw.net_profit_loss ?? 0),
  };
}

function normalizeBetRecord(raw: Record<string, unknown>): BetRecord {
  const category = String(raw.bet_type ?? raw.bet_category ?? "red") as BetCategoryType;
  const defaultMultiplier =
    ROULETTE_BET_CATEGORIES.find((item) => item.category === category)?.defaultMultiplier ?? 1;

  return {
    id: Number(raw.id ?? 0),
    session_id: Number(raw.session_id ?? 0),
    spin_id: typeof raw.associated_spin_id === "number" ? raw.associated_spin_id : null,
    bet_category: category,
    bet_selection: String(raw.selection ?? raw.bet_selection ?? ""),
    stake_amount: Number(raw.amount ?? raw.stake_amount ?? 0),
    payout_multiplier: Number(raw.payout_multiplier ?? defaultMultiplier),
    status: String(raw.status ?? "pending") as BetRecord["status"],
    payout_amount: Number(raw.payout ?? raw.payout_amount ?? 0),
    net_profit_loss: Number(raw.net_profit ?? raw.net_profit_loss ?? 0),
    notes: raw.notes ? String(raw.notes) : null,
    placed_at: String(raw.created_at ?? raw.placed_at ?? ""),
    settled_at: raw.settled_at ? String(raw.settled_at) : null,
    record_source: "MANUAL_BET",
  };
}

function normalizeRecognitionFrameResponse(
  raw: Record<string, unknown>
): RecognitionProcessFrameResponse {
  const recognition = (raw.recognition ?? raw) as Record<string, unknown>;
  const lifecycleDecision = (raw.lifecycle_decision ?? {}) as Record<string, unknown>;
  const detectorStatus = (raw.detector_status ?? {}) as Record<string, unknown>;
  const tableAnalysis = (raw.table_analysis ?? null) as Record<string, unknown> | null;
  const rawSpin = (raw.spin ?? null) as Record<string, unknown> | null;

  let tableMetadata = null;
  if (tableAnalysis) {
    const countdownBlock = (tableAnalysis.countdown_timer ?? {}) as Record<string, unknown>;
    const totalBetBlock = (tableAnalysis.total_bet ?? {}) as Record<string, unknown>;
    const chipsBlock = (tableAnalysis.chips ?? {}) as Record<string, unknown>;
    tableMetadata = {
      countdown_seconds:
        typeof countdownBlock.seconds === "number" ? countdownBlock.seconds : null,
      countdown_raw: countdownBlock.raw_text ? String(countdownBlock.raw_text) : null,
      total_bet_amount: typeof totalBetBlock.amount === "number" ? totalBetBlock.amount : null,
      total_bet_raw: totalBetBlock.raw_text ? String(totalBetBlock.raw_text) : null,
      detected_chips_count: typeof chipsBlock.count === "number" ? chipsBlock.count : 0,
      betting_phase: tableAnalysis.betting_phase ? String(tableAnalysis.betting_phase) : null,
      warnings: Array.isArray(tableAnalysis.warnings)
        ? tableAnalysis.warnings.map(String)
        : [],
    };
  }

  const detectedNumber =
    (lifecycleDecision.detected_number ?? recognition.detected_number ?? null) as string | null;

  const rawDollyBox = (recognition.dolly_bbox_normalized ??
    raw.dolly_bbox_normalized ??
    null) as Record<string, unknown> | null;
  const parsedDollyBox: NormalizedRegionBox | null =
    rawDollyBox &&
    typeof rawDollyBox.x === "number" &&
    typeof rawDollyBox.y === "number" &&
    typeof rawDollyBox.width === "number" &&
    typeof rawDollyBox.height === "number"
      ? {
          x: rawDollyBox.x,
          y: rawDollyBox.y,
          width: rawDollyBox.width,
          height: rawDollyBox.height,
        }
      : null;

  const rawDollyFound = recognition.dolly_found ?? raw.dolly_found;

  return {
    detector_state: String(
      detectorStatus.detector_state ?? lifecycleDecision.detector_state ?? "IDLE"
    ),
    robrun_phase: String(
      detectorStatus.lifecycle_state ??
        tableMetadata?.betting_phase ??
        lifecycleDecision.lifecycle_state ??
        "IDLE"
    ),
    detected_number: detectedNumber !== null ? String(detectedNumber) : null,
    confidence: Number(recognition.confidence ?? 0),
    recognition_method: String(recognition.recognition_method ?? "idle"),
    detection_mode: recognition.detection_mode
      ? String(recognition.detection_mode)
      : raw.detection_mode
      ? String(raw.detection_mode)
      : undefined,
    dolly_found: typeof rawDollyFound === "boolean" ? rawDollyFound : undefined,
    dolly_bbox_normalized: parsedDollyBox,
    processing_time_ms: Number(recognition.processing_time_ms ?? 0),
    validation_status: String(recognition.validation_status ?? "unreadable"),
    raw_text: recognition.raw_text ? String(recognition.raw_text) : null,
    preprocessing_version: recognition.preprocessing_version
      ? String(recognition.preprocessing_version)
      : undefined,
    chip_occlusion_detected: Boolean(recognition.chip_occlusion_detected),
    warnings: Array.isArray(recognition.warnings) ? recognition.warnings.map(String) : [],
    screenshot_path: (raw.screenshot_url ?? null) as string | null,
    recognition_log_id:
      typeof raw.recognition_log_id === "number" ? raw.recognition_log_id : null,
    learning_sample_id:
      typeof raw.learning_sample_id === "number" ? raw.learning_sample_id : null,
    spin: rawSpin ? normalizeSpinRecord(rawSpin) : null,
    spin_recorded: Boolean(lifecycleDecision.should_record_spin && rawSpin),
    requires_confirmation: Boolean(lifecycleDecision.requires_confirmation),
    table_metadata: tableMetadata,
  };
}

function normalizeLearningEvaluation(raw: Record<string, unknown>): {
  accuracy: LearningAccuracyMetrics;
  evaluation: LearningEvaluationReport;
} {
  const perNumberRaw = (raw.per_number_errors ?? {}) as Record<
    string,
    { total?: number; errors?: number; error_rate_percent?: number }
  >;
  const perNumberList = Object.entries(perNumberRaw)
    .map(([num, stats]) => ({
      number: num,
      total: Number(stats.total ?? 0),
      errors: Number(stats.errors ?? 0),
      error_rate_percent: Number(stats.error_rate_percent ?? 0),
    }))
    .filter((entry) => entry.errors > 0 || entry.total > 0);

  const bucketsRaw = (raw.confidence_buckets ?? {}) as Record<
    string,
    { total?: number; correct?: number; accuracy_percent?: number | null }
  >;
  const confidenceList = Object.entries(bucketsRaw).map(([bucket, stats]) => ({
    bucket,
    count: Number(stats.total ?? 0),
    correct: Number(stats.correct ?? 0),
    accuracy_percent: Number(stats.accuracy_percent ?? 0),
  }));

  const splitRaw = (raw.split_metrics ?? {}) as Record<
    string,
    { total?: number; correct?: number; accuracy_percent?: number | null }
  >;
  const splitAccuracy: LearningAccuracyMetrics["split_accuracy"] = {};
  Object.entries(splitRaw).forEach(([splitName, stats]) => {
    splitAccuracy[splitName] = {
      total: Number(stats.total ?? 0),
      correct: Number(stats.correct ?? 0),
      accuracy_percent: Number(stats.accuracy_percent ?? 0),
    };
  });

  const recommendationRaw = (raw.recommendation ?? {}) as {
    status?: string;
    summary?: string;
    actions?: string[];
    model_trained?: boolean;
  };

  const accuracy: LearningAccuracyMetrics = {
    total_samples: Number(raw.total_samples ?? 0),
    verified_samples: Number(raw.verified_samples ?? 0),
    evaluated_samples: Number(raw.verified_samples ?? 0),
    correct_samples: Number(raw.correct_predictions ?? 0),
    incorrect_samples: Number(raw.incorrect_predictions ?? 0),
    accuracy_percent: Number(raw.overall_accuracy_percent ?? 0),
    average_processing_time_ms: Number(raw.average_processing_time_ms ?? 0),
    per_number_errors: perNumberList,
    confidence_distribution: confidenceList,
    split_accuracy: splitAccuracy,
  };

  const actionItems = Array.isArray(recommendationRaw.actions) ? recommendationRaw.actions : [];
  const evaluation: LearningEvaluationReport = {
    verified_count: Number(raw.verified_samples ?? 0),
    target_count: Number(raw.target_sample_count ?? 100),
    ready_for_evaluation: Boolean(raw.is_target_reached),
    accuracy_percent: Number(raw.overall_accuracy_percent ?? 0),
    unseen_test_accuracy_percent: splitRaw.test?.accuracy_percent ?? null,
    status_summary: String(
      recommendationRaw.summary ??
        "Verify 100 captured screenshots to evaluate OCR adequacy vs. preprocessing or template tuning."
    ),
    recommendations: actionItems.map((actionText, idx) => ({
      category: String(recommendationRaw.status ?? "diagnostic"),
      priority: idx === 0 ? "high" : "medium",
      title: `Action ${idx + 1} (${String(recommendationRaw.status ?? "recommendation").replace(/_/g, " ")})`,
      detail: String(actionText),
    })),
    model_training_claimed: Boolean(raw.model_trained ?? false),
  };

  return { accuracy, evaluation };
}

export const rouletteApiClient = {
  // ---- Health & Private Access Auth ----
  getBackendHealth(): Promise<BackendHealthStatusResponse> {
    return requestJson<BackendHealthStatusResponse>("/api/health");
  },

  getAuthStatus(): Promise<AuthStatusResponse> {
    return requestJson<AuthStatusResponse>("/api/auth/status");
  },

  loginWithPasscode(payload: {
    passcode: string;
    display_name?: string;
  }): Promise<AuthLoginResponse> {
    return requestJson<AuthLoginResponse>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify({
        passcode: payload.passcode,
        display_name: payload.display_name?.trim() || undefined,
      }),
    });
  },

  async logoutSession(): Promise<void> {
    try {
      await requestJson<Record<string, unknown>>("/api/auth/logout", {
        method: "POST",
      });
    } catch {
      // Always complete client-side sign-out even if token is already expired
    } finally {
      clearStoredAuthSession();
    }
  },

  // ---- Profiles ----
  listProfiles(): Promise<GameProfileRecord[]> {
    return requestJson<GameProfileRecord[]>("/api/profiles");
  },

  createProfile(payload: GameProfilePayload): Promise<GameProfileRecord> {
    return requestJson<GameProfileRecord>("/api/profiles", {
      method: "POST",
      body: JSON.stringify(payload),
    });
  },

  updateProfile(profileId: number, payload: Partial<GameProfilePayload>): Promise<GameProfileRecord> {
    return requestJson<GameProfileRecord>(`/api/profiles/${profileId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  deleteProfile(profileId: number): Promise<void> {
    return requestJson<void>(`/api/profiles/${profileId}`, {
      method: "DELETE",
    });
  },

  rememberScreenLayout(
    profileId: number,
    payload: {
      screen_width: number;
      screen_height: number;
      region_x: number;
      region_y: number;
      region_width: number;
      region_height: number;
      secondary_regions?: Partial<
        Record<Exclude<RobRunRegionKey, "winning_number">, NormalizedRegionBox>
      >;
      table_quad?: [number, number][];
      zero_column_ratio?: number;
      detection_mode?: DetectionModeType;
      source_label?: string;
    }
  ): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>(
      `/api/profiles/${profileId}/remember-screen-layout`,
      {
        method: "POST",
        body: JSON.stringify(payload),
      }
    );
  },

  matchScreenLayout(
    profileId: number,
    width: number,
    height: number
  ): Promise<MatchScreenLayoutResponse> {
    const query = buildQueryString({ width, height });
    return requestJson<MatchScreenLayoutResponse>(
      `/api/profiles/${profileId}/match-screen-layout${query}`
    );
  },

  // ---- Sessions ----
  async listSessions(): Promise<RouletteSessionRecord[]> {
    const rawList = await requestJson<Array<Record<string, unknown>>>("/api/sessions");
    return rawList.map(normalizeSessionRecord);
  },

  async createSession(payload: {
    name: string;
    game_profile_id: number;
    starting_bankroll: number;
    currency: string;
    session_budget?: number | null;
  }): Promise<RouletteSessionRecord> {
    const raw = await requestJson<Record<string, unknown>>("/api/sessions", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    return normalizeSessionRecord(raw);
  },

  async updateSession(
    sessionId: number,
    payload: Partial<{
      name: string;
      starting_bankroll: number;
      currency: string;
      session_budget: number | null;
    }>
  ): Promise<RouletteSessionRecord> {
    const raw = await requestJson<Record<string, unknown>>(`/api/sessions/${sessionId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    return normalizeSessionRecord(raw);
  },

  async pauseSession(sessionId: number): Promise<RouletteSessionRecord> {
    const raw = await requestJson<Record<string, unknown>>(`/api/sessions/${sessionId}/pause`, {
      method: "POST",
    });
    return normalizeSessionRecord(raw);
  },

  async resumeSession(sessionId: number): Promise<RouletteSessionRecord> {
    const raw = await requestJson<Record<string, unknown>>(`/api/sessions/${sessionId}/resume`, {
      method: "POST",
    });
    return normalizeSessionRecord(raw);
  },

  async endSession(sessionId: number): Promise<RouletteSessionRecord> {
    const raw = await requestJson<Record<string, unknown>>(`/api/sessions/${sessionId}/end`, {
      method: "POST",
    });
    return normalizeSessionRecord(raw);
  },

  // ---- Spins ----
  async listSpins(filters?: {
    session_id?: number;
    winning_number?: string;
    winning_color?: string;
    verification_status?: string;
    limit?: number;
    offset?: number;
  }): Promise<RouletteSpinRecord[]> {
    const query = buildQueryString(filters ?? {});
    const rawList = await requestJson<Array<Record<string, unknown>>>(`/api/spins${query}`);
    return rawList.map(normalizeSpinRecord);
  },

  async createManualSpin(payload: {
    session_id: number;
    winning_number: string;
    verification_status?: string;
  }): Promise<RouletteSpinRecord> {
    const raw = await requestJson<Record<string, unknown>>("/api/spins", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    return normalizeSpinRecord(raw);
  },

  async updateSpin(
    spinId: number,
    payload: {
      winning_number: string;
      verification_status?: string;
    }
  ): Promise<RouletteSpinRecord> {
    const raw = await requestJson<Record<string, unknown>>(`/api/spins/${spinId}`, {
      method: "PUT",
      body: JSON.stringify(payload),
    });
    return normalizeSpinRecord(raw);
  },

  deleteSpin(spinId: number): Promise<void> {
    return requestJson<void>(`/api/spins/${spinId}`, {
      method: "DELETE",
    });
  },

  // ---- Recognition ----
  async processRecognitionFrame(payload: {
    cropped_frame_base64: string;
    full_frame_base64?: string | null;
    profile_id: number;
    session_id: number;
    force_capture?: boolean;
    screen_width?: number;
    screen_height?: number;
    crop_bounds?: NormalizedRegionBox | null;
    detection_mode?: DetectionModeType;
    table_quad?: [number, number][] | null;
    zero_column_ratio?: number | null;
  }): Promise<RecognitionProcessFrameResponse> {
    const raw = await requestJson<Record<string, unknown>>("/api/recognition/process-frame", {
      method: "POST",
      body: JSON.stringify({
        cropped_image_base64: payload.cropped_frame_base64,
        full_frame_base64: payload.full_frame_base64 ?? null,
        profile_id: payload.profile_id,
        session_id: payload.session_id,
        force_capture: Boolean(payload.force_capture),
        already_cropped: true,
        run_table_analysis: Boolean(payload.full_frame_base64),
        frame_width: payload.screen_width ?? null,
        frame_height: payload.screen_height ?? null,
        crop_bounds: payload.crop_bounds ?? null,
        detection_mode: payload.detection_mode ?? null,
        table_quad: payload.table_quad ?? null,
        zero_column_ratio: payload.zero_column_ratio ?? null,
      }),
    });
    return normalizeRecognitionFrameResponse(raw);
  },

  async testRecognitionCrop(payload: {
    cropped_frame_base64: string;
    full_frame_base64?: string | null;
    profile_id: number;
    screen_width?: number;
    screen_height?: number;
    crop_bounds?: NormalizedRegionBox | null;
    detection_mode?: DetectionModeType;
    table_quad?: [number, number][] | null;
    zero_column_ratio?: number | null;
  }): Promise<RecognitionProcessFrameResponse> {
    const raw = await requestJson<Record<string, unknown>>("/api/recognition/test-crop", {
      method: "POST",
      body: JSON.stringify({
        cropped_image_base64: payload.cropped_frame_base64,
        full_frame_base64: payload.full_frame_base64 ?? null,
        profile_id: payload.profile_id,
        already_cropped: true,
        run_table_analysis: Boolean(payload.full_frame_base64),
        frame_width: payload.screen_width ?? null,
        frame_height: payload.screen_height ?? null,
        crop_bounds: payload.crop_bounds ?? null,
        detection_mode: payload.detection_mode ?? null,
        table_quad: payload.table_quad ?? null,
        zero_column_ratio: payload.zero_column_ratio ?? null,
      }),
    });
    return normalizeRecognitionFrameResponse(raw);
  },

  confirmRecognitionResult(payload: {
    session_id: number;
    profile_id?: number;
    recognition_log_id?: number | null;
    learning_sample_id?: number | null;
    spin_id?: number | null;
    confirmed_number?: string;
  }): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/recognition/confirm", {
      method: "POST",
      body: JSON.stringify({
        session_id: payload.session_id,
        recognition_log_id: payload.recognition_log_id ?? null,
        learning_sample_id: payload.learning_sample_id ?? null,
        spin_id: payload.spin_id ?? null,
      }),
    });
  },

  correctRecognitionResult(payload: {
    session_id: number;
    profile_id?: number;
    recognition_log_id?: number | null;
    learning_sample_id?: number | null;
    spin_id?: number | null;
    corrected_number: string;
  }): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/recognition/correct", {
      method: "POST",
      body: JSON.stringify({
        session_id: payload.session_id,
        recognition_log_id: payload.recognition_log_id ?? null,
        learning_sample_id: payload.learning_sample_id ?? null,
        spin_id: payload.spin_id ?? null,
        corrected_number: payload.corrected_number,
      }),
    });
  },

  getRecognitionStatus(profileId?: number, sessionId?: number): Promise<Record<string, unknown>> {
    const query = buildQueryString({ profile_id: profileId, session_id: sessionId });
    return requestJson<Record<string, unknown>>(`/api/recognition/status${query}`);
  },

  resetRecognitionState(payload?: {
    profile_id?: number;
    session_id?: number;
    reason?: string;
  }): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/recognition/reset-state", {
      method: "POST",
      body: JSON.stringify({
        profile_id: payload?.profile_id ?? null,
        session_id: payload?.session_id ?? null,
      }),
    });
  },

  // ---- Learning Center ----
  async getLearningProgress(_profileId?: number): Promise<LearningProgressSummary> {
    const raw = await requestJson<Record<string, unknown>>("/api/learning/progress");
    return {
      verified_count: Number(raw.verified_count ?? 0),
      target_count: Number(raw.target_count ?? 100),
      progress_percent: Number(raw.progress_percent ?? 0),
      total_samples: Number(raw.total_samples ?? 0),
      unverified_count: Number(raw.unverified_count ?? 0),
      reached_target: Boolean(raw.target_reached ?? false),
      split_counts: (raw.split_counts ?? undefined) as Record<string, number> | undefined,
    };
  },

  async listLearningSamples(filters?: {
    profile_id?: number;
    is_verified?: boolean;
    limit?: number;
  }): Promise<LearningSampleRecord[]> {
    const query = buildQueryString({
      game_profile_id: filters?.profile_id,
      is_verified: filters?.is_verified,
      limit: filters?.limit,
    });
    const rawList = await requestJson<Array<Record<string, unknown>>>(
      `/api/learning/samples${query}`
    );
    return rawList.map((raw) => ({
      id: Number(raw.id ?? 0),
      game_profile_id: typeof raw.game_profile_id === "number" ? raw.game_profile_id : null,
      recognition_log_id:
        typeof raw.recognition_log_id === "number" ? raw.recognition_log_id : null,
      detected_number: raw.detected_number ? String(raw.detected_number) : null,
      confirmed_number: raw.confirmed_number ? String(raw.confirmed_number) : null,
      screenshot_path: String(raw.screenshot_url ?? raw.screenshot_path ?? ""),
      confidence: Number(raw.confidence ?? 0),
      recognition_method: String(raw.recognition_method ?? ""),
      preprocessing_version: String(raw.preprocessing_version ?? ""),
      is_verified: Boolean(raw.is_verified),
      is_correct: typeof raw.is_correct === "boolean" ? raw.is_correct : null,
      dataset_split: raw.dataset_split ? String(raw.dataset_split) : null,
      created_at: String(raw.created_at ?? ""),
      verified_at: raw.verified_at ? String(raw.verified_at) : null,
    }));
  },

  async confirmLearningSample(payload: {
    sample_id: number;
    confirmed_number: string;
  }): Promise<LearningSampleRecord> {
    const raw = await requestJson<Record<string, unknown>>("/api/learning/samples/confirm", {
      method: "POST",
      body: JSON.stringify(payload),
    });
    const sample = (raw.sample ?? raw) as Record<string, unknown>;
    return {
      id: Number(sample.id ?? payload.sample_id),
      game_profile_id:
        typeof sample.game_profile_id === "number" ? sample.game_profile_id : null,
      recognition_log_id:
        typeof sample.recognition_log_id === "number" ? sample.recognition_log_id : null,
      detected_number: sample.detected_number ? String(sample.detected_number) : null,
      confirmed_number: sample.confirmed_number ? String(sample.confirmed_number) : null,
      screenshot_path: String(sample.screenshot_url ?? sample.screenshot_path ?? ""),
      confidence: Number(sample.confidence ?? 0),
      recognition_method: String(sample.recognition_method ?? ""),
      preprocessing_version: String(sample.preprocessing_version ?? ""),
      is_verified: Boolean(sample.is_verified),
      is_correct: typeof sample.is_correct === "boolean" ? sample.is_correct : null,
      dataset_split: sample.dataset_split ? String(sample.dataset_split) : null,
      created_at: String(sample.created_at ?? ""),
      verified_at: sample.verified_at ? String(sample.verified_at) : null,
    };
  },

  async getLearningAccuracy(_profileId?: number): Promise<LearningAccuracyMetrics> {
    const raw = await requestJson<Record<string, unknown>>("/api/learning/accuracy");
    return normalizeLearningEvaluation(raw).accuracy;
  },

  async getLearningEvaluation(_profileId?: number): Promise<LearningEvaluationReport> {
    const raw = await requestJson<Record<string, unknown>>("/api/learning/evaluation");
    return normalizeLearningEvaluation(raw).evaluation;
  },

  async getTemplateBankSummary(profileId?: number): Promise<TemplateBankSummary> {
    const query = buildQueryString({ profile_id: profileId });
    const raw = await requestJson<Record<string, unknown>>(`/api/learning/templates${query}`);
    const coveredNumbers = Array.isArray(raw.covered_numbers)
      ? raw.covered_numbers.map(String)
      : [];
    const countsByNumberRaw = (raw.template_counts_by_number ?? {}) as Record<string, unknown>;
    const templateCountsByNumber: Record<string, number> = {};
    Object.entries(countsByNumberRaw).forEach(([numberKey, countValue]) => {
      templateCountsByNumber[numberKey] = Number(countValue ?? 0);
    });

    return {
      profile_id: typeof raw.profile_id === "number" ? raw.profile_id : profileId ?? null,
      total_templates: Number(raw.total_templates ?? 0),
      covered_numbers: coveredNumbers,
      covered_count: Number(raw.covered_count ?? coveredNumbers.length),
      template_counts_by_number: templateCountsByNumber,
      last_refreshed_at: raw.last_refreshed_at ? String(raw.last_refreshed_at) : null,
      auto_learn_active: Boolean(raw.auto_learn_active ?? true),
    };
  },

  // ---- Betting & Bankroll ----
  async listBets(sessionId?: number): Promise<BetRecord[]> {
    const query = buildQueryString({ session_id: sessionId });
    const rawList = await requestJson<Array<Record<string, unknown>>>(`/api/bets${query}`);
    return rawList.map(normalizeBetRecord);
  },

  async createBet(payload: {
    session_id: number;
    spin_id?: number | null;
    bet_category: BetCategoryType;
    bet_selection: string;
    stake_amount: number;
    payout_multiplier?: number;
    notes?: string;
  }): Promise<BetRecord> {
    const customMultipliers =
      typeof payload.payout_multiplier === "number" && payload.payout_multiplier > 0
        ? { [payload.bet_category]: payload.payout_multiplier }
        : undefined;

    const raw = await requestJson<Record<string, unknown>>("/api/bets", {
      method: "POST",
      body: JSON.stringify({
        session_id: payload.session_id,
        associated_spin_id: payload.spin_id ?? null,
        bet_type: payload.bet_category,
        selection: payload.bet_selection,
        amount: payload.stake_amount,
        custom_multipliers: customMultipliers,
        auto_settle_if_spin_linked: true,
      }),
    });
    return normalizeBetRecord(raw);
  },

  async settleBet(
    betId: number,
    payload: {
      winning_number?: string;
      spin_id?: number;
    }
  ): Promise<BetRecord> {
    const raw = await requestJson<Record<string, unknown>>(`/api/bets/${betId}/settle`, {
      method: "POST",
      body: JSON.stringify({
        winning_number: payload.winning_number ?? null,
        spin_id: payload.spin_id ?? null,
      }),
    });
    return normalizeBetRecord(raw);
  },

  async refundBet(betId: number): Promise<BetRecord> {
    const raw = await requestJson<Record<string, unknown>>(`/api/bets/${betId}/refund`, {
      method: "POST",
    });
    return normalizeBetRecord(raw);
  },

  deleteBet(betId: number): Promise<void> {
    return requestJson<void>(`/api/bets/${betId}`, {
      method: "DELETE",
    });
  },

  async getBankrollOverview(sessionId?: number): Promise<BankrollOverviewResponse> {
    const query = buildQueryString({ session_id: sessionId });
    const raw = await requestJson<Record<string, unknown>>(`/api/bankroll${query}`);

    const rawProgression = Array.isArray(raw.bankroll_progression)
      ? (raw.bankroll_progression as Array<Record<string, unknown>>)
      : [];
    const balanceByTxId = new Map<number, number>();
    const progression = rawProgression.map((point, index) => {
      const txId = Number(point.transaction_id ?? 0);
      const balance = Number(point.balance ?? 0);
      if (txId > 0) balanceByTxId.set(txId, balance);
      return {
        timestamp: String(point.timestamp ?? ""),
        label: `#${point.step ?? index + 1}`,
        balance,
        delta: Number(point.amount ?? 0),
        transaction_type: String(point.transaction_type ?? ""),
      };
    });

    const rawSessionPnl = Array.isArray(raw.session_pnl)
      ? (raw.session_pnl as Array<Record<string, unknown>>)
      : [];
    const sessionPnl = rawSessionPnl.map((item) => ({
      session_id: Number(item.session_id ?? 0),
      session_name: String(item.session_name ?? ""),
      net_profit_loss: Number(item.net_profit ?? item.net_profit_loss ?? 0),
      total_wagered: Number(item.total_wagered ?? 0),
      total_bets: Number(item.bet_count ?? item.total_bets ?? 0),
    }));

    const rawCategories = Array.isArray(raw.category_performance)
      ? (raw.category_performance as Array<Record<string, unknown>>)
      : [];
    const categoryPerformance = rawCategories.map((item) => ({
      category: String(item.bet_type ?? item.category ?? ""),
      bets: Number(item.count ?? item.bets ?? 0),
      wins: Number(item.wins ?? 0),
      losses: Number(item.losses ?? 0),
      total_wagered: Number(item.wagered ?? item.total_wagered ?? 0),
      net_profit_loss: Number(item.net_profit ?? item.net_profit_loss ?? 0),
      roi_percent: Number(item.roi_percent ?? 0),
    }));

    const rawWinLoss = Array.isArray(raw.win_loss_distribution)
      ? (raw.win_loss_distribution as Array<Record<string, unknown>>)
      : [];
    const winLossDist = rawWinLoss.map((item) => ({
      name: String(item.status ?? item.name ?? "").toUpperCase(),
      value: Number(item.count ?? item.value ?? 0),
    }));

    const rawTxs = Array.isArray(raw.transactions)
      ? (raw.transactions as Array<Record<string, unknown>>)
      : [];
    const transactions = rawTxs.map((tx) => {
      const txId = Number(tx.id ?? 0);
      return {
        id: txId,
        session_id: typeof tx.session_id === "number" ? tx.session_id : null,
        bet_id: typeof tx.bet_id === "number" ? tx.bet_id : null,
        transaction_type: String(tx.transaction_type ?? ""),
        amount: Number(tx.amount ?? 0),
        balance_after: balanceByTxId.get(txId) ?? Number(raw.current_bankroll ?? 0),
        notes: tx.description ? String(tx.description) : null,
        created_at: String(tx.created_at ?? ""),
      };
    });

    const wonCount = winLossDist.find((item) => item.name === "WON")?.value ?? 0;
    const lostCount = winLossDist.find((item) => item.name === "LOST")?.value ?? 0;
    const refundedCount = winLossDist.find((item) => item.name === "REFUNDED")?.value ?? 0;

    return {
      current_bankroll: Number(raw.current_bankroll ?? 0),
      starting_bankroll: Number(raw.starting_bankroll ?? 0),
      currency: String(raw.currency ?? "USD"),
      session_budget: typeof raw.session_budget === "number" ? raw.session_budget : null,
      session_bankroll_change: Number(raw.session_bankroll_change ?? 0),
      total_wagered: Number(raw.total_wagered ?? 0),
      total_returns: Number(raw.total_returns ?? 0),
      net_profit_loss: Number(raw.net_profit_loss ?? 0),
      total_bets: Number(raw.total_bets ?? 0),
      settled_bets: Number(raw.settled_bets ?? 0),
      won_bets: wonCount,
      lost_bets: lostCount,
      refunded_bets: refundedCount,
      win_rate: Number(raw.win_rate ?? 0),
      loss_rate: Number(raw.loss_rate ?? 0),
      roi_percent: Number(raw.roi_percent ?? 0),
      largest_win: Number(raw.largest_win ?? 0),
      largest_loss: Number(raw.largest_loss ?? 0),
      bankroll_progression: progression,
      session_pnl: sessionPnl,
      category_performance: categoryPerformance,
      win_loss_distribution: winLossDist,
      transactions,
    };
  },

  createBankrollTransaction(payload: {
    session_id?: number | null;
    transaction_type: "deposit" | "withdrawal" | "adjustment";
    amount: number;
    notes?: string;
  }): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/bankroll/transactions", {
      method: "POST",
      body: JSON.stringify({
        session_id: payload.session_id ?? null,
        transaction_type: payload.transaction_type,
        amount: payload.amount,
        description: payload.notes ?? "",
      }),
    });
  },

  updateBankrollSettings(payload: {
    session_id?: number | null;
    starting_bankroll: number;
    currency: string;
    session_budget?: number | null;
  }): Promise<Record<string, unknown>> {
    return requestJson<Record<string, unknown>>("/api/bankroll/settings", {
      method: "PUT",
      body: JSON.stringify(payload),
    });
  },

  // ---- Analytics ----
  async getAnalyticsOverview(filters?: {
    session_id?: number;
    last_n?: number;
    start_date?: string;
    end_date?: string;
    variant?: string;
  }): Promise<AnalyticsOverviewResponse> {
    const query = buildQueryString(filters ?? {});
    const [raw, recentSpins] = await Promise.all([
      requestJson<Record<string, unknown>>(`/api/analytics/overview${query}`),
      rouletteApiClient.listSpins({ session_id: filters?.session_id, limit: 20 }).catch(() => []),
    ]);

    const distributions = (raw.distributions ?? {}) as Record<
      string,
      Record<string, { count?: number; percentage?: number }>
    >;
    const streaksRoot = (raw.streaks ?? {}) as {
      active_color_streak?: { color?: string | null; length?: number };
      streaks?: Record<string, { current_streak?: number; longest_streak?: number }>;
    };

    const redMax = streaksRoot.streaks?.red?.longest_streak ?? 0;
    const blackMax = streaksRoot.streaks?.black?.longest_streak ?? 0;
    const greenMax = streaksRoot.streaks?.green?.longest_streak ?? 0;
    let longestColorValue: string | null = null;
    let longestColorLen = 0;
    if (redMax >= blackMax && redMax >= greenMax && redMax > 0) {
      longestColorValue = "red";
      longestColorLen = redMax;
    } else if (blackMax >= redMax && blackMax >= greenMax && blackMax > 0) {
      longestColorValue = "black";
      longestColorLen = blackMax;
    } else if (greenMax > 0) {
      longestColorValue = "green";
      longestColorLen = greenMax;
    }

    const latestRaw = (raw.latest_spin ?? null) as Record<string, unknown> | null;

    return {
      total_spins: Number(raw.total_spins ?? 0),
      variant: String(raw.variant ?? "european") as RouletteVariantType,
      latest_spin: latestRaw ? normalizeSpinRecord(latestRaw) : recentSpins[0] ?? null,
      red_count: Number(distributions.colors?.red?.count ?? 0),
      black_count: Number(distributions.colors?.black?.count ?? 0),
      green_count: Number(distributions.colors?.green?.count ?? 0),
      red_percent: Number(raw.red_percentage ?? 0),
      black_percent: Number(raw.black_percentage ?? 0),
      green_percent: Number(raw.green_percentage ?? 0),
      odd_count: Number(distributions.parity?.odd?.count ?? 0),
      even_count: Number(distributions.parity?.even?.count ?? 0),
      odd_percent: Number(raw.odd_percentage ?? 0),
      even_percent: Number(raw.even_percentage ?? 0),
      low_count: Number(distributions.range_groups?.low?.count ?? 0),
      high_count: Number(distributions.range_groups?.high?.count ?? 0),
      low_percent: Number(raw.low_percentage ?? 0),
      high_percent: Number(raw.high_percentage ?? 0),
      current_color_streak: {
        value: streaksRoot.active_color_streak?.color ?? null,
        length: Number(streaksRoot.active_color_streak?.length ?? 0),
      },
      longest_color_streak: {
        value: longestColorValue,
        length: longestColorLen,
      },
      recent_spins: recentSpins,
    };
  },

  async getAnalyticsFrequency(filters?: {
    session_id?: number;
    last_n?: number;
    start_date?: string;
    end_date?: string;
    variant?: string;
  }): Promise<AnalyticsFrequencyResponse> {
    const query = buildQueryString(filters ?? {});
    const raw = await requestJson<Record<string, unknown>>(`/api/analytics/frequency${query}`);
    const rawEntries = Array.isArray(raw.frequencies)
      ? (raw.frequencies as Array<Record<string, unknown>>)
      : [];

    const mapFrequencyEntry = (item: Record<string, unknown>) => ({
      number: String(item.number ?? ""),
      color: String(item.color ?? "black") as RouletteColorType,
      count: Number(item.count ?? 0),
      observed_percent: Number(item.observed_pct ?? item.observed_percent ?? 0),
      theoretical_percent: Number(item.theoretical_pct ?? item.theoretical_percent ?? 2.7),
      deviation_percent: Number(item.deviation_pct ?? item.deviation_percent ?? 0),
      spins_since_last_seen:
        item.spins_since_last_seen !== undefined && item.spins_since_last_seen !== null
          ? Number(item.spins_since_last_seen)
          : null,
      never_seen: Boolean(item.never_seen ?? item.spins_since_last_seen === null),
    });

    const rawHot = Array.isArray(raw.hot_numbers)
      ? (raw.hot_numbers as Array<Record<string, unknown>>)
      : [];
    const rawCold = Array.isArray(raw.cold_numbers)
      ? (raw.cold_numbers as Array<Record<string, unknown>>)
      : [];
    const rawOverdue = Array.isArray(raw.most_overdue_numbers)
      ? (raw.most_overdue_numbers as Array<Record<string, unknown>>)
      : [];

    return {
      total_spins: Number(raw.total_spins ?? 0),
      variant: String(raw.variant ?? "european") as RouletteVariantType,
      theoretical_percent: Number(raw.theoretical_number_pct ?? raw.theoretical_percent ?? 2.7),
      frequencies: rawEntries.map(mapFrequencyEntry),
      hot_numbers: rawHot.map(mapFrequencyEntry),
      cold_numbers: rawCold.map(mapFrequencyEntry),
      most_overdue_numbers: rawOverdue.map(mapFrequencyEntry),
    };
  },

  async getAnalyticsDistribution(filters?: {
    session_id?: number;
    last_n?: number;
    start_date?: string;
    end_date?: string;
    variant?: string;
  }): Promise<AnalyticsDistributionResponse> {
    const query = buildQueryString(filters ?? {});
    const raw = await requestJson<Record<string, unknown>>(`/api/analytics/distribution${query}`);
    const variant = (filters?.variant ?? "european") as RouletteVariantType;
    const totalSlots = variant === "american" ? 38 : 37;
    const zeroSlots = variant === "american" ? 2 : 1;
    const halfTheory = Number(((18 / totalSlots) * 100).toFixed(2));
    const thirdTheory = Number(((12 / totalSlots) * 100).toFixed(2));
    const zeroTheory = Number(((zeroSlots / totalSlots) * 100).toFixed(2));

    const mapBlock = (
      block: Record<string, { count?: number; percentage?: number }> | undefined,
      keys: Array<{ key: string; label: string; theory: number }>
    ): DistributionBucketItem[] =>
      keys.map(({ key, label, theory }) => ({
        label,
        count: Number(block?.[key]?.count ?? 0),
        observed_percent: Number(block?.[key]?.percentage ?? 0),
        theoretical_percent: theory,
      }));

    return {
      total_spins: Number(raw.total_spins ?? 0),
      variant,
      colors: mapBlock(raw.colors as Record<string, { count?: number; percentage?: number }>, [
        { key: "red", label: "Red", theory: halfTheory },
        { key: "black", label: "Black", theory: halfTheory },
        { key: "green", label: "Green", theory: zeroTheory },
      ]),
      parity: mapBlock(raw.parity as Record<string, { count?: number; percentage?: number }>, [
        { key: "odd", label: "Odd", theory: halfTheory },
        { key: "even", label: "Even", theory: halfTheory },
        { key: "zero", label: "Zero", theory: zeroTheory },
      ]),
      ranges: mapBlock(
        raw.range_groups as Record<string, { count?: number; percentage?: number }>,
        [
          { key: "low", label: "Low 1-18", theory: halfTheory },
          { key: "high", label: "High 19-36", theory: halfTheory },
          { key: "zero", label: "Zero", theory: zeroTheory },
        ]
      ),
      dozens: mapBlock(raw.dozens as Record<string, { count?: number; percentage?: number }>, [
        { key: "1st", label: "1st 12", theory: thirdTheory },
        { key: "2nd", label: "2nd 12", theory: thirdTheory },
        { key: "3rd", label: "3rd 12", theory: thirdTheory },
      ]),
      columns: mapBlock(raw.columns as Record<string, { count?: number; percentage?: number }>, [
        { key: "1st", label: "Col 1", theory: thirdTheory },
        { key: "2nd", label: "Col 2", theory: thirdTheory },
        { key: "3rd", label: "Col 3", theory: thirdTheory },
      ]),
    };
  },

  async getAnalyticsStreaks(filters?: {
    session_id?: number;
    last_n?: number;
    start_date?: string;
    end_date?: string;
    variant?: string;
  }): Promise<AnalyticsStreaksResponse> {
    const query = buildQueryString(filters ?? {});
    const raw = await requestJson<Record<string, unknown>>(`/api/analytics/streaks${query}`);
    const streaksMap = (raw.streaks ?? {}) as Record<
      string,
      { current_streak?: number; longest_streak?: number }
    >;
    const repeated = (raw.repeated_number ?? {}) as {
      current_number?: string | null;
      current_streak?: number;
      longest_number?: string | null;
      longest_streak?: number;
    };

    const pick = (keys: string[]) =>
      keys.map((key) => ({
        label: key,
        current_streak: Number(streaksMap[key]?.current_streak ?? 0),
        longest_streak: Number(streaksMap[key]?.longest_streak ?? 0),
      }));

    const repeatedNumbers = [];
    if (repeated.longest_number && Number(repeated.longest_streak ?? 0) >= 2) {
      repeatedNumbers.push({
        number: repeated.longest_number,
        longest_consecutive_repeat: Number(repeated.longest_streak ?? 0),
        current_consecutive_repeat:
          repeated.current_number === repeated.longest_number
            ? Number(repeated.current_streak ?? 0)
            : 0,
        repeat_occurrences: Math.max(1, Number(repeated.longest_streak ?? 1) - 1),
      });
    }

    return {
      total_spins: Number(raw.total_spins ?? 0),
      color_streaks: pick(["red", "black", "green"]),
      parity_streaks: pick(["odd", "even"]),
      range_streaks: pick(["low", "high"]),
      repeated_numbers: repeatedNumbers,
    };
  },

  async getAnalyticsSessions(): Promise<SessionAnalyticsSummaryItem[]> {
    const raw = await requestJson<{ sessions?: Array<Record<string, unknown>> }>(
      "/api/analytics/sessions"
    );
    const items = Array.isArray(raw.sessions) ? raw.sessions : [];
    return items.map((item) => ({
      session_id: Number(item.session_id ?? 0),
      session_name: String(item.name ?? item.session_name ?? ""),
      status: String(item.status ?? "active") as SessionAnalyticsSummaryItem["status"],
      started_at: String(item.started_at ?? ""),
      ended_at: item.ended_at ? String(item.ended_at) : null,
      total_spins: Number(item.spin_count ?? item.total_spins ?? 0),
      bet_count: Number(item.bet_count ?? 0),
      win_rate: Number(item.win_rate ?? 0),
      total_wagered: Number(item.total_wagered ?? 0),
      starting_bankroll: Number(item.starting_bankroll ?? 0),
      ending_bankroll: typeof item.ending_bankroll === "number" ? item.ending_bankroll : null,
      net_profit_loss: Number(item.net_profit ?? item.net_profit_loss ?? 0),
    }));
  },

  // ---- Backups ----
  async listBackups(): Promise<BackupFileRecord[]> {
    const raw = await requestJson<{ backups?: BackupFileRecord[] } | BackupFileRecord[]>(
      "/api/backups/list"
    );
    if (Array.isArray(raw)) return raw;
    return Array.isArray(raw.backups) ? raw.backups : [];
  },

  createDatabaseBackup(): Promise<BackupFileRecord> {
    return requestJson<BackupFileRecord>("/api/backups/database", {
      method: "POST",
    });
  },

  createScreenshotsBackup(): Promise<BackupFileRecord> {
    return requestJson<BackupFileRecord>("/api/backups/screenshots", {
      method: "POST",
    });
  },
};
