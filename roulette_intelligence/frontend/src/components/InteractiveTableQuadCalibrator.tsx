import React, { useEffect, useMemo, useRef, useState } from "react";
import { Crosshair, MonitorOff, RotateCcw } from "lucide-react";
import { NormalizedRegionBox } from "../types/rouletteDomainTypes";
import { EUROPEAN_RED_NUMBERS } from "../utils/rouletteNumberClassification";

export const DEFAULT_ROBRUN_TABLE_QUAD: [number, number][] = [
  [0.18, 0.155],
  [0.818, 0.155],
  [0.87, 0.568],
  [0.105, 0.568],
];

const CORNER_HANDLE_METADATA: Array<{
  index: number;
  code: string;
  label: string;
  tooltip: string;
}> = [
  { index: 0, code: "TL", label: "TL: 3", tooltip: "Top-Left corner of square 3" },
  { index: 1, code: "TR", label: "TR: 36", tooltip: "Top-Right corner of square 36" },
  { index: 2, code: "BR", label: "BR: 34", tooltip: "Bottom-Right corner of square 34" },
  { index: 3, code: "BL", label: "BL: 1", tooltip: "Bottom-Left corner of square 1" },
];

export interface InteractiveTableQuadCalibratorProps {
  videoElement?: HTMLVideoElement | null;
  mediaStream?: MediaStream | null;
  tableQuad: [number, number][];
  onChangeQuad: (updatedQuad: [number, number][]) => void;
  detectedDollyBox?: NormalizedRegionBox | null;
  detectedNumber?: string | null;
  zeroColumnRatio?: number;
  onVideoDimensionsChange?: (width: number, height: number) => void;
  calibratedWidth?: number;
  calibratedHeight?: number;
}

function clampNormalizedCoordinate(value: number, minimum = 0, maximum = 1): number {
  if (!Number.isFinite(value)) return minimum;
  return Math.max(minimum, Math.min(maximum, value));
}

export function normalizeTableQuad(
  rawQuad: [number, number][] | null | undefined
): [number, number][] {
  if (!Array.isArray(rawQuad) || rawQuad.length !== 4) {
    return DEFAULT_ROBRUN_TABLE_QUAD.map(([x, y]) => [x, y]);
  }
  const normalizedPoints: [number, number][] = [];
  for (let cornerIndex = 0; cornerIndex < 4; cornerIndex += 1) {
    const point = rawQuad[cornerIndex];
    if (
      !Array.isArray(point) ||
      point.length < 2 ||
      typeof point[0] !== "number" ||
      typeof point[1] !== "number"
    ) {
      return DEFAULT_ROBRUN_TABLE_QUAD.map(([x, y]) => [x, y]);
    }
    normalizedPoints.push([
      clampNormalizedCoordinate(point[0]),
      clampNormalizedCoordinate(point[1]),
    ]);
  }
  return normalizedPoints;
}

