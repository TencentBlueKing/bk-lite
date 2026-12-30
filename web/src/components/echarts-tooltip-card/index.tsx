import React, { useCallback, useEffect, useRef } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';

export const ECHARTS_AXIS_TOOLTIP_EDGE_PX = 24;
export const ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR = 'data-echarts-axis-tooltip';
export const ECHARTS_AXIS_TOOLTIP_BODY_ATTR = 'data-axis-tooltip-body';
export const ECHARTS_AXIS_TOOLTIP_HEADER_ATTR = 'data-axis-tooltip-header';
export const ECHARTS_AXIS_TOOLTIP_FOOTER_ATTR = 'data-axis-tooltip-footer';
export const ECHARTS_AXIS_TOOLTIP_SERIES_ATTR = 'data-axis-tooltip-series';
export const ECHARTS_AXIS_TOOLTIP_ACTIVE_CLASS = 'is-axis-tooltip-active';
export const ECHARTS_AXIS_TOOLTIP_FOCUS_ATTR = 'data-axis-tooltip-focus';
export const ECHARTS_AXIS_TOOLTIP_CLASS = 'echarts-axis-tooltip-scroll';
const ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_VAR = '--echarts-axis-tooltip-max-height';
const ECHARTS_AXIS_TOOLTIP_MAX_WIDTH_VAR = '--echarts-axis-tooltip-max-width';

const TOOLTIP_SCROLL_STYLE = `
.${ECHARTS_AXIS_TOOLTIP_CLASS} {
  box-sizing: border-box !important;
  max-height: var(${ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_VAR}) !important;
  max-width: var(${ECHARTS_AXIS_TOOLTIP_MAX_WIDTH_VAR}) !important;
  overflow-x: hidden !important;
  overflow-y: auto !important;
  overscroll-behavior: contain;
}
.${ECHARTS_AXIS_TOOLTIP_CLASS}:has([${ECHARTS_AXIS_TOOLTIP_BODY_ATTR}]) {
  flex-direction: column !important;
  overflow: hidden !important;
}
.${ECHARTS_AXIS_TOOLTIP_CLASS} [${ECHARTS_AXIS_TOOLTIP_HEADER_ATTR}],
.${ECHARTS_AXIS_TOOLTIP_CLASS} [${ECHARTS_AXIS_TOOLTIP_FOOTER_ATTR}] {
  flex: 0 0 auto;
}
.${ECHARTS_AXIS_TOOLTIP_CLASS} [${ECHARTS_AXIS_TOOLTIP_FOOTER_ATTR}] {
  padding: 0 calc(8em / 12) 0;
}
.${ECHARTS_AXIS_TOOLTIP_CLASS} [${ECHARTS_AXIS_TOOLTIP_BODY_ATTR}] {
  flex: 1 1 auto;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
}
.${ECHARTS_AXIS_TOOLTIP_CLASS} [${ECHARTS_AXIS_TOOLTIP_SERIES_ATTR}] {
  max-width: 100%;
  min-width: 0;
}
.${ECHARTS_AXIS_TOOLTIP_CLASS} [${ECHARTS_AXIS_TOOLTIP_SERIES_ATTR}] > span:nth-child(2):last-child {
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.${ECHARTS_AXIS_TOOLTIP_CLASS} [${ECHARTS_AXIS_TOOLTIP_SERIES_ATTR}].${ECHARTS_AXIS_TOOLTIP_ACTIVE_CLASS} {
  background: color-mix(in srgb, var(--axis-tooltip-series, var(--color-primary)) 18%, transparent);
  border-radius: 4px;
}
`;

function ensureTooltipScrollStyle(): void {
  if (typeof document === 'undefined') return;
  let style = document.getElementById(ECHARTS_AXIS_TOOLTIP_CLASS);
  if (!style) {
    style = document.createElement('style');
    style.id = ECHARTS_AXIS_TOOLTIP_CLASS;
    document.head.appendChild(style);
  }
  if (style.textContent !== TOOLTIP_SCROLL_STYLE) {
    style.textContent = TOOLTIP_SCROLL_STYLE;
  }
}

