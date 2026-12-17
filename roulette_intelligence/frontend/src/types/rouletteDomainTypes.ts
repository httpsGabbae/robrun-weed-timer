export type RouletteVariantType = "european" | "american" | "custom";

export type DetectionModeType = "dolly_marker" | "ocr_badge";

export type RouletteColorType = "red" | "black" | "green";

export type SessionStatusType = "active" | "paused" | "ended";

export type SpinVerificationStatusType =
  | "auto_verified"
  | "user_confirmed"
  | "user_corrected"
  | "pending"
  | "manual";

export type DetectorStateType =
  | "IDLE"
  | "WAITING_FOR_NEW_RESULT"
  | "POTENTIAL_RESULT"
  | "RESULT_STABILIZING"
  | "RESULT_DETECTED"
  | "AWAITING_CONFIRMATION"
  | "RESULT_RECORDED"
  | "ERROR";

export type RobRunPhaseType =
  | "IDLE"
  | "BETTING_OPEN"
  | "BETTING_CLOSED"
  | "SPINNING"
  | "RESULT_ANNOUNCED"
  | "RESULT_VERIFIED";

export type RobRunRegionKey =
  | "winning_number"
  | "countdown_timer"
  | "total_bet"
  | "betting_grid"
  | "outside_bets"
  | "dozens"
  | "payout_columns"
  | "chips";

export type BetCategoryType =
  | "straight_up"
  | "split"
  | "street"
  | "corner"
  | "six_line"
  | "red"
  | "black"
  | "odd"
  | "even"
  | "low"
  | "high"
  | "dozen"
  | "column";

export type NavigationPageId =
  | "dashboard"
  | "live-monitor"
  | "spin-history"
  | "analytics"
  | "betting-tracker"
  | "sessions"
  | "learning-center"
  | "game-profiles"
  | "settings";

export interface NormalizedRegionBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface RecognitionPreprocessingSettings {
  grayscale: boolean;
  clahe_contrast: boolean;
  denoise: boolean;
  upscale_factor: number;
  adaptive_threshold: boolean;
  invert: boolean;
  border_padding?: number;
}

export interface RecognitionThresholdsSettings {
  auto_verify_min: number;
  confirm_min: number;
  stability_frames?: number;
  duplicate_diff_threshold?: number;
  min_spin_cooldown_seconds?: number;
}

export interface GameProfileRecognitionSettings {
  detection_mode?: DetectionModeType;
  table_quad?: [number, number][];
  zero_column_ratio?: number;
  preprocessing?: RecognitionPreprocessingSettings;
  thresholds?: RecognitionThresholdsSettings;
  auto_accept_threshold?: number;
  auto_threshold?: number;
  auto_verify_threshold?: number;
  confirm_threshold?: number;
  regions?: Partial<Record<RobRunRegionKey, NormalizedRegionBox>>;
  secondary_regions?: Partial<Record<Exclude<RobRunRegionKey, "winning_number">, NormalizedRegionBox>>;
  robrun_regions?: Partial<Record<RobRunRegionKey, NormalizedRegionBox>>;
  custom_numbers?: string[];
  payout_multipliers?: Partial<Record<BetCategoryType, number>>;
}

export interface GameProfileRecord {
  id: number;
  name: string;
  game_identifier: string;
  roulette_variant: RouletteVariantType;
  screen_width: number;
  screen_height: number;
  region_x: number;
  region_y: number;
  region_width: number;
  region_height: number;
  display_format: string;
  recognition_settings: GameProfileRecognitionSettings;
  calibration_status: string;
  created_at: string;
  updated_at: string;
}

export interface GameProfilePayload {
  name: string;
  game_identifier: string;
  roulette_variant: RouletteVariantType;
  screen_width: number;
  screen_height: number;
  region_x: number;
  region_y: number;
  region_width: number;
  region_height: number;
  display_format?: string;
  recognition_settings?: GameProfileRecognitionSettings;
  calibration_status?: string;
}

export interface RouletteSessionRecord {
  id: number;
  name: string;
  game_profile_id: number;
  starting_bankroll: number;
  ending_bankroll: number | null;
  currency: string;
  session_budget: number | null;
  status: SessionStatusType;
  started_at: string;
  ended_at: string | null;
  total_spins?: number;
  net_profit_loss?: number;
}

export interface RouletteSpinRecord {
  id: number;
  session_id: number;
  sequence_number: number;
  winning_number: string;
  winning_color: RouletteColorType;
  detected_at: string;
  verified_at: string | null;
  verification_status: SpinVerificationStatusType;
  recognition_log_id: number | null;
  screenshot_path?: string | null;
  confidence?: number | null;
  recognition_method?: string | null;
}

