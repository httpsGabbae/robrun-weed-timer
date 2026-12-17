import {
  BetCategoryType,
  RouletteColorType,
  RouletteVariantType,
  RobRunRegionKey,
} from "../types/rouletteDomainTypes";

export const EUROPEAN_RED_NUMBERS = new Set<string>([
  "1", "3", "5", "7", "9", "12", "14", "16", "18",
  "19", "21", "23", "25", "27", "30", "32", "34", "36",
]);

export interface RouletteNumberProperties {
  number: string;
  color: RouletteColorType;
  parity: "Odd" | "Even" | "None";
  range: "Low (1-18)" | "High (19-36)" | "None";
  dozen: "1st Dozen (1-12)" | "2nd Dozen (13-24)" | "3rd Dozen (25-36)" | "None";
  column: "1st Column" | "2nd Column" | "3rd Column" | "None";
}

export function classifyRouletteNumber(rawNumber: string | null | undefined): RouletteNumberProperties {
  const normalizedNumber = (rawNumber ?? "").trim();
  if (normalizedNumber === "0" || normalizedNumber === "00" || normalizedNumber === "") {
    return {
      number: normalizedNumber || "?",
      color: "green",
      parity: "None",
      range: "None",
      dozen: "None",
      column: "None",
    };
  }

  const numericValue = Number.parseInt(normalizedNumber, 10);
  if (Number.isNaN(numericValue) || numericValue < 1 || numericValue > 36) {
    return {
      number: normalizedNumber,
      color: "green",
      parity: "None",
      range: "None",
      dozen: "None",
      column: "None",
    };
  }

  const color: RouletteColorType = EUROPEAN_RED_NUMBERS.has(String(numericValue)) ? "red" : "black";
  const parity = numericValue % 2 === 0 ? "Even" : "Odd";
  const range = numericValue <= 18 ? "Low (1-18)" : "High (19-36)";

  let dozen: RouletteNumberProperties["dozen"] = "3rd Dozen (25-36)";
  if (numericValue <= 12) {
    dozen = "1st Dozen (1-12)";
  } else if (numericValue <= 24) {
    dozen = "2nd Dozen (13-24)";
  }

  let column: RouletteNumberProperties["column"] = "3rd Column";
  if (numericValue % 3 === 1) {
    column = "1st Column";
  } else if (numericValue % 3 === 2) {
    column = "2nd Column";
  }

  return {
    number: String(numericValue),
    color,
    parity,
    range,
    dozen,
    column,
  };
}

export function listNumbersForVariant(
  variant: RouletteVariantType,
  customNumbers?: string[]
): string[] {
  if (variant === "custom" && customNumbers && customNumbers.length > 0) {
    return customNumbers;
  }
  const baseNumbers: string[] = variant === "american" ? ["0", "00"] : ["0"];
  for (let numberValue = 1; numberValue <= 36; numberValue += 1) {
    baseNumbers.push(String(numberValue));
  }
  return baseNumbers;
}

export interface BetCategoryDefinition {
  category: BetCategoryType;
  label: string;
  defaultMultiplier: number;
  selectionPlaceholder: string;
  presetSelections?: string[];
}

export const ROULETTE_BET_CATEGORIES: BetCategoryDefinition[] = [
  { category: "straight_up", label: "Straight Up (35:1)", defaultMultiplier: 35, selectionPlaceholder: "e.g. 17 or 00" },
  { category: "split", label: "Split (17:1)", defaultMultiplier: 17, selectionPlaceholder: "e.g. 17,20" },
  { category: "street", label: "Street (11:1)", defaultMultiplier: 11, selectionPlaceholder: "e.g. 1,2,3" },
  { category: "corner", label: "Corner (8:1)", defaultMultiplier: 8, selectionPlaceholder: "e.g. 1,2,4,5" },
  { category: "six_line", label: "Six Line (5:1)", defaultMultiplier: 5, selectionPlaceholder: "e.g. 1,2,3,4,5,6" },
  { category: "red", label: "Red (1:1)", defaultMultiplier: 1, selectionPlaceholder: "red", presetSelections: ["red"] },
  { category: "black", label: "Black (1:1)", defaultMultiplier: 1, selectionPlaceholder: "black", presetSelections: ["black"] },
  { category: "odd", label: "Odd (1:1)", defaultMultiplier: 1, selectionPlaceholder: "odd", presetSelections: ["odd"] },
  { category: "even", label: "Even (1:1)", defaultMultiplier: 1, selectionPlaceholder: "even", presetSelections: ["even"] },
  { category: "low", label: "Low 1-18 (1:1)", defaultMultiplier: 1, selectionPlaceholder: "low", presetSelections: ["low"] },
  { category: "high", label: "High 19-36 (1:1)", defaultMultiplier: 1, selectionPlaceholder: "high", presetSelections: ["high"] },
  { category: "dozen", label: "Dozen (2:1)", defaultMultiplier: 2, selectionPlaceholder: "1st, 2nd, or 3rd", presetSelections: ["1st", "2nd", "3rd"] },
  { category: "column", label: "Column (2:1)", defaultMultiplier: 2, selectionPlaceholder: "1st, 2nd, or 3rd", presetSelections: ["1st", "2nd", "3rd"] },
];

