'use client';

import { type ReactElement, useId } from 'react';

type Point = [number, number];
type SparklineKind = 'line' | 'area';

interface SparklineProps {
  data: ReadonlyArray<number | null>;
  /** Logical viewBox width; SVG stretches to container width unless `fit="fixed"`. */
  width?: number;
  height?: number;
  color?: string;
  kind?: SparklineKind;
  fillOpacity?: number;
  className?: string;
  /**
   * `fill`（默认）：横向铺满容器，高度用 `height`。
   * `fixed`：按 `width`/`height` 像素旁挂，不拉伸占满。
   */
  fit?: 'fill' | 'fixed';
}

/**
 * SVG sparkline. Uses `currentColor` so CSS variables (and theme tokens)
 * resolve correctly — SVG presentation attributes often ignore `var(...)`.
 */
export default function Sparkline({
  data,
  width = 200,
  height = 28,
  color = 'var(--color-primary)',
  kind = 'line',
  fillOpacity = 0.18,
  className = '',
  fit = 'fill',
}: SparklineProps) {
  const reactId = useId().replace(/:/g, '');
  const finite = data.filter((value): value is number => Number.isFinite(value));
  if (finite.length === 0) return null;

  const pad = 1;
  const min = Math.min(...finite);
  const max = Math.max(...finite);
  const flat = max === min;
  const range = flat ? 1 : max - min;
  const xStep = (width - pad * 2) / Math.max(data.length - 1, 1);
  // Flat series (e.g. all zeros) sits mid-band so KPI cards don't look like a bottom border.
  const midY = height * 0.55;

  const segments: Point[][] = [];
  let current: Point[] | undefined;
  for (const [index, value] of data.entries()) {
    if (!Number.isFinite(value)) {
      current = undefined;
      continue;
    }
    if (!current) {
      current = [];
      segments.push(current);
    }
    const x = pad + index * xStep;
    const y = flat ? midY : pad + (height - pad * 2) * (1 - (value - min) / range);
    current.push([x, y]);
  }

  const gradId = `spark-area-${reactId}`;
  const fixed = fit === 'fixed';
  const area = kind === 'area';
  // Paint area fills and isolated dots before the outlines, even across gaps.
  const fills: ReactElement[] = [];
  const strokes: ReactElement[] = [];
  for (const [index, segment] of segments.entries()) {
    const [startX, startY] = segment[0];
    if (segment.length === 1) {
      const layer = area ? fills : strokes;
      layer.push(<circle key={index} cx={startX} cy={startY} r={1.5} fill="currentColor" />);
      continue;
    }
    const line = segment.map(([x, y], i) => `${i === 0 ? 'M' : 'L'} ${x} ${y}`).join(' ');
    if (area) {
      const endX = segment[segment.length - 1][0];
      const path = `${line} L ${endX} ${height - pad} L ${startX} ${height - pad} Z`;
      fills.push(<path key={`area-${index}`} d={path} fill={`url(#${gradId})`} />);
    }
    strokes.push(
      <path
        key={`line-${index}`}
        d={line}
        fill="none"
        stroke="currentColor"
        strokeWidth={1.5}
        strokeLinejoin="round"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
      />,
    );
  }

  return (
    <div
      className={`${fixed ? 'shrink-0' : 'w-full min-w-0'} ${className}`}
      style={{ color, width: fixed ? width : undefined }}
      aria-hidden="true"
    >
      <svg
        className="block w-full"
        style={{ height }}
        viewBox={`0 0 ${width} ${height}`}
        preserveAspectRatio="none"
      >
        {area && (
          <defs>
            <linearGradient id={gradId} x1="0" x2="0" y1="0" y2="1">
              <stop offset="0%" stopColor="currentColor" stopOpacity={fillOpacity} />
              <stop offset="100%" stopColor="currentColor" stopOpacity={0} />
            </linearGradient>
          </defs>
        )}
        {fills}
        {strokes}
      </svg>
    </div>
  );
}