export interface RobRunTelemetrySnapshot {
  countdown_seconds?: number | null;
  countdown_raw?: string | null;
  total_bet_amount?: number | null;
  total_bet_raw?: string | null;
  detected_chips_count?: number;
  betting_phase?: string | null;
  warnings?: string[];
}

export interface RecognitionProcessFrameResponse {
  status?: string;
  detector_state: DetectorStateType | string;
  robrun_phase?: RobRunPhaseType | string;
  detected_number: string | null;
  confidence: number;
  recognition_method: string;
  detection_mode?: DetectionModeType | string;
  dolly_found?: boolean;
  dolly_bbox_normalized?: NormalizedRegionBox | null;
  processing_time_ms: number;
  validation_status: string;
  raw_text?: string | null;
  preprocessing_version?: string;
  chip_occlusion_detected?: boolean;
  warnings?: string[];
  screenshot_path?: string | null;
  recognition_log_id?: number | null;
  spin?: RouletteSpinRecord | null;
  spin_recorded?: boolean;
  requires_confirmation?: boolean;
  learning_sample_id?: number | null;
  table_metadata?: RobRunTelemetrySnapshot | null;
  stability_progress?: number;
  stability_required?: number;
  frame_diff_score?: number;
  message?: string;
}

export interface RecognitionEventLogEntry {
  id: string;
  timestamp: string;
  level: "info" | "success" | "warning" | "error";
  eventType: string;
  message: string;
  detectedNumber?: string | null;
  confidence?: number | null;
}

export interface LearningProgressSummary {
  verified_count: number;
  target_count: number;
  progress_percent: number;
  total_samples: number;
  unverified_count: number;
  milestones?: Array<{
    target: number;
    reached: boolean;
  }>;
  reached_target?: boolean;
  split_counts?: Record<string, number>;
}

export interface LearningSampleRecord {
  id: number;
  game_profile_id: number | null;
  recognition_log_id: number | null;
  detected_number: string | null;
  confirmed_number: string | null;
  screenshot_path: string;
  confidence: number;
  recognition_method: string;
  preprocessing_version: string;
  is_verified: boolean;
  is_correct: boolean | null;
  dataset_split: string | null;
  created_at: string;
  verified_at?: string | null;
}

export interface LearningAccuracyMetrics {
  total_samples: number;
  verified_samples: number;
  evaluated_samples?: number;
  correct_samples: number;
  incorrect_samples: number;
  accuracy_percent: number;
  average_processing_time_ms: number;
  per_number_errors: Array<{
    number: string;
    total: number;
    errors: number;
    error_rate_percent: number;
  }>;
  confidence_distribution: Array<{
    bucket: string;
    count: number;
    correct: number;
    accuracy_percent: number;
  }>;
  split_accuracy?: Record<
    string,
    {
      total: number;
      correct: number;
      accuracy_percent: number;
    }
  >;
}

export interface LearningEvaluationReport {
  verified_count: number;
  target_count: number;
  ready_for_evaluation: boolean;
  accuracy_percent: number;
  unseen_test_accuracy_percent?: number | null;
  status_summary: string;
  recommendations: Array<{
    category: string;
    priority: "high" | "medium" | "low" | "info";
    title: string;
    detail: string;
  }>;
  model_training_claimed?: boolean;
}

export interface BetRecord {
  id: number;
  session_id: number;
  spin_id: number | null;
  bet_category: BetCategoryType;
  bet_selection: string;
  stake_amount: number;
  payout_multiplier: number;
  status: "pending" | "won" | "lost" | "refunded";
  payout_amount: number;
  net_profit_loss: number;
  notes?: string | null;
  placed_at: string;
  settled_at: string | null;
  record_source?: string;
}

export interface BankrollTransactionRecord {
  id: number;
  session_id: number | null;
  bet_id: number | null;
  transaction_type: string;
  amount: number;
  balance_after: number;
  notes: string | null;
  created_at: string;
}

export interface BankrollOverviewResponse {
  current_bankroll: number;
  starting_bankroll: number;
  currency: string;
  session_budget: number | null;
  session_bankroll_change: number;
  total_wagered: number;
  total_returns: number;
  net_profit_loss: number;
  total_bets: number;
  settled_bets: number;
  won_bets: number;
  lost_bets: number;
  refunded_bets?: number;
  win_rate: number;
  loss_rate: number;
  roi_percent: number;
  largest_win: number;
  largest_loss: number;
  bankroll_progression: Array<{
    timestamp: string;
    label: string;
    balance: number;
    delta: number;
    transaction_type: string;
  }>;
  session_pnl: Array<{
    session_id: number;
    session_name: string;
    net_profit_loss: number;
    total_wagered: number;
    total_bets: number;
  }>;
  category_performance: Array<{
    category: string;
    bets: number;
    wins: number;
    losses: number;
    total_wagered: number;
    net_profit_loss: number;
    roi_percent: number;
  }>;
  win_loss_distribution: Array<{
    name: string;
    value: number;
  }>;
  transactions: BankrollTransactionRecord[];
}