export function solveTableGridHomography(
  tableQuad: [number, number][]
): (gridColumn: number, gridRow: number) => { x: number; y: number } {
  const safeQuad = normalizeTableQuad(tableQuad);
  const [x0, y0] = safeQuad[0];
  const [x1, y1] = safeQuad[1];
  const [x2, y2] = safeQuad[2];
  const [x3, y3] = safeQuad[3];

  const deltaX1 = x1 - x2;
  const deltaX2 = x3 - x2;
  const deltaX3 = x0 - x1 + x2 - x3;
  const deltaY1 = y1 - y2;
  const deltaY2 = y3 - y2;
  const deltaY3 = y0 - y1 + y2 - y3;

  const determinant = deltaX1 * deltaY2 - deltaX2 * deltaY1;

  if (Math.abs(determinant) < 1e-12) {
    return (gridColumn: number, gridRow: number) => {
      const unitU = gridColumn / 12;
      const unitV = gridRow / 3;
      const topX = x0 + (x1 - x0) * unitU;
      const topY = y0 + (y1 - y0) * unitU;
      const bottomX = x3 + (x2 - x3) * unitU;
      const bottomY = y3 + (y2 - y3) * unitU;
      return {
        x: topX + (bottomX - topX) * unitV,
        y: topY + (bottomY - topY) * unitV,
      };
    };
  }

  const coeffG = (deltaX3 * deltaY2 - deltaX2 * deltaY3) / determinant;
  const coeffH = (deltaX1 * deltaY3 - deltaX3 * deltaY1) / determinant;
  const coeffA = x1 - x0 + coeffG * x1;
  const coeffB = x3 - x0 + coeffH * x3;
  const coeffC = x0;
  const coeffD = y1 - y0 + coeffG * y1;
  const coeffE = y3 - y0 + coeffH * y3;
  const coeffF = y0;

  return (gridColumn: number, gridRow: number) => {
    const unitU = gridColumn / 12;
    const unitV = gridRow / 3;
    const denominator = coeffG * unitU + coeffH * unitV + 1;
    if (Math.abs(denominator) < 1e-9) {
      return { x: coeffC, y: coeffF };
    }
    return {
      x: (coeffA * unitU + coeffB * unitV + coeffC) / denominator,
      y: (coeffD * unitU + coeffE * unitV + coeffF) / denominator,
    };
  };
}

export function computeDollyTableCropBounds(
  tableQuad: [number, number][],
  zeroColumnRatio = 1.0
): NormalizedRegionBox {
  const safeZeroRatio =
    typeof zeroColumnRatio === "number" && Number.isFinite(zeroColumnRatio)
      ? Math.max(0.2, Math.min(2.0, zeroColumnRatio))
      : 1.0;
  const projectPoint = solveTableGridHomography(tableQuad);
  const boundaryPoints = [
    projectPoint(-safeZeroRatio, 0),
    projectPoint(0, 0),
    projectPoint(12, 0),
    projectPoint(12, 3),
    projectPoint(0, 3),
    projectPoint(-safeZeroRatio, 3),
  ];

  let minX = 1;
  let maxX = 0;
  let minY = 1;
  let maxY = 0;
  for (const point of boundaryPoints) {
    if (point.x < minX) minX = point.x;
    if (point.x > maxX) maxX = point.x;
    if (point.y < minY) minY = point.y;
    if (point.y > maxY) maxY = point.y;
  }

  const tableHeight = Math.max(0.05, maxY - minY);
  // Guarantee >=8% frame headspace (and >=15% of table height) so tall top-row dolly heads are never clipped
  const topHeadspace = Math.max(0.08, tableHeight * 0.15);
  const sideAndBottomMargin = 0.012;

  const clampedLeft = clampNormalizedCoordinate(minX - sideAndBottomMargin, 0, 0.96);
  const clampedTop = clampNormalizedCoordinate(minY - topHeadspace, 0, 0.96);
  const clampedRight = clampNormalizedCoordinate(maxX + sideAndBottomMargin, clampedLeft + 0.04, 1);
  const clampedBottom = clampNormalizedCoordinate(maxY + sideAndBottomMargin, clampedTop + 0.04, 1);

  return {
    x: clampedLeft,
    y: clampedTop,
    width: Math.max(0.04, clampedRight - clampedLeft),
    height: Math.max(0.04, clampedBottom - clampedTop),
  };
}

interface ProjectedCellGeometry {
  cellNumber: string;
  polygonPoints: string;
  labelX: number;
  labelY: number;
  isZero: boolean;
  isRed: boolean;
}

