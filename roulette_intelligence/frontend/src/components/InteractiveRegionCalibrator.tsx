import React, { useEffect, useRef, useState } from "react";
import { Crosshair, MonitorOff } from "lucide-react";
import { NormalizedRegionBox, RobRunRegionKey } from "../types/rouletteDomainTypes";
import { ROBRUN_REGION_DEFINITIONS } from "../utils/rouletteNumberClassification";

interface InteractiveRegionCalibratorProps {
  mediaStream: MediaStream | null;
  regions: Partial<Record<RobRunRegionKey, NormalizedRegionBox>>;
  activeRegionKey: RobRunRegionKey;
  onChangeRegion: (regionKey: RobRunRegionKey, updatedBox: NormalizedRegionBox) => void;
  onVideoDimensionsChange?: (width: number, height: number) => void;
  calibratedWidth?: number;
  calibratedHeight?: number;
}

type DragInteractionMode = "draw" | "move" | "resize-se";

interface ActiveDragState {
  mode: DragInteractionMode;
  startNormX: number;
  startNormY: number;
  initialBox: NormalizedRegionBox;
}

function clampNormalized(value: number, minimum = 0, maximum = 1): number {
  return Math.max(minimum, Math.min(maximum, value));
}

export const InteractiveRegionCalibrator: React.FC<InteractiveRegionCalibratorProps> = ({
  mediaStream,
  regions,
  activeRegionKey,
  onChangeRegion,
  onVideoDimensionsChange,
  calibratedWidth,
  calibratedHeight,
}) => {
  const videoElementRef = useRef<HTMLVideoElement | null>(null);
  const overlayContainerRef = useRef<HTMLDivElement | null>(null);
  const [videoSize, setVideoSize] = useState<{ width: number; height: number }>({ width: 0, height: 0 });
  const [dragState, setDragState] = useState<ActiveDragState | null>(null);

  useEffect(() => {
    const videoNode = videoElementRef.current;
    if (!videoNode) return;
    videoNode.srcObject = mediaStream;
    if (mediaStream) {
      videoNode.play().catch(() => {});
    }
  }, [mediaStream]);

  const handleVideoMetadataLoaded = () => {
    const videoNode = videoElementRef.current;
    if (!videoNode) return;
    const width = videoNode.videoWidth;
    const height = videoNode.videoHeight;
    if (width > 0 && height > 0) {
      setVideoSize({ width, height });
      onVideoDimensionsChange?.(width, height);
    }
  };

  const getPointerNormalizedPoint = (clientX: number, clientY: number): { x: number; y: number } | null => {
    const container = overlayContainerRef.current;
    if (!container) return null;
    const rect = container.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    return {
      x: clampNormalized((clientX - rect.left) / rect.width),
      y: clampNormalized((clientY - rect.top) / rect.height),
    };
  };

  const handlePointerDownOverlay = (event: React.PointerEvent<HTMLDivElement>) => {
    if (!mediaStream) return;
    const point = getPointerNormalizedPoint(event.clientX, event.clientY);
    if (!point) return;

    event.currentTarget.setPointerCapture(event.pointerId);
    setDragState({
      mode: "draw",
      startNormX: point.x,
      startNormY: point.y,
      initialBox: { x: point.x, y: point.y, width: 0.02, height: 0.02 },
    });
  };

  const handlePointerDownBox = (
    event: React.PointerEvent<HTMLDivElement>,
    mode: "move" | "resize-se"
  ) => {
    event.stopPropagation();
    const point = getPointerNormalizedPoint(event.clientX, event.clientY);
    const currentBox = regions[activeRegionKey];
    if (!point || !currentBox) return;

    overlayContainerRef.current?.setPointerCapture(event.pointerId);
    setDragState({
      mode,
      startNormX: point.x,
      startNormY: point.y,
      initialBox: { ...currentBox },
    });
  };

  const handlePointerMoveOverlay = (event: React.PointerEvent<HTMLDivElement>) => {
    if (!dragState) return;
    const point = getPointerNormalizedPoint(event.clientX, event.clientY);
    if (!point) return;

    if (dragState.mode === "draw") {
      const left = Math.min(dragState.startNormX, point.x);
      const top = Math.min(dragState.startNormY, point.y);
      const width = Math.max(0.015, Math.abs(point.x - dragState.startNormX));
      const height = Math.max(0.015, Math.abs(point.y - dragState.startNormY));
      onChangeRegion(activeRegionKey, {
        x: clampNormalized(left, 0, 1 - width),
        y: clampNormalized(top, 0, 1 - height),
        width: clampNormalized(width, 0.015, 1),
        height: clampNormalized(height, 0.015, 1),
      });
      return;
    }

    if (dragState.mode === "move") {
      const deltaX = point.x - dragState.startNormX;
      const deltaY = point.y - dragState.startNormY;
      onChangeRegion(activeRegionKey, {
        x: clampNormalized(dragState.initialBox.x + deltaX, 0, 1 - dragState.initialBox.width),
        y: clampNormalized(dragState.initialBox.y + deltaY, 0, 1 - dragState.initialBox.height),
        width: dragState.initialBox.width,
        height: dragState.initialBox.height,
      });
      return;
    }

    if (dragState.mode === "resize-se") {
      const newWidth = clampNormalized(
        dragState.initialBox.width + (point.x - dragState.startNormX),
        0.015,
        1 - dragState.initialBox.x
      );
      const newHeight = clampNormalized(
        dragState.initialBox.height + (point.y - dragState.startNormY),
        0.015,
        1 - dragState.initialBox.y
      );
      onChangeRegion(activeRegionKey, {
        x: dragState.initialBox.x,
        y: dragState.initialBox.y,
        width: newWidth,
        height: newHeight,
      });
    }
  };

  const handlePointerUpOverlay = (event: React.PointerEvent<HTMLDivElement>) => {
    if (!dragState) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    setDragState(null);
  };

  const hasResolutionDrift =
    videoSize.width > 0 &&
    calibratedWidth &&
    calibratedHeight &&
    (Math.abs(videoSize.width - calibratedWidth) / calibratedWidth > 0.15 ||
      Math.abs(videoSize.height - calibratedHeight) / calibratedHeight > 0.15);

  const activeBox = regions[activeRegionKey];

  return (
    <div className="space-y-2">
      <div className="relative overflow-hidden rounded border border-[#263040] bg-[#0A0D12] aspect-video">
        {mediaStream ? (
          <video
            ref={videoElementRef}
            autoPlay
            playsInline
            muted
            onLoadedMetadata={handleVideoMetadataLoaded}
            onResize={handleVideoMetadataLoaded}
            className="h-full w-full object-fill select-none"
          />
        ) : (
          <div className="flex h-full w-full flex-col items-center justify-center gap-2 p-6 text-center">
            <MonitorOff className="h-8 w-8 text-[#8B98AB]" />
            <p className="text-sm font-medium text-[#E6ECF5]">No Live Screen Stream Active</p>
            <p className="max-w-sm text-xs text-[#8B98AB]">
              Click <span className="font-semibold text-[#E6ECF5]">Start Monitoring</span> to select your
              roulette window or browser tab, then drag on the preview to calibrate the winning number region.
            </p>
          </div>
        )}

        {mediaStream && (
          <div
            ref={overlayContainerRef}
            onPointerDown={handlePointerDownOverlay}
            onPointerMove={handlePointerMoveOverlay}
            onPointerUp={handlePointerUpOverlay}
            className="absolute inset-0 cursor-crosshair touch-none select-none"
          >
            {ROBRUN_REGION_DEFINITIONS.map((definition) => {
              const box = regions[definition.key];
              if (!box || box.width <= 0 || box.height <= 0) return null;
              const isSelected = definition.key === activeRegionKey;

              return (
                <div
                  key={definition.key}
                  onPointerDown={
                    isSelected ? (event) => handlePointerDownBox(event, "move") : undefined
                  }
                  style={{
                    left: `${box.x * 100}%`,
                    top: `${box.y * 100}%`,
                    width: `${box.width * 100}%`,
                    height: `${box.height * 100}%`,
                    borderColor: definition.strokeColor,
                    backgroundColor: isSelected
                      ? `${definition.strokeColor}26`
                      : `${definition.strokeColor}10`,
                  }}
                  className={`absolute border-2 transition-opacity ${
                    isSelected ? "z-20 cursor-move opacity-100" : "z-10 pointer-events-none opacity-65 border-dashed"
                  }`}
                >
                  <span
                    style={{ backgroundColor: definition.strokeColor }}
                    className="absolute -top-5 left-0 whitespace-nowrap rounded-sm px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wide text-black"
                  >
                    {definition.label}
                  </span>

                  {isSelected && (
                    <div
                      onPointerDown={(event) => handlePointerDownBox(event, "resize-se")}
                      style={{ backgroundColor: definition.strokeColor }}
                      className="absolute -bottom-1.5 -right-1.5 h-3.5 w-3.5 cursor-nwse-resize rounded-sm border border-black"
                      title="Drag corner to resize calibrated region"
                    />
                  )}
                </div>
              );
            })}
          </div>
        )}
      </div>

      <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#263040] bg-[#0A0D12] px-3 py-2 text-[11px] text-[#8B98AB]">
        <div className="flex items-center gap-2">
          <Crosshair className="h-3.5 w-3.5 text-[#16A34A]" />
          <span>
            Drag anywhere on preview to redraw{" "}
            <strong className="text-[#E6ECF5]">
              {ROBRUN_REGION_DEFINITIONS.find((item) => item.key === activeRegionKey)?.label}
            </strong>
            , or drag box/corner to adjust.
          </span>
        </div>
        <div className="tabular-nums-mono text-[#E6ECF5]">
          {videoSize.width > 0 ? `${videoSize.width}×${videoSize.height}px` : "No stream"}
          {activeBox
            ? ` · x:${activeBox.x.toFixed(3)} y:${activeBox.y.toFixed(3)} w:${activeBox.width.toFixed(
                3
              )} h:${activeBox.height.toFixed(3)}`
            : ""}
        </div>
      </div>

      {hasResolutionDrift && (
        <div className="rounded border border-[#D97706]/50 bg-[#D97706]/10 px-3 py-2 text-xs text-[#D97706]">
          Resolution drift detected: live capture is {videoSize.width}×{videoSize.height}px vs profile
          baseline {calibratedWidth}×{calibratedHeight}px. Normalized coordinates remain proportional, but
          re-checking calibration is recommended.
        </div>
      )}
    </div>
  );
};