export interface AnalyticsOverviewResponse {
  total_spins: number;
  variant: RouletteVariantType;
  latest_spin: RouletteSpinRecord | null;
  red_count: number;
  black_count: number;
  green_count: number;
  red_percent: number;
  black_percent: number;
  green_percent: number;
  odd_count: number;
  even_count: number;
  odd_percent: number;
  even_percent: number;
  low_count: number;
  high_count: number;
  low_percent: number;
  high_percent: number;
  current_color_streak: {
    value: string | null;
    length: number;
  };
  longest_color_streak: {
    value: string | null;
    length: number;
  };
  recent_spins: RouletteSpinRecord[];
}

export interface NumberFrequencyItem {
  number: string;
  color: RouletteColorType;
  count: number;
  observed_percent: number;
  theoretical_percent: number;
  deviation_percent: number;
  spins_since_last_seen: number | null;
  never_seen: boolean;
}

export interface AnalyticsFrequencyResponse {
  total_spins: number;
  variant: RouletteVariantType;
  theoretical_percent: number;
  frequencies: NumberFrequencyItem[];
  hot_numbers: NumberFrequencyItem[];
  cold_numbers: NumberFrequencyItem[];
  most_overdue_numbers: NumberFrequencyItem[];
}

export interface DistributionBucketItem {
  label: string;
  count: number;
  observed_percent: number;
  theoretical_percent: number;
}

export interface AnalyticsDistributionResponse {
  total_spins: number;
  variant: RouletteVariantType;
  colors: DistributionBucketItem[];
  parity: DistributionBucketItem[];
  ranges: DistributionBucketItem[];
  dozens: DistributionBucketItem[];
  columns: DistributionBucketItem[];
}

export interface StreakMetricItem {
  label: string;
  current_streak: number;
  longest_streak: number;
}

export interface AnalyticsStreaksResponse {
  total_spins: number;
  color_streaks: StreakMetricItem[];
  parity_streaks: StreakMetricItem[];
  range_streaks: StreakMetricItem[];
  repeated_numbers: Array<{
    number: string;
    longest_consecutive_repeat: number;
    current_consecutive_repeat: number;
    repeat_occurrences: number;
  }>;
}

export interface SessionAnalyticsSummaryItem {
  session_id: number;
  session_name: string;
  status: SessionStatusType;
  started_at: string;
  ended_at: string | null;
  total_spins: number;
  bet_count: number;
  win_rate: number;
  total_wagered: number;
  starting_bankroll: number;
  ending_bankroll: number | null;
  net_profit_loss: number;
}

export interface BackupFileRecord {
  filename: string;
  backup_type: string;
  size_bytes: number;
  created_at: string;
}

export interface LiveCaptureConfiguration {
  fps: number;
  frameDiffThreshold: number;
  stabilityFrames: number;
  autoSendFullFrameForRobRun: boolean;
}

export interface AuthStatusResponse {
  auth_enabled: boolean;
  authenticated: boolean;
  username: string | null;
}

export interface AuthLoginResponse {
  token: string;
  username: string;
  auth_enabled: boolean;
  expires_at?: number | string | null;
}

export interface BackendHealthStatusResponse {
  status: string;
  database?: string;
  auth_enabled?: boolean;
  storage_used_mb?: number;
  storage_cap_mb?: number;
  storage_persistent?: boolean;
  storage_mode?: string;
  storage_warning?: string | null;
}

export interface TemplateBankSummary {
  profile_id: number | null;
  total_templates: number;
  covered_numbers: string[];
  covered_count: number;
  template_counts_by_number: Record<string, number>;
  last_refreshed_at: string | null;
  auto_learn_active: boolean;
}

export interface RememberedScreenLayoutRecord {
  screen_width: number;
  screen_height: number;
  aspect_ratio?: number;
  region_x: number;
  region_y: number;
  region_width: number;
  region_height: number;
  secondary_regions?: Partial<
    Record<Exclude<RobRunRegionKey, "winning_number">, NormalizedRegionBox>
  >;
  detection_mode?: DetectionModeType | string | null;
  table_quad?: [number, number][] | null;
  zero_column_ratio?: number | null;
  source_label?: string | null;
  updated_at?: string | null;
}

export interface MatchScreenLayoutResponse {
  matched: boolean;
  match_type: "exact" | "aspect_ratio" | "default" | string;
  layout: RememberedScreenLayoutRecord | null;
}

export interface AutoRecalledScreenLayoutNotice {
  streamWidth: number;
  streamHeight: number;
  matchedWidth: number;
  matchedHeight: number;
  matchType: string;
  sourceLabel: string | null;
}