const CLIP_OVERFLOW = new Set(['hidden', 'auto', 'scroll', 'clip']);

export interface EChartsAxisTooltipSize {
  contentSize: number[];
  viewSize: number[];
}

export interface EChartsAxisTooltipOffset {
  x?: number;
  y?: number;
  comfortHeight?: number;
  minComfortHeight?: number;
}

export const ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_RATIO = 0.8;
export const ECHARTS_AXIS_TOOLTIP_MAX_WIDTH_RATIO = 0.6;
export const ECHARTS_AXIS_TOOLTIP_MAX_WIDTH_PX = 320;

export function resolveTooltipMaxWidth(chartWidth: number): number {
  const width = Math.max(0, Math.floor(chartWidth));
  if (width <= 0) {
    return 0;
  }
  return Math.min(
    ECHARTS_AXIS_TOOLTIP_MAX_WIDTH_PX,
    Math.floor(width * ECHARTS_AXIS_TOOLTIP_MAX_WIDTH_RATIO),
  );
}
export const ECHARTS_AXIS_TOOLTIP_COMFORT_ROWS = 10;
export const AXIS_TOOLTIP_FONT_PX = 12;
export const AXIS_TOOLTIP_MARKER_PX = 10;
export const AXIS_TOOLTIP_ROW_GAP_PX = 2;
export const AXIS_TOOLTIP_PADDING_Y_PX = 4;
export const AXIS_TOOLTIP_HEADER_GAP_PX = 4;

export interface AxisTooltipComfortMetrics {
  fontSize: number;
  markerSize: number;
  rowGap: number;
  paddingY: number;
  headerGap: number;
  tooltipPadding?: number;
  borderWidth?: number;
}

const DEFAULT_AXIS_TOOLTIP_COMFORT_METRICS: Required<AxisTooltipComfortMetrics> = {
  fontSize: AXIS_TOOLTIP_FONT_PX,
  markerSize: AXIS_TOOLTIP_MARKER_PX,
  rowGap: AXIS_TOOLTIP_ROW_GAP_PX,
  paddingY: AXIS_TOOLTIP_PADDING_Y_PX,
  headerGap: AXIS_TOOLTIP_HEADER_GAP_PX,
  // HTML 提示框在 padding 未设置时用 10，见 echarts getPaddingFromTooltipModel。
  tooltipPadding: 10,
  borderWidth: 1,
};

export function axisTooltipComfortHeight(
  metrics?: Partial<AxisTooltipComfortMetrics>,
  rows = ECHARTS_AXIS_TOOLTIP_COMFORT_ROWS,
): number {
  const m = { ...DEFAULT_AXIS_TOOLTIP_COMFORT_METRICS, ...metrics };
  const lineHeight = Math.round((m.fontSize * 3) / 2);
  const rowHeight = Math.max(m.markerSize, lineHeight) + m.rowGap;
  const header = m.paddingY + lineHeight;
  const bodyPadding = m.headerGap + m.paddingY;
  const chrome = m.tooltipPadding * 2 + m.borderWidth * 2;
  return header + bodyPadding + Math.max(0, rows) * rowHeight + chrome;
}

export function axisTooltipLinkHintHeight(fontSize: number): number {
  const text = fontSize * 0.85;
  return Math.ceil(text * 0.45 + text * 0.35 + 1 + text * 1.35);
}

