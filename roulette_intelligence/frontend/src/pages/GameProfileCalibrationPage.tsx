import React, { useEffect, useState } from "react";
import { Copy, Plus, Save, Trash2 } from "lucide-react";
import {
  GameProfilePayload,
  GameProfileRecord,
  NormalizedRegionBox,
  RobRunRegionKey,
  RouletteVariantType,
} from "../types/rouletteDomainTypes";
import { rouletteApiClient } from "../services/rouletteIntelligenceApiClient";
import {
  extractProfileRegions,
  useLiveMonitoring,
} from "../context/LiveMonitoringContext";
import { ROBRUN_REGION_DEFINITIONS } from "../utils/rouletteNumberClassification";

export const GameProfileCalibrationPage: React.FC = () => {
  const {
    profiles,
    activeProfile,
    setActiveProfileId,
    triggerGlobalDataRefresh,
  } = useLiveMonitoring();

  const [selectedProfileId, setSelectedProfileId] = useState<number | null>(
    activeProfile?.id ?? null
  );
  const [name, setName] = useState<string>("");
  const [gameIdentifier, setGameIdentifier] = useState<string>("");
  const [variant, setVariant] = useState<RouletteVariantType>("european");
  const [screenWidth, setScreenWidth] = useState<number>(1280);
  const [screenHeight, setScreenHeight] = useState<number>(598);
  const [calibrationStatus, setCalibrationStatus] = useState<string>("uncalibrated");
  const [regions, setRegions] = useState<Partial<Record<RobRunRegionKey, NormalizedRegionBox>>>({});

  // Preprocessing & thresholds
  const [grayscale, setGrayscale] = useState<boolean>(true);
  const [claheContrast, setClaheContrast] = useState<boolean>(true);
  const [denoise, setDenoise] = useState<boolean>(true);
  const [adaptiveThreshold, setAdaptiveThreshold] = useState<boolean>(false);
  const [invertColors, setInvertColors] = useState<boolean>(false);
  const [upscaleFactor, setUpscaleFactor] = useState<number>(2);
  const [autoVerifyMin, setAutoVerifyMin] = useState<number>(95);
  const [confirmMin, setConfirmMin] = useState<number>(80);
  const [customNumbersText, setCustomNumbersText] = useState<string>("");

  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const loadProfileIntoEditor = (profile: GameProfileRecord) => {
    setSelectedProfileId(profile.id);
    setName(profile.name);
    setGameIdentifier(profile.game_identifier);
    setVariant(profile.roulette_variant);
    setScreenWidth(profile.screen_width);
    setScreenHeight(profile.screen_height);
    setCalibrationStatus(profile.calibration_status);
    setRegions(extractProfileRegions(profile));

    const prep = profile.recognition_settings?.preprocessing;
    setGrayscale(prep?.grayscale ?? true);
    setClaheContrast(prep?.clahe_contrast ?? true);
    setDenoise(prep?.denoise ?? true);
    setAdaptiveThreshold(prep?.adaptive_threshold ?? false);
    setInvertColors(prep?.invert ?? false);
    setUpscaleFactor(prep?.upscale_factor ?? 2);

    const thresholds = profile.recognition_settings?.thresholds;
    setAutoVerifyMin(
      profile.recognition_settings?.auto_accept_threshold ??
        profile.recognition_settings?.auto_threshold ??
        thresholds?.auto_verify_min ??
        profile.recognition_settings?.auto_verify_threshold ??
        95
    );
    setConfirmMin(
      profile.recognition_settings?.confirm_threshold ?? thresholds?.confirm_min ?? 80
    );
    setCustomNumbersText((profile.recognition_settings?.custom_numbers ?? []).join(", "));
  };

  useEffect(() => {
    if (profiles.length === 0) return;
    const match =
      profiles.find((item) => item.id === selectedProfileId) ?? activeProfile ?? profiles[0];
    if (match) {
      loadProfileIntoEditor(match);
    }
  }, [profiles, activeProfile?.id]);

  const buildPayloadFromForm = (overrideName?: string): GameProfilePayload => {
    const winning = regions.winning_number ?? { x: 0.42, y: 0.04, width: 0.16, height: 0.14 };
    const secondaryRegions: Partial<
      Record<Exclude<RobRunRegionKey, "winning_number">, NormalizedRegionBox>
    > = {};
    (Object.keys(regions) as RobRunRegionKey[]).forEach((key) => {
      if (key !== "winning_number" && regions[key]) {
        secondaryRegions[key] = regions[key];
      }
    });

    const parsedCustomNumbers = customNumbersText
      .split(",")
      .map((item) => item.trim())
      .filter(Boolean);

    return {
      name: (overrideName ?? name).trim(),
      game_identifier: gameIdentifier.trim() || "custom_roulette",
      roulette_variant: variant,
      screen_width: Number(screenWidth) || 1280,
      screen_height: Number(screenHeight) || 720,
      region_x: winning.x,
      region_y: winning.y,
      region_width: winning.width,
      region_height: winning.height,
      display_format: "banner",
      calibration_status: calibrationStatus,
      recognition_settings: {
        preprocessing: {
          grayscale,
          clahe_contrast: claheContrast,
          denoise,
          adaptive_threshold: adaptiveThreshold,
          invert: invertColors,
          upscale_factor: upscaleFactor,
        },
        thresholds: {
          auto_verify_min: autoVerifyMin,
          confirm_min: confirmMin,
        },
        auto_accept_threshold: autoVerifyMin,
        auto_threshold: autoVerifyMin,
        auto_verify_threshold: autoVerifyMin,
        confirm_threshold: confirmMin,
        regions: {
          ...regions,
          winning_number: winning,
        },
        secondary_regions: secondaryRegions,
        custom_numbers: variant === "custom" ? parsedCustomNumbers : [],
      },
    };
  };

  const handleSaveProfile = async (event: React.FormEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setErrorMessage("Profile name is required.");
      return;
    }
    setErrorMessage(null);
    setStatusMessage(null);
    try {
      const payload = buildPayloadFromForm();
      if (selectedProfileId) {
        const updated = await rouletteApiClient.updateProfile(selectedProfileId, payload);
        setStatusMessage(`Saved profile "${updated.name}".`);
      } else {
        const created = await rouletteApiClient.createProfile(payload);
        setSelectedProfileId(created.id);
        setActiveProfileId(created.id);
        setStatusMessage(`Created new profile "${created.name}".`);
      }
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to save profile.");
    }
  };

  const handleCreateBlankProfile = () => {
    setSelectedProfileId(null);
    setName("New Roulette Table Profile");
    setGameIdentifier("custom_table");
    setVariant("european");
    setScreenWidth(1920);
    setScreenHeight(1080);
    setCalibrationStatus("uncalibrated");
    setRegions({
      winning_number: { x: 0.42, y: 0.05, width: 0.16, height: 0.14 },
    });
    setStatusMessage(null);
    setErrorMessage(null);
  };

  const handleDuplicateProfile = async () => {
    if (!name.trim()) return;
    setErrorMessage(null);
    try {
      const payload = buildPayloadFromForm(`${name} (Copy ${Date.now().toString().slice(-3)})`);
      const duplicated = await rouletteApiClient.createProfile(payload);
      setSelectedProfileId(duplicated.id);
      setStatusMessage(`Duplicated profile as "${duplicated.name}".`);
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to duplicate profile.");
    }
  };

  const handleDeleteProfile = async () => {
    if (!selectedProfileId) return;
    setErrorMessage(null);
    try {
      await rouletteApiClient.deleteProfile(selectedProfileId);
      setSelectedProfileId(null);
      setStatusMessage("Profile deleted.");
      triggerGlobalDataRefresh();
    } catch (error) {
      setErrorMessage(error instanceof Error ? error.message : "Failed to delete profile.");
    }
  };

  const updateRegionCoordinate = (
    regionKey: RobRunRegionKey,
    field: keyof NormalizedRegionBox,
    numericValue: number
  ) => {
    const safeValue = Math.max(0, Math.min(1, Number.isFinite(numericValue) ? numericValue : 0));
    setRegions((previous) => {
      const current = previous[regionKey] ?? { x: 0, y: 0, width: 0.1, height: 0.1 };
      return {
        ...previous,
        [regionKey]: {
          ...current,
          [field]: safeValue,
        },
      };
    });
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-[#E6ECF5]">Game Profiles & Calibration</h2>
          <p className="text-xs text-[#8B98AB]">
            Manage roulette variants, normalized winning-number & ROB RUN HUD coordinates, OCR
            preprocessing, and confidence thresholds.
          </p>
        </div>

        <button
          type="button"
          onClick={handleCreateBlankProfile}
          className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-3.5 py-1.5 text-xs font-semibold text-white hover:brightness-110"
        >
          <Plus className="h-3.5 w-3.5" />
          New Profile
        </button>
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

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        {/* Profile Selector Sidebar */}
        <div className="lg:col-span-4 space-y-2">
          {profiles.map((profile) => {
            const isSelected = profile.id === selectedProfileId;
            return (
              <button
                key={profile.id}
                type="button"
                onClick={() => loadProfileIntoEditor(profile)}
                className={`w-full rounded-lg border p-3.5 text-left transition-colors ${
                  isSelected
                    ? "border-[#4B5563] bg-[#1A212C]"
                    : "border-[#263040] bg-[#131820] hover:bg-[#1A212C]/50"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-semibold text-[#E6ECF5]">{profile.name}</span>
                  <span
                    className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                      profile.calibration_status === "calibrated"
                        ? "border-[#16A34A]/40 bg-[#16A34A]/15 text-[#16A34A]"
                        : "border-[#D97706]/40 bg-[#D97706]/15 text-[#D97706]"
                    }`}
                  >
                    {profile.calibration_status}
                  </span>
                </div>
                <div className="mt-1 flex items-center justify-between text-[11px] text-[#8B98AB] tabular-nums-mono">
                  <span className="uppercase">{profile.roulette_variant}</span>
                  <span>
                    {profile.screen_width}×{profile.screen_height}
                  </span>
                </div>
              </button>
            );
          })}
        </div>

        {/* Profile Editor Form */}
        <form
          onSubmit={handleSaveProfile}
          className="lg:col-span-8 rounded-lg border border-[#263040] bg-[#131820] p-5 space-y-5"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#263040] pb-3">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-[#E6ECF5]">
              {selectedProfileId ? `Editing Profile #${selectedProfileId}` : "Create New Profile"}
            </h3>
            <div className="flex items-center gap-2">
              {selectedProfileId && (
                <>
                  <button
                    type="button"
                    onClick={handleDuplicateProfile}
                    className="inline-flex items-center gap-1 rounded border border-[#263040] bg-[#1A212C] px-2.5 py-1 text-xs text-[#E6ECF5] hover:bg-[#263040]"
                  >
                    <Copy className="h-3 w-3" />
                    Duplicate
                  </button>
                  <button
                    type="button"
                    onClick={handleDeleteProfile}
                    className="inline-flex items-center gap-1 rounded border border-[#EF4444]/40 bg-[#EF4444]/10 px-2.5 py-1 text-xs text-[#EF4444] hover:bg-[#EF4444]/20"
                  >
                    <Trash2 className="h-3 w-3" />
                    Delete
                  </button>
                </>
              )}
              <button
                type="submit"
                className="inline-flex items-center gap-1.5 rounded bg-[#16A34A] px-3.5 py-1 text-xs font-semibold text-white hover:brightness-110"
              >
                <Save className="h-3.5 w-3.5" />
                Save Profile
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Profile Name</span>
              <input
                type="text"
                value={name}
                onChange={(event) => setName(event.target.value)}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
              />
            </label>
            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Game Identifier</span>
              <input
                type="text"
                value={gameIdentifier}
                onChange={(event) => setGameIdentifier(event.target.value)}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
              />
            </label>
            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Roulette Variant</span>
              <select
                value={variant}
                onChange={(event) => setVariant(event.target.value as RouletteVariantType)}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
              >
                <option value="european">European (0–36)</option>
                <option value="american">American (0, 00, 1–36)</option>
                <option value="custom">Custom Number Set</option>
              </select>
            </label>
            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Calibration Status</span>
              <select
                value={calibrationStatus}
                onChange={(event) => setCalibrationStatus(event.target.value)}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs text-[#E6ECF5]"
              >
                <option value="calibrated">Calibrated</option>
                <option value="uncalibrated">Uncalibrated</option>
                <option value="needs_recalibration">Needs Recalibration</option>
              </select>
            </label>
            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Reference Screen Width (px)</span>
              <input
                type="number"
                value={screenWidth}
                onChange={(event) => setScreenWidth(Number(event.target.value))}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
              />
            </label>
            <label className="space-y-1 text-xs">
              <span className="text-[#8B98AB]">Reference Screen Height (px)</span>
              <input
                type="number"
                value={screenHeight}
                onChange={(event) => setScreenHeight(Number(event.target.value))}
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
              />
            </label>
          </div>

          {variant === "custom" && (
            <label className="block space-y-1 text-xs">
              <span className="text-[#8B98AB]">Custom Allowed Numbers (comma-separated)</span>
              <input
                type="text"
                value={customNumbersText}
                onChange={(event) => setCustomNumbersText(event.target.value)}
                placeholder="0, 00, 1, 2, 3..."
                className="w-full rounded border border-[#263040] bg-[#0A0D12] px-2.5 py-1.5 text-xs tabular-nums-mono text-[#E6ECF5]"
              />
            </label>
          )}

          {/* OCR Preprocessing & Confidence Thresholds */}
          <div className="rounded border border-[#263040] bg-[#0A0D12] p-4 space-y-3">
            <h4 className="text-[11px] font-semibold uppercase tracking-wider text-[#E6ECF5]">
              OCR Preprocessing & Confidence Thresholds
            </h4>
            <div className="grid grid-cols-2 gap-2.5 sm:grid-cols-3 text-xs">
              {[
                { label: "Grayscale", checked: grayscale, onChange: setGrayscale },
                { label: "CLAHE Contrast", checked: claheContrast, onChange: setClaheContrast },
                { label: "Denoise Filter", checked: denoise, onChange: setDenoise },
                {
                  label: "Adaptive Threshold",
                  checked: adaptiveThreshold,
                  onChange: setAdaptiveThreshold,
                },
                { label: "Invert Colors", checked: invertColors, onChange: setInvertColors },
              ].map((toggle) => (
                <label
                  key={toggle.label}
                  className="flex items-center gap-2 rounded border border-[#263040] bg-[#131820] px-2.5 py-1.5 text-[#E6ECF5]"
                >
                  <input
                    type="checkbox"
                    checked={toggle.checked}
                    onChange={(event) => toggle.onChange(event.target.checked)}
                    className="accent-[#16A34A]"
                  />
                  <span>{toggle.label}</span>
                </label>
              ))}
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3 text-xs pt-1">
              <label className="space-y-1">
                <span className="text-[#8B98AB]">Upscale Factor (1–4×)</span>
                <input
                  type="number"
                  min={1}
                  max={4}
                  step={0.5}
                  value={upscaleFactor}
                  onChange={(event) => setUpscaleFactor(Number(event.target.value))}
                  className="w-full rounded border border-[#263040] bg-[#131820] px-2.5 py-1 text-xs tabular-nums-mono text-[#E6ECF5]"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[#8B98AB]">Auto-Verify Threshold (%)</span>
                <input
                  type="number"
                  min={50}
                  max={100}
                  value={autoVerifyMin}
                  onChange={(event) => setAutoVerifyMin(Number(event.target.value))}
                  className="w-full rounded border border-[#263040] bg-[#131820] px-2.5 py-1 text-xs tabular-nums-mono text-[#16A34A]"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[#8B98AB]">Confirmation Threshold (%)</span>
                <input
                  type="number"
                  min={30}
                  max={99}
                  value={confirmMin}
                  onChange={(event) => setConfirmMin(Number(event.target.value))}
                  className="w-full rounded border border-[#263040] bg-[#131820] px-2.5 py-1 text-xs tabular-nums-mono text-[#D97706]"
                />
              </label>
            </div>
          </div>

          {/* Normalized Region Coordinates Table */}
          <div className="space-y-2">
            <h4 className="text-[11px] font-semibold uppercase tracking-wider text-[#E6ECF5]">
              Normalized Coordinates (0.000 – 1.000) · Winning Number & ROB RUN Regions
            </h4>
            <div className="overflow-x-auto rounded border border-[#263040]">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-[#263040] bg-[#1A212C] text-[10px] uppercase tracking-wider text-[#8B98AB]">
                    <th className="px-3 py-2">Region</th>
                    <th className="px-2 py-2">X</th>
                    <th className="px-2 py-2">Y</th>
                    <th className="px-2 py-2">Width</th>
                    <th className="px-2 py-2">Height</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#263040]">
                  {ROBRUN_REGION_DEFINITIONS.map((def) => {
                    const box = regions[def.key] ?? { x: 0, y: 0, width: 0, height: 0 };
                    return (
                      <tr key={def.key} className="bg-[#0A0D12]">
                        <td className="px-3 py-1.5">
                          <div className="font-medium text-[#E6ECF5]">{def.label}</div>
                          <div className="text-[10px] text-[#8B98AB]">{def.description}</div>
                        </td>
                        {(["x", "y", "width", "height"] as const).map((field) => (
                          <td key={field} className="px-2 py-1.5">
                            <input
                              type="number"
                              step="0.005"
                              min="0"
                              max="1"
                              value={Number(box[field].toFixed(4))}
                              onChange={(event) =>
                                updateRegionCoordinate(def.key, field, Number(event.target.value))
                              }
                              className="w-20 rounded border border-[#263040] bg-[#131820] px-2 py-1 text-xs tabular-nums-mono text-[#E6ECF5]"
                            />
                          </td>
                        ))}
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        </form>
      </div>
    </div>
  );
};