export const ROBRUN_REGION_DEFINITIONS: Array<{
  key: RobRunRegionKey;
  label: string;
  strokeColor: string;
  description: string;
}> = [
  {
    key: "winning_number",
    label: "Winning Number (Primary)",
    strokeColor: "#16A34A",
    description: "Primary winning number banner / result display cropped for OCR",
  },
  {
    key: "countdown_timer",
    label: "Countdown Timer",
    strokeColor: "#38BDF8",
    description: "ROB RUN top-center round countdown timer",
  },
  {
    key: "total_bet",
    label: "Total Bet HUD",
    strokeColor: "#A78BFA",
    description: "ROB RUN top-right total wager readout",
  },
  {
    key: "betting_grid",
    label: "1-36 Betting Grid",
    strokeColor: "#F59E0B",
    description: "3x12 ROB RUN number table grid (excluded from winning-number OCR)",
  },
  {
    key: "outside_bets",
    label: "Outside Bets",
    strokeColor: "#EC4899",
    description: "Red/Black, Even/Odd, 1-18/19-36 area",
  },
  {
    key: "dozens",
    label: "Dozens Area",
    strokeColor: "#14B8A6",
    description: "1st 12 / 2nd 12 / 3rd 12 zone",
  },
  {
    key: "payout_columns",
    label: "Payout Columns (2:1)",
    strokeColor: "#FB7185",
    description: "Right-side 2:1 column payout boxes",
  },
  {
    key: "chips",
    label: "Chip Selector Tray",
    strokeColor: "#94A3B8",
    description: "Bottom chip tray / placed chips area",
  },
];

export function formatCurrencyAmount(amount: number | null | undefined, currency = "USD"): string {
  const safeAmount = typeof amount === "number" && Number.isFinite(amount) ? amount : 0;
  const formattedNumber = safeAmount.toLocaleString(undefined, {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  if (currency === "PHP") return `₱${formattedNumber}`;
  if (currency === "EUR") return `€${formattedNumber}`;
  if (currency === "GBP") return `£${formattedNumber}`;
  if (currency === "CHIPS") return `${formattedNumber} CHIPS`;
  return `$${formattedNumber}`;
}

export function formatSignedCurrencyAmount(amount: number | null | undefined, currency = "USD"): string {
  const safeAmount = typeof amount === "number" && Number.isFinite(amount) ? amount : 0;
  const prefix = safeAmount > 0 ? "+" : safeAmount < 0 ? "-" : "";
  return `${prefix}${formatCurrencyAmount(Math.abs(safeAmount), currency)}`;
}

export function formatTimestampCompact(isoTimestamp: string | null | undefined): string {
  if (!isoTimestamp) return "—";
  const parsedDate = new Date(isoTimestamp);
  if (Number.isNaN(parsedDate.getTime())) return isoTimestamp;
  return parsedDate.toLocaleString(undefined, {
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}

export function getConfidenceToneClasses(confidence: number): {
  textClass: string;
  barClass: string;
  badgeClass: string;
  label: string;
} {
  if (confidence >= 95) {
    return {
      textClass: "text-[#16A34A]",
      barClass: "bg-[#16A34A]",
      badgeClass: "bg-[#16A34A]/15 text-[#16A34A] border-[#16A34A]/40",
      label: "HIGH",
    };
  }
  if (confidence >= 80) {
    return {
      textClass: "text-[#D97706]",
      barClass: "bg-[#D97706]",
      badgeClass: "bg-[#D97706]/15 text-[#D97706] border-[#D97706]/40",
      label: "VERIFY",
    };
  }
  return {
    textClass: "text-[#EF4444]",
    barClass: "bg-[#EF4444]",
    badgeClass: "bg-[#EF4444]/15 text-[#EF4444] border-[#EF4444]/40",
    label: "LOW",
  };
}