export function axisTooltipComfortForScale(
  scale: (value: number) => number,
  extraHeight = 0,
): {
  comfortHeight: number;
  minComfortHeight: number;
} {
  const metrics: AxisTooltipComfortMetrics = {
    fontSize: scale(AXIS_TOOLTIP_FONT_PX),
    markerSize: scale(AXIS_TOOLTIP_MARKER_PX),
    rowGap: scale(AXIS_TOOLTIP_ROW_GAP_PX),
    paddingY: scale(AXIS_TOOLTIP_PADDING_Y_PX),
    headerGap: scale(AXIS_TOOLTIP_HEADER_GAP_PX),
  };
  const extra = Math.max(0, Math.ceil(extraHeight));
  return {
    comfortHeight: axisTooltipComfortHeight(metrics) + extra,
    minComfortHeight: axisTooltipComfortHeight(metrics, 1) + extra,
  };
}

export function resolveScrollableTooltipMaxHeight(
  availableHeight: number,
  visibleHeight: number,
  comfortHeight = axisTooltipComfortHeight(),
  minComfortHeight = axisTooltipComfortHeight(undefined, 1),
): number {
  const available = Math.max(0, Math.floor(availableHeight));
  const ratioCap = Math.floor(Math.max(0, visibleHeight) * ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_RATIO);
  const rowCap = Math.max(0, Math.floor(comfortHeight));
  const minCap = Math.max(0, Math.floor(minComfortHeight));
  const comfort = Math.min(ratioCap, rowCap);
  const floored = Math.max(comfort, Math.min(minCap, available));
  return Math.min(available, floored);
}

export function visibleChartWindow(el: HTMLElement | null | undefined): {
  topInset: number;
  height: number;
} | undefined {
  const chart = el?.parentElement;
  if (!chart?.isConnected) {
    return undefined;
  }
  const chartRect = chart.getBoundingClientRect();
  if (chartRect.height <= 0) {
    return undefined;
  }
  let top = chartRect.top;
  let bottom = chartRect.bottom;
  let node = chart.parentElement;
  while (node) {
    const style = getComputedStyle(node);
    if (CLIP_OVERFLOW.has(style.overflowY) || CLIP_OVERFLOW.has(style.overflow)) {
      const rect = node.getBoundingClientRect();
      if (rect.height > 0) {
        top = Math.max(top, rect.top);
        bottom = Math.min(bottom, rect.bottom);
      }
    }
    node = node.parentElement;
  }
  return {
    topInset: Math.max(0, Math.floor(top - chartRect.top)),
    height: Math.max(0, Math.floor(bottom - top)),
  };
}

export function applyScrollableEChartsTooltip(
  el: HTMLElement | null | undefined,
  viewHeight: number,
  offsetY = 0,
  availableHeight?: number,
  comfort?: { height?: number; minHeight?: number; visibleHeight?: number; maxWidth?: number },
): void {
  if (!el) {
    return;
  }

  const available = availableHeight ?? (
    viewHeight - Math.max(0, offsetY) - ECHARTS_AXIS_TOOLTIP_EDGE_PX
  );
  const maxHeight = resolveScrollableTooltipMaxHeight(
    available,
    comfort?.visibleHeight ?? viewHeight,
    comfort?.height,
    comfort?.minHeight,
  );
  // show() 会整段重写 tooltip 的 style.cssText，内联 height 会先消失再被加回，
  // 鼠标横向移动时盒子就在内容全高和上限之间跳。上限写在父节点的 CSS 变量和
  // class 上，cssText 被清掉后高度仍然不变。
  ensureTooltipScrollStyle();
  const host = el.parentElement ?? el;
  host.style.setProperty(ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_VAR, `${maxHeight}px`);
  if (comfort?.maxWidth != null && comfort.maxWidth > 0) {
    host.style.setProperty(ECHARTS_AXIS_TOOLTIP_MAX_WIDTH_VAR, `${Math.floor(comfort.maxWidth)}px`);
    el.style.maxWidth = `${Math.floor(comfort.maxWidth)}px`;
  }
  el.classList.add(ECHARTS_AXIS_TOOLTIP_CLASS);
  el.style.boxSizing = 'border-box';
  el.style.maxHeight = `${maxHeight}px`;
  el.style.height = '';
  el.style.overflowY = 'auto';
  el.style.overscrollBehavior = 'contain';
  const body = el.querySelector(`[${ECHARTS_AXIS_TOOLTIP_BODY_ATTR}]`);
  const scroller = body instanceof HTMLElement ? body : el;
  if (scroller !== el) {
    el.removeAttribute(ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR);
  }
  scroller.setAttribute(ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR, 'scroll');
  if (body instanceof HTMLElement) {
    // show() 会把根节点写成 display:block。这里用内联 flex 排标题和名单。
    // 不能写进带 !important 的样式表，否则 ECharts 离开图表时设置的 display:none 不会生效。
    el.style.display = 'flex';
    el.style.flexDirection = 'column';
    // 链接提示钉在底部后，ECharts 的 10px 底边距会在提示下面再空一截。
    if (el.querySelector(`[${ECHARTS_AXIS_TOOLTIP_FOOTER_ATTR}]`)) {
      el.style.paddingBottom = '4px';
    }
  }
  const rawFocus = host.getAttribute(ECHARTS_AXIS_TOOLTIP_FOCUS_ATTR);
  const focused = rawFocus != null && rawFocus !== '' ? Number(rawFocus) : null;
  paintAxisTooltipSeriesFocus(
    el,
    Number.isInteger(focused) ? focused : null,
    Number.isInteger(focused) && !el.matches(':hover'),
  );
}