export const InteractiveTableQuadCalibrator: React.FC<InteractiveTableQuadCalibratorProps> = ({
  videoElement,
  mediaStream,
  tableQuad,
  onChangeQuad,
  detectedDollyBox = null,
  detectedNumber = null,
  zeroColumnRatio = 1.0,
  onVideoDimensionsChange,
  calibratedWidth,
  calibratedHeight,
}) => {
  const internalVideoRef = useRef<HTMLVideoElement | null>(null);
  const overlayContainerRef = useRef<HTMLDivElement | null>(null);
  const [videoSize, setVideoSize] = useState<{ width: number; height: number }>({
    width: 0,
    height: 0,
  });
  const [overlayPixelSize, setOverlayPixelSize] = useState<{ width: number; height: number }>({
    width: 960,
    height: 540,
  });
  const [draggingCornerIndex, setDraggingCornerIndex] = useState<number | null>(null);

  const safeQuad = useMemo(() => normalizeTableQuad(tableQuad), [tableQuad]);
  const safeZeroRatio =
    typeof zeroColumnRatio === "number" && Number.isFinite(zeroColumnRatio)
      ? Math.max(0.2, Math.min(2.0, zeroColumnRatio))
      : 1.0;

  const effectiveStream =
    mediaStream ??
    (videoElement?.srcObject instanceof MediaStream ? videoElement.srcObject : null);

  useEffect(() => {
    const videoNode = internalVideoRef.current;
    if (!videoNode) return;
    videoNode.srcObject = effectiveStream;
    if (effectiveStream) {
      videoNode.play().catch(() => {});
    }
  }, [effectiveStream]);

  useEffect(() => {
    if (!effectiveStream && videoElement && videoElement.videoWidth > 0 && videoElement.videoHeight > 0) {
      setVideoSize({ width: videoElement.videoWidth, height: videoElement.videoHeight });
    }
  }, [effectiveStream, videoElement]);

  useEffect(() => {
    const container = overlayContainerRef.current;
    if (!container) return;

    const syncOverlayDimensions = () => {
      const rect = container.getBoundingClientRect();
      if (rect.width > 10 && rect.height > 10) {
        setOverlayPixelSize({
          width: Math.round(rect.width),
          height: Math.round(rect.height),
        });
      }
    };

    syncOverlayDimensions();
    if (typeof ResizeObserver !== "undefined") {
      const observer = new ResizeObserver(syncOverlayDimensions);
      observer.observe(container);
      return () => observer.disconnect();
    }
    window.addEventListener("resize", syncOverlayDimensions);
    return () => window.removeEventListener("resize", syncOverlayDimensions);
  }, [effectiveStream]);

  const handleVideoMetadataLoaded = () => {
    const videoNode = internalVideoRef.current;
    if (!videoNode) return;
    const width = videoNode.videoWidth;
    const height = videoNode.videoHeight;
    if (width > 0 && height > 0) {
      setVideoSize({ width, height });
      onVideoDimensionsChange?.(width, height);
    }
  };

  const getPointerNormalizedCoordinate = (
    clientX: number,
    clientY: number
  ): [number, number] | null => {
    const container = overlayContainerRef.current;
    if (!container) return null;
    const rect = container.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    return [
      Number(clampNormalizedCoordinate((clientX - rect.left) / rect.width).toFixed(4)),
      Number(clampNormalizedCoordinate((clientY - rect.top) / rect.height).toFixed(4)),
    ];
  };

  const handleCornerPointerDown = (
    event: React.PointerEvent<HTMLButtonElement>,
    cornerIndex: number
  ) => {
    event.preventDefault();
    event.stopPropagation();
    event.currentTarget.setPointerCapture(event.pointerId);
    setDraggingCornerIndex(cornerIndex);
  };

  const handleCornerPointerMove = (
    event: React.PointerEvent<HTMLButtonElement>,
    cornerIndex: number
  ) => {
    if (draggingCornerIndex !== cornerIndex) return;
    const nextPoint = getPointerNormalizedCoordinate(event.clientX, event.clientY);
    if (!nextPoint) return;

    const updatedQuad: [number, number][] = safeQuad.map((point, index) =>
      index === cornerIndex ? nextPoint : [point[0], point[1]]
    );
    onChangeQuad(updatedQuad);
  };

  const handleCornerPointerUp = (
    event: React.PointerEvent<HTMLButtonElement>,
    cornerIndex: number
  ) => {
    if (draggingCornerIndex !== cornerIndex) return;
    if (event.currentTarget.hasPointerCapture(event.pointerId)) {
      event.currentTarget.releasePointerCapture(event.pointerId);
    }
    setDraggingCornerIndex(null);
  };

  const handleResetRobRunDefault = () => {
    onChangeQuad(DEFAULT_ROBRUN_TABLE_QUAD.map(([x, y]) => [x, y]));
  };

  const { projectedCells, outerGridPolygon, zeroZonePolygon } = useMemo(() => {
    const projectPoint = solveTableGridHomography(safeQuad);
    const width = overlayPixelSize.width;
    const height = overlayPixelSize.height;

    const toSvgCoord = (gridColumn: number, gridRow: number) => {
      const normalized = projectPoint(gridColumn, gridRow);
      return {
        x: normalized.x * width,
        y: normalized.y * height,
      };
    };

    const formatPolygon = (points: Array<{ x: number; y: number }>) =>
      points.map((point) => `${point.x.toFixed(1)},${point.y.toFixed(1)}`).join(" ");

    const cells: ProjectedCellGeometry[] = [];

    const zeroCorners = [
      toSvgCoord(-safeZeroRatio, 0),
      toSvgCoord(0, 0),
      toSvgCoord(0, 3),
      toSvgCoord(-safeZeroRatio, 3),
    ];
    const zeroCenter = toSvgCoord(-safeZeroRatio * 0.5, 1.5);
    cells.push({
      cellNumber: "0",
      polygonPoints: formatPolygon(zeroCorners),
      labelX: zeroCenter.x,
      labelY: zeroCenter.y,
      isZero: true,
      isRed: false,
    });

    for (let columnIndex = 0; columnIndex < 12; columnIndex += 1) {
      for (let rowIndex = 0; rowIndex < 3; rowIndex += 1) {
        // ROB RUN European felt: TOP row 3..36, MID row 2..35, BOT row 1..34
        const cellNumber = String(columnIndex * 3 + (3 - rowIndex));
        const corners = [
          toSvgCoord(columnIndex, rowIndex),
          toSvgCoord(columnIndex + 1, rowIndex),
          toSvgCoord(columnIndex + 1, rowIndex + 1),
          toSvgCoord(columnIndex, rowIndex + 1),
        ];
        const center = toSvgCoord(columnIndex + 0.5, rowIndex + 0.5);
        cells.push({
          cellNumber,
          polygonPoints: formatPolygon(corners),
          labelX: center.x,
          labelY: center.y,
          isZero: false,
          isRed: EUROPEAN_RED_NUMBERS.has(cellNumber),
        });
      }
    }

    const outerGrid = formatPolygon([
      toSvgCoord(0, 0),
      toSvgCoord(12, 0),
      toSvgCoord(12, 3),
      toSvgCoord(0, 3),
    ]);

    return {
      projectedCells: cells,
      outerGridPolygon: outerGrid,
      zeroZonePolygon: formatPolygon(zeroCorners),
    };
  }, [safeQuad, safeZeroRatio, overlayPixelSize.width, overlayPixelSize.height]);

  const normalizedDetectedNumber =
    detectedNumber !== null && detectedNumber !== undefined ? String(detectedNumber).trim() : null;

  const hasResolutionDrift =
    videoSize.width > 0 &&
    calibratedWidth &&
    calibratedHeight &&
    (Math.abs(videoSize.width - calibratedWidth) / calibratedWidth > 0.15 ||
      Math.abs(videoSize.height - calibratedHeight) / calibratedHeight > 0.15);

  const cellFontSize = Math.max(8, Math.min(12, Math.round(overlayPixelSize.width / 72)));

  return (
    <div className="space-y-2">
      <div
        ref={overlayContainerRef}
        className="relative overflow-hidden rounded border border-[#263040] bg-[#0A0D12] aspect-video select-none"
      >
        {effectiveStream ? (
          <video
            ref={internalVideoRef}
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
              Click <span className="font-semibold text-[#E6ECF5]">Start Monitoring</span> to share
              your ROB RUN window, then align the 4 corner handles onto the 1–36 felt grid.
            </p>
          </div>
        )}

        {/* Perspective 0 + 3x12 Wireframe & Dolly Detection SVG Overlay */}
        <svg
          viewBox={`0 0 ${overlayPixelSize.width} ${overlayPixelSize.height}`}
          className="pointer-events-none absolute inset-0 h-full w-full"
        >
          {projectedCells.map((cell) => {
            const isWinningCell =
              normalizedDetectedNumber !== null && normalizedDetectedNumber === cell.cellNumber;

            const fillColor = isWinningCell
              ? "rgba(245, 197, 66, 0.36)"
              : cell.isZero
              ? "rgba(22, 163, 74, 0.14)"
              : "rgba(15, 23, 42, 0.12)";

            const strokeColor = isWinningCell
              ? "#F5C542"
              : cell.isZero
              ? "rgba(74, 222, 128, 0.72)"
              : "rgba(226, 232, 240, 0.42)";

            const textColor = isWinningCell
              ? "#FEF08A"
              : cell.isZero
              ? "#86EFAC"
              : cell.isRed
              ? "rgba(254, 202, 202, 0.90)"
              : "rgba(226, 232, 240, 0.85)";

            return (
              <g key={cell.cellNumber}>
                <polygon
                  points={cell.polygonPoints}
                  fill={fillColor}
                  stroke={strokeColor}
                  strokeWidth={isWinningCell ? 2.5 : 1}
                />
                <text
                  x={cell.labelX}
                  y={cell.labelY}
                  textAnchor="middle"
                  dominantBaseline="central"
                  fill={textColor}
                  fontSize={cell.isZero ? cellFontSize + 2 : cellFontSize}
                  fontWeight={isWinningCell ? 800 : 600}
                  fontFamily="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"
                  style={{
                    paintOrder: "stroke",
                    stroke: "rgba(5, 8, 13, 0.9)",
                    strokeWidth: 2.5,
                  }}
                >
                  {cell.cellNumber}
                </text>
              </g>
            );
          })}

          {/* Crisp outer borders for 0 trapezoid and 1-36 grid */}
          <polygon
            points={zeroZonePolygon}
            fill="none"
            stroke="rgba(34, 197, 94, 0.85)"
            strokeWidth={1.75}
            strokeDasharray="4 3"
          />
          <polygon
            points={outerGridPolygon}
            fill="none"
            stroke="#F5C542"
            strokeWidth={2}
          />

          {/* Detected Golden Dolly Bounding Box */}
          {detectedDollyBox &&
            detectedDollyBox.width > 0 &&
            detectedDollyBox.height > 0 && (
              <g>
                <rect
                  x={detectedDollyBox.x * overlayPixelSize.width}
                  y={detectedDollyBox.y * overlayPixelSize.height}
                  width={detectedDollyBox.width * overlayPixelSize.width}
                  height={detectedDollyBox.height * overlayPixelSize.height}
                  fill="rgba(245, 197, 66, 0.16)"
                  stroke="#F5C542"
                  strokeWidth={2.5}
                  rx={3}
                />
                <rect
                  x={detectedDollyBox.x * overlayPixelSize.width}
                  y={Math.max(4, detectedDollyBox.y * overlayPixelSize.height - 19)}
                  width={normalizedDetectedNumber ? 76 : 52}
                  height={17}
                  rx={2}
                  fill="#F5C542"
                />
                <text
                  x={detectedDollyBox.x * overlayPixelSize.width + 5}
                  y={Math.max(4, detectedDollyBox.y * overlayPixelSize.height - 19) + 12}
                  fill="#0A0D12"
                  fontSize={10}
                  fontWeight={800}
                  fontFamily="ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace"
                >
                  {normalizedDetectedNumber ? `DOLLY #${normalizedDetectedNumber}` : "DOLLY"}
                </text>
              </g>
            )}
        </svg>

        {/* 4 Draggable Perspective Corner Handles with Pointer Capture */}
        <div className="pointer-events-none absolute inset-0 touch-none">
          {CORNER_HANDLE_METADATA.map((corner) => {
            const [normX, normY] = safeQuad[corner.index];
            const isDragging = draggingCornerIndex === corner.index;
            const isTopCorner = corner.index === 0 || corner.index === 1;
            const isRightCorner = corner.index === 1 || corner.index === 2;

            return (
              <button
                key={corner.code}
                type="button"
                title={corner.tooltip}
                onPointerDown={(event) => handleCornerPointerDown(event, corner.index)}
                onPointerMove={(event) => handleCornerPointerMove(event, corner.index)}
                onPointerUp={(event) => handleCornerPointerUp(event, corner.index)}
                onPointerCancel={(event) => handleCornerPointerUp(event, corner.index)}
                style={{
                  left: `${normX * 100}%`,
                  top: `${normY * 100}%`,
                }}
                className={`pointer-events-auto absolute -translate-x-1/2 -translate-y-1/2 flex h-7 w-7 items-center justify-center rounded-full touch-none focus:outline-none ${
                  isDragging ? "z-30 cursor-grabbing scale-110" : "z-20 cursor-grab hover:scale-110"
                } transition-transform`}
              >
                <span
                  className={`h-4 w-4 rounded-full border-2 shadow-md ${
                    isDragging
                      ? "border-white bg-[#F5C542] ring-4 ring-[#F5C542]/40"
                      : "border-[#0A0D12] bg-[#F5C542] ring-2 ring-[#F5C542]/50"
                  }`}
                />
                <span
                  className={`pointer-events-none absolute whitespace-nowrap rounded border border-[#F5C542]/60 bg-[#0A0D12]/90 px-1.5 py-0.5 text-[10px] font-bold tabular-nums-mono text-[#F5C542] shadow ${
                    isTopCorner ? "-top-6" : "top-6"
                  } ${isRightCorner ? "right-0" : "left-0"}`}
                >
                  {corner.label}
                </span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Footer Hint + Reset ROB RUN Default */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded border border-[#263040] bg-[#0A0D12] px-3 py-2 text-[11px] text-[#8B98AB]">
        <div className="flex items-center gap-2">
          <Crosshair className="h-3.5 w-3.5 shrink-0 text-[#F5C542]" />
          <span>
            Drag the 4 corners onto ROB RUN&apos;s 1–36 grid (3, 36, 34, 1) — Zero aligns
            automatically on the left.
          </span>
        </div>
        <div className="flex items-center gap-2.5">
          <span className="tabular-nums-mono text-[#E6ECF5]">
            {videoSize.width > 0 ? `${videoSize.width}×${videoSize.height}px` : "No stream"}
          </span>
          <button
            type="button"
            onClick={handleResetRobRunDefault}
            className="inline-flex items-center gap-1 rounded border border-[#F5C542]/40 bg-[#F5C542]/10 px-2 py-0.5 text-[11px] font-semibold text-[#F5C542] hover:bg-[#F5C542]/20"
          >
            <RotateCcw className="h-3 w-3" />
            Reset ROB RUN Default
          </button>
        </div>
      </div>

      {hasResolutionDrift && (
        <div className="rounded border border-[#D97706]/50 bg-[#D97706]/10 px-3 py-2 text-xs text-[#D97706]">
          Resolution drift detected: live capture is {videoSize.width}×{videoSize.height}px vs
          profile baseline {calibratedWidth}×{calibratedHeight}px. Verify the 4 corner handles still
          sit cleanly on squares 3, 36, 34, and 1.
        </div>
      )}
    </div>
  );
};