export function axisTooltipSeriesColorStyle(color: unknown): string {
  if (typeof color !== 'string') return '';
  const trimmed = color.trim();
  if (!/^(#[0-9a-fA-F]{3,8}|rgba?\([^)]*\)|[a-zA-Z]+)$/.test(trimmed)) return '';
  return `--axis-tooltip-series:${trimmed};`;
}

export function scrollDeltaToRevealRow(
  viewTop: number,
  viewHeight: number,
  rowTop: number,
  rowHeight: number,
): number {
  const viewBottom = viewTop + viewHeight;
  const rowBottom = rowTop + rowHeight;
  if (rowTop >= viewTop && rowBottom <= viewBottom) return 0;
  if (rowTop < viewTop) return rowTop - viewTop;
  return rowBottom - viewBottom;
}

export function revealAxisTooltipRow(scroller: HTMLElement, row: HTMLElement): void {
  const view = scroller.getBoundingClientRect();
  const item = row.getBoundingClientRect();
  const delta = scrollDeltaToRevealRow(view.top, view.height, item.top, item.height);
  if (delta !== 0) scroller.scrollTop += delta;
}

export function paintAxisTooltipSeriesFocus(
  tooltip: ParentNode,
  seriesIndex: number | null,
  allowScroll: boolean,
): void {
  const rows = tooltip.querySelectorAll(`[${ECHARTS_AXIS_TOOLTIP_SERIES_ATTR}]`);
  let active: HTMLElement | null = null;
  for (const node of rows) {
    if (!(node instanceof HTMLElement)) continue;
    const on = seriesIndex != null && node.getAttribute(ECHARTS_AXIS_TOOLTIP_SERIES_ATTR) === String(seriesIndex);
    node.classList.toggle(ECHARTS_AXIS_TOOLTIP_ACTIVE_CLASS, on);
    if (on) active = node;
  }
  if (!allowScroll || !active) return;
  const scroller = active.closest(`[${ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR}="scroll"]`);
  if (scroller instanceof HTMLElement) revealAxisTooltipRow(scroller, active);
}

export interface AxisTooltipFocusChart {
  on: (event: string, handler: (params: { componentType?: string; seriesIndex?: number }) => void) => void;
  off: (event: string, handler: (params: { componentType?: string; seriesIndex?: number }) => void) => void;
  getDom: () => HTMLElement;
}

export function syncAxisTooltipSeriesFocus(
  chartDom: HTMLElement,
  seriesIndex: number | null,
  allowScroll: boolean,
): void {
  if (seriesIndex == null) chartDom.removeAttribute(ECHARTS_AXIS_TOOLTIP_FOCUS_ATTR);
  else chartDom.setAttribute(ECHARTS_AXIS_TOOLTIP_FOCUS_ATTR, String(seriesIndex));
  const tooltip = chartDom.querySelector(`.${ECHARTS_AXIS_TOOLTIP_CLASS}`);
  if (!(tooltip instanceof HTMLElement)) return;
  paintAxisTooltipSeriesFocus(tooltip, seriesIndex, allowScroll && !tooltip.matches(':hover'));
}

export function bindAxisTooltipSeriesFocus(chart: object): () => void {
  if (!isAxisTooltipFocusChart(chart)) return () => {};
  let token = 0;
  const onOver = (params: { componentType?: string; seriesIndex?: number }) => {
    if (params?.componentType !== 'series' || !Number.isInteger(params.seriesIndex)) return;
    token += 1;
    syncAxisTooltipSeriesFocus(chart.getDom(), params.seriesIndex, true);
  };
  const onOut = (params: { componentType?: string; seriesIndex?: number }) => {
    if (params?.componentType !== 'series') return;
    const scheduled = token;
    queueMicrotask(() => {
      if (scheduled !== token) return;
      const dom = chart.getDom();
      const tooltip = dom.querySelector(`.${ECHARTS_AXIS_TOOLTIP_CLASS}`);
      if (tooltip instanceof HTMLElement && tooltip.matches(':hover')) return;
      syncAxisTooltipSeriesFocus(dom, null, false);
    });
  };
  chart.on('mouseover', onOver);
  chart.on('mouseout', onOut);
  return () => {
    chart.off('mouseover', onOver);
    chart.off('mouseout', onOut);
  };
}

function isAxisTooltipFocusChart(chart: object): chart is AxisTooltipFocusChart {
  const candidate = chart as AxisTooltipFocusChart;
  return typeof candidate.on === 'function'
    && typeof candidate.off === 'function'
    && typeof candidate.getDom === 'function';
}

export function findScrollableEChartsTooltip(root: ParentNode): HTMLElement | null {
  return root.querySelector(`[${ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR}="scroll"]`);
}

export function resolveWheelDeltaY(event: Pick<WheelEvent, 'deltaY' | 'deltaMode'>): number {
  return event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY;
}

export function shouldForwardWheelToEChartsTooltip(
  event: Pick<WheelEvent, 'target'>,
  root: ParentNode,
): HTMLElement | null {
  const tooltip = findScrollableEChartsTooltip(root);
  if (!tooltip) {
    return null;
  }
  if (event.target instanceof Node && tooltip.contains(event.target)) {
    return null;
  }
  if (tooltip.scrollHeight <= tooltip.clientHeight + 1) {
    return null;
  }
  return tooltip;
}

export function bindChartTooltipWheelScroll(root: HTMLElement): () => void {
  const onWheel = (event: WheelEvent) => {
    const tooltip = shouldForwardWheelToEChartsTooltip(event, root);
    if (!tooltip) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    tooltip.scrollTop += resolveWheelDeltaY(event);
  };

  root.addEventListener('wheel', onWheel, { capture: true, passive: false });
  return () => {
    root.removeEventListener('wheel', onWheel, { capture: true });
  };
}

export function useChartTooltipWheelScrollRef() {
  const unbindRef = useRef<(() => void) | null>(null);

  useEffect(() => {
    return () => {
      unbindRef.current?.();
      unbindRef.current = null;
    };
  }, []);

  return useCallback((node: HTMLElement | null) => {
    unbindRef.current?.();
    unbindRef.current = node ? bindChartTooltipWheelScroll(node) : null;
  }, []);
}

export function placeEChartsAxisTooltip(
  point: number[],
  size: EChartsAxisTooltipSize,
  el?: HTMLElement | null,
  offset?: EChartsAxisTooltipOffset,
): [number, number] {
  const offsetX = offset?.x ?? 40;
  const offsetY = offset?.y ?? 10;
  const viewHeight = size.viewSize[1] || 0;
  const visible = el ? visibleChartWindow(el) : undefined;
  const y = Math.max(offsetY, visible?.topInset ?? 0);
  const visibleBottom = visible ? visible.topInset + visible.height : viewHeight;
  const visibleHeight = visible?.height ?? viewHeight;
  const chartWidth = size.viewSize[0] || 0;
  const maxWidth = resolveTooltipMaxWidth(chartWidth);
  applyScrollableEChartsTooltip(
    el,
    viewHeight,
    y,
    visibleBottom - y - ECHARTS_AXIS_TOOLTIP_EDGE_PX,
    {
      visibleHeight,
      height: offset?.comfortHeight,
      minHeight: offset?.minComfortHeight,
      maxWidth,
    },
  );
  const tooltipWidth = maxWidth > 0
    ? Math.min(size.contentSize[0], maxWidth)
    : size.contentSize[0];
  let x = point[0] + offsetX;
  if (x + tooltipWidth > chartWidth) {
    x = Math.max(0, point[0] - tooltipWidth - offsetX);
  }
  return [x, y];
}

export interface EChartsTooltipCardRow {
  key?: React.Key;
  color?: string;
  markerShape?: 'circle' | 'square' | 'none';
  label: React.ReactNode;
  value?: React.ReactNode;
}

export interface EChartsTooltipCardProps {
  title?: React.ReactNode;
  rows: EChartsTooltipCardRow[];
  minWidth?: number;
}

const containerStyle: React.CSSProperties = {
  minWidth: 148,
  borderRadius: 8,
  border: '1px solid var(--color-border-1)',
  background: 'var(--color-bg-1)',
  padding: '10px 12px',
  boxShadow: '0 8px 24px rgba(15, 23, 42, 0.08)',
  color: 'var(--color-text-1)',
};

const titleStyle: React.CSSProperties = {
  position: 'sticky',
  top: 0,
  zIndex: 1,
  marginBottom: 6,
  background: 'var(--color-bg-1)',
  color: 'var(--color-text-2)',
  fontSize: 12,
  fontWeight: 600,
  lineHeight: 1.4,
};

const rowStyle: React.CSSProperties = {
  display: 'flex',
  alignItems: 'center',
  gap: 8,
  fontSize: 12,
  lineHeight: 1.4,
};

const rowLabelStyle: React.CSSProperties = {
  flex: 1,
  color: 'var(--color-text-1)',
};

const rowValueStyle: React.CSSProperties = {
  color: 'var(--color-text-1)',
  fontWeight: 600,
  whiteSpace: 'nowrap',
};

const EChartsTooltipCard: React.FC<EChartsTooltipCardProps> = ({
  title,
  rows,
  minWidth,
}) => {
  return (
    <div
      {...{ [ECHARTS_AXIS_TOOLTIP_BODY_ATTR]: '' }}
      style={{
        ...containerStyle,
        ...(minWidth ? { minWidth } : {}),
      }}
    >
      {title ? <div style={titleStyle}>{title}</div> : null}
      <div style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
        {rows.map((row, index) => (
          <div key={row.key ?? index} style={rowStyle}>
            {row.markerShape !== 'none' ? (
              <span
                style={{
                  display: 'inline-block',
                  width: 10,
                  minWidth: 10,
                  height: 10,
                  borderRadius: row.markerShape === 'square' ? 2 : '50%',
                  backgroundColor: row.color || 'var(--color-primary)',
                }}
              />
            ) : null}
            <span style={rowLabelStyle}>{row.label}</span>
            {row.value !== undefined && row.value !== null ? (
              <span style={rowValueStyle}>{row.value}</span>
            ) : null}
          </div>
        ))}
      </div>
    </div>
  );
};

export const renderEChartsTooltipCard = (
  props: EChartsTooltipCardProps
) => renderToStaticMarkup(<EChartsTooltipCard {...props} />);

export default EChartsTooltipCard;
