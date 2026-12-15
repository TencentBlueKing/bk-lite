import { describe, expect, it } from 'vitest';
import {
  applyScrollableEChartsTooltip,
  axisTooltipComfortForScale,
  axisTooltipComfortHeight,
  axisTooltipLinkHintHeight,
  axisTooltipSeriesColorStyle,
  bindAxisTooltipSeriesFocus,
  bindChartTooltipWheelScroll,
  ECHARTS_AXIS_TOOLTIP_ACTIVE_CLASS,
  ECHARTS_AXIS_TOOLTIP_BODY_ATTR,
  ECHARTS_AXIS_TOOLTIP_CLASS,
  ECHARTS_AXIS_TOOLTIP_EDGE_PX,
  ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_RATIO,
  ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR,
  ECHARTS_AXIS_TOOLTIP_SERIES_ATTR,
  paintAxisTooltipSeriesFocus,
  placeEChartsAxisTooltip,
  resolveScrollableTooltipMaxHeight,
  resolveTooltipMaxWidth,
  scrollDeltaToRevealRow,
  shouldForwardWheelToEChartsTooltip,
} from '@/components/echarts-tooltip-card';

function overflowingTooltip() {
  const tooltip = document.createElement('div');
  applyScrollableEChartsTooltip(tooltip, 400);
  Object.defineProperty(tooltip, 'scrollHeight', { configurable: true, value: 400 });
  Object.defineProperty(tooltip, 'clientHeight', { configurable: true, value: 150 });
  tooltip.scrollTop = 0;
  return tooltip;
}

describe('scrollable ECharts axis tooltip', () => {
  it('caps the tooltip at the smaller comfort height and enables vertical scrolling', () => {
    const el = document.createElement('div');
    applyScrollableEChartsTooltip(el, 400);
    const available = 400 - ECHARTS_AXIS_TOOLTIP_EDGE_PX;
    const cap = resolveScrollableTooltipMaxHeight(available, 400);

    expect(cap).toBe(axisTooltipComfortHeight());
    expect(cap).toBeLessThan(Math.floor(400 * ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_RATIO));
    expect(cap).toBeLessThan(available);
    expect(el.style.maxHeight).toBe(`${cap}px`);
    expect(el.style.overflowY).toBe('auto');
    expect(el.style.overscrollBehavior).toBe('contain');
    expect(el.getAttribute(ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR)).toBe('scroll');
  });

  it('keeps the tooltip inside a short chart', () => {
    const el = document.createElement('div');
    applyScrollableEChartsTooltip(el, 140);
    const available = 140 - ECHARTS_AXIS_TOOLTIP_EDGE_PX;
    const cap = resolveScrollableTooltipMaxHeight(available, 140);
    expect(cap).toBe(Math.floor(140 * ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_RATIO));
    expect(el.style.maxHeight).toBe(`${cap}px`);
    expect(el.style.boxSizing).toBe('border-box');
  });

  it('shrinks to the visible remainder when one series row cannot fit', () => {
    const el = document.createElement('div');
    applyScrollableEChartsTooltip(el, 80);
    const available = 80 - ECHARTS_AXIS_TOOLTIP_EDGE_PX;
    const cap = resolveScrollableTooltipMaxHeight(available, 80);
    expect(cap).toBe(available);
    expect(el.style.maxHeight).toBe(`${cap}px`);
    expect(Number.parseFloat(el.style.maxHeight)).toBeLessThanOrEqual(available);
  });

  it('uses the smaller of the visible remainder, 80% of the visible height, and ten series rows', () => {
    const rows = axisTooltipComfortHeight();
    const oneRow = axisTooltipComfortHeight(undefined, 1);
    expect(resolveScrollableTooltipMaxHeight(700, 760, rows, oneRow)).toBe(rows);
    expect(resolveScrollableTooltipMaxHeight(226, 260, rows, oneRow)).toBe(Math.floor(260 * 0.8));
    expect(resolveScrollableTooltipMaxHeight(126, 160, rows, oneRow)).toBe(126);
    expect(resolveScrollableTooltipMaxHeight(40, 80, rows, oneRow)).toBe(40);
    const hint = axisTooltipLinkHintHeight(12);
    expect(axisTooltipComfortForScale((value) => value, hint).comfortHeight).toBe(rows + hint);
    expect(oneRow).toBeGreaterThan(Math.floor(80 * 0.8));
    expect(resolveScrollableTooltipMaxHeight(90, 80, rows, oneRow)).toBe(oneRow);
  });

  it('fits the tooltip inside an overflow-hidden ancestor', () => {
    const card = document.createElement('div');
    card.style.overflow = 'hidden';
    const chart = document.createElement('div');
    const tooltip = document.createElement('div');
    card.append(chart);
    chart.append(tooltip);
    document.body.append(card);
    chart.getBoundingClientRect = () => ({
      x: 0, y: 0, top: 0, left: 0, right: 400, bottom: 400, width: 400, height: 400, toJSON() { return {}; },
    });
    card.getBoundingClientRect = () => ({
      x: 0, y: 0, top: 0, left: 0, right: 400, bottom: 160, width: 400, height: 160, toJSON() { return {}; },
    });

    const [, y] = placeEChartsAxisTooltip(
      [20, 40],
      { contentSize: [180, 640], viewSize: [400, 400] },
      tooltip,
      { x: 40, y: 10 },
    );

    const maxHeight = Number.parseFloat(tooltip.style.maxHeight);
    expect(y).toBe(10);
    expect(maxHeight).toBeLessThanOrEqual(160 - y - ECHARTS_AXIS_TOOLTIP_EDGE_PX);
    expect(y + maxHeight).toBeLessThanOrEqual(160);
    card.remove();
  });

  it('places the tooltip to the left when the right side overflows', () => {
    const el = document.createElement('div');
    const [x, y] = placeEChartsAxisTooltip(
      [500, 40],
      { contentSize: [180, 320], viewSize: [600, 300] },
      el,
      { x: 40, y: 10 },
    );

    expect(x).toBe(280);
    expect(y).toBe(10);
    expect(el.style.maxHeight).toBe(`${resolveScrollableTooltipMaxHeight(300 - 10 - ECHARTS_AXIS_TOOLTIP_EDGE_PX, 300)}px`);
    expect(Number.parseFloat(el.style.maxHeight)).toBe(Math.floor(300 * ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_RATIO));
    expect(el.style.overflowY).toBe('auto');
  });

  it('caps a wide tooltip at 60% of the chart and 320px so the series name stays on one line', () => {
    const el = document.createElement('div');
    const [x] = placeEChartsAxisTooltip(
      [20, 40],
      { contentSize: [640, 180], viewSize: [400, 260] },
      el,
      { x: 40, y: 10 },
    );
    const cap = resolveTooltipMaxWidth(400);

    expect(cap).toBe(Math.min(320, Math.floor(400 * 0.6)));
    expect(el.style.maxWidth).toBe(`${cap}px`);
    expect(x + cap).toBeLessThanOrEqual(400);
    expect(document.getElementById(ECHARTS_AXIS_TOOLTIP_CLASS)?.textContent).toContain('white-space: nowrap');
    expect(document.getElementById(ECHARTS_AXIS_TOOLTIP_CLASS)?.textContent).toContain('text-overflow: ellipsis');
    expect(document.getElementById(ECHARTS_AXIS_TOOLTIP_CLASS)?.textContent).not.toContain('overflow-wrap');
  });

  it('grows the ten-row cap with the screen scale and still stays inside the visible window', () => {
    const el = document.createElement('div');
    const scale = (value: number) => value * 2;
    const comfort = axisTooltipComfortForScale(scale);
    placeEChartsAxisTooltip(
      [20, 40],
      { contentSize: [180, 800], viewSize: [800, 900] },
      el,
      { x: 40, y: 10, ...comfort },
    );

    const available = 900 - 10 - ECHARTS_AXIS_TOOLTIP_EDGE_PX;
    expect(comfort.comfortHeight).toBeLessThan(Math.floor(900 * ECHARTS_AXIS_TOOLTIP_MAX_HEIGHT_RATIO));
    expect(comfort.comfortHeight).toBeGreaterThan(axisTooltipComfortHeight());
    expect(el.style.maxHeight).toBe(`${Math.min(available, comfort.comfortHeight)}px`);
    expect(el.style.height).toBe('');
  });

  it('keeps the same height cap after ECharts rewrites the tooltip inline style', () => {
    const card = document.createElement('div');
    card.style.overflow = 'hidden';
    const chart = document.createElement('div');
    const tooltip = document.createElement('div');
    const body = document.createElement('div');
    body.setAttribute(ECHARTS_AXIS_TOOLTIP_BODY_ATTR, '');
    tooltip.append(body);
    card.append(chart);
    chart.append(tooltip);
    document.body.append(card);
    chart.getBoundingClientRect = () => ({
      x: 0, y: 0, top: 0, left: 0, right: 400, bottom: 400, width: 400, height: 400, toJSON() { return {}; },
    });
    card.getBoundingClientRect = () => ({
      x: 0, y: 0, top: 0, left: 0, right: 400, bottom: 160, width: 400, height: 160, toJSON() { return {}; },
    });

    const [, y] = placeEChartsAxisTooltip(
      [20, 40],
      { contentSize: [180, 640], viewSize: [400, 400] },
      tooltip,
      { x: 40, y: 10 },
    );
    const hard = 160 - y - ECHARTS_AXIS_TOOLTIP_EDGE_PX;
    const cap = resolveScrollableTooltipMaxHeight(hard, 160);

    tooltip.style.cssText = 'position:absolute;display:block;white-space:nowrap;';
    expect(tooltip.classList.contains(ECHARTS_AXIS_TOOLTIP_CLASS)).toBe(true);
    expect(chart.style.getPropertyValue('--echarts-axis-tooltip-max-height')).toBe(`${cap}px`);

    placeEChartsAxisTooltip(
      [180, 40],
      { contentSize: [180, 640], viewSize: [400, 400] },
      tooltip,
      { x: 40, y: 10 },
    );

    expect(y).toBe(10);
    expect(tooltip.style.height).toBe('');
    expect(tooltip.style.maxHeight).toBe(`${cap}px`);
    expect(chart.style.getPropertyValue('--echarts-axis-tooltip-max-height')).toBe(`${cap}px`);
    expect(tooltip.classList.contains(ECHARTS_AXIS_TOOLTIP_CLASS)).toBe(true);
    expect(body.getAttribute(ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR)).toBe('scroll');
    expect(tooltip.hasAttribute(ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR)).toBe(false);
    card.remove();
  });

  it('lets ECharts hide the tooltip after the pointer leaves the chart', () => {
    const tooltip = document.createElement('div');
    const body = document.createElement('div');
    body.setAttribute(ECHARTS_AXIS_TOOLTIP_BODY_ATTR, '');
    tooltip.append(body);
    document.body.append(tooltip);

    applyScrollableEChartsTooltip(tooltip, 400);
    expect(tooltip.style.display).toBe('flex');

    tooltip.style.display = 'none';
    expect(getComputedStyle(tooltip).display).toBe('none');
    tooltip.remove();
  });

  it('forwards wheel from the chart canvas to the tooltip without moving onto it', () => {
    const root = document.createElement('div');
    const canvas = document.createElement('canvas');
    const tooltip = overflowingTooltip();
    root.append(canvas, tooltip);
    document.body.append(root);

    const unbind = bindChartTooltipWheelScroll(root);
    const event = new WheelEvent('wheel', { deltaY: 80, bubbles: true, cancelable: true });
    canvas.dispatchEvent(event);

    expect(tooltip.scrollTop).toBe(80);
    expect(event.defaultPrevented).toBe(true);
    unbind();
    root.remove();
  });

  it('does not double-scroll when the pointer is already over the tooltip', () => {
    const root = document.createElement('div');
    const tooltip = overflowingTooltip();
    root.append(tooltip);

    expect(shouldForwardWheelToEChartsTooltip({ target: tooltip }, root)).toBeNull();
    expect(shouldForwardWheelToEChartsTooltip({ target: document.createElement('canvas') }, root)).toBe(tooltip);
  });
});

describe('axis tooltip series focus', () => {
  it('keeps a fully visible row in place and scrolls just enough to reveal the rest', () => {
    expect(scrollDeltaToRevealRow(100, 80, 110, 20)).toBe(0);
    expect(scrollDeltaToRevealRow(100, 80, 90, 20)).toBe(-10);
    expect(scrollDeltaToRevealRow(100, 80, 40, 20)).toBe(-60);
    expect(scrollDeltaToRevealRow(100, 80, 170, 20)).toBe(10);
    expect(scrollDeltaToRevealRow(100, 80, 200, 20)).toBe(40);
  });

  it('highlights only the pointed series and does not scroll while the pointer is in the tooltip', () => {
    expect(axisTooltipSeriesColorStyle('#3366aa')).toBe('--axis-tooltip-series:#3366aa;');
    expect(axisTooltipSeriesColorStyle('red;background:url(x)')).toBe('');

    const chart = document.createElement('div');
    const tooltip = document.createElement('div');
    tooltip.className = ECHARTS_AXIS_TOOLTIP_CLASS;
    const body = document.createElement('div');
    body.setAttribute(ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR, 'scroll');
    const cpu = document.createElement('div');
    cpu.setAttribute(ECHARTS_AXIS_TOOLTIP_SERIES_ATTR, '0');
    cpu.textContent = 'cpu: 45';
    const memory = document.createElement('div');
    memory.setAttribute(ECHARTS_AXIS_TOOLTIP_SERIES_ATTR, '1');
    memory.textContent = 'memory: 62';
    body.append(cpu, memory);
    tooltip.append(body);
    chart.append(tooltip);
    document.body.append(chart);
    body.scrollTop = 30;

    paintAxisTooltipSeriesFocus(tooltip, 1, false);

    expect(memory.classList.contains(ECHARTS_AXIS_TOOLTIP_ACTIVE_CLASS)).toBe(true);
    expect(cpu.classList.contains(ECHARTS_AXIS_TOOLTIP_ACTIVE_CLASS)).toBe(false);
    expect(body.scrollTop).toBe(30);
    chart.remove();
  });

  it('keeps the highlight when the pointer moves from one series to another', async () => {
    const chartDom = document.createElement('div');
    const tooltip = document.createElement('div');
    tooltip.className = ECHARTS_AXIS_TOOLTIP_CLASS;
    const row = document.createElement('div');
    row.setAttribute(ECHARTS_AXIS_TOOLTIP_SERIES_ATTR, '2');
    tooltip.append(row);
    chartDom.append(tooltip);
    document.body.append(chartDom);

    const handlers = new Map<string, (params: { componentType?: string; seriesIndex?: number }) => void>();
    const chart = {
      getDom: () => chartDom,
      on: (event: string, handler: (params: { componentType?: string; seriesIndex?: number }) => void) => {
        handlers.set(event, handler);
      },
      off: (event: string) => {
        handlers.delete(event);
      },
    };
    const unbind = bindAxisTooltipSeriesFocus(chart);
    handlers.get('mouseout')?.({ componentType: 'series', seriesIndex: 1 });
    handlers.get('mouseover')?.({ componentType: 'series', seriesIndex: 2 });
    await Promise.resolve();

    expect(row.classList.contains(ECHARTS_AXIS_TOOLTIP_ACTIVE_CLASS)).toBe(true);
    expect(chartDom.getAttribute('data-axis-tooltip-focus')).toBe('2');
    unbind();
    chartDom.remove();
  });

  it('scrolls a fully hidden row into view and leaves the list alone after the pointer enters the tooltip', async () => {
    const chartDom = document.createElement('div');
    const tooltip = document.createElement('div');
    tooltip.className = ECHARTS_AXIS_TOOLTIP_CLASS;
    const body = document.createElement('div');
    body.setAttribute(ECHARTS_AXIS_TOOLTIP_SCROLL_ATTR, 'scroll');
    const row = document.createElement('div');
    row.setAttribute(ECHARTS_AXIS_TOOLTIP_SERIES_ATTR, '4');
    body.append(row);
    tooltip.append(body);
    chartDom.append(tooltip);
    document.body.append(chartDom);
    body.getBoundingClientRect = () => ({
      x: 0, y: 0, top: 0, left: 0, right: 120, bottom: 40, width: 120, height: 40, toJSON() { return {}; },
    });
    row.getBoundingClientRect = () => ({
      x: 0, y: 80, top: 80, left: 0, right: 120, bottom: 96, width: 120, height: 16, toJSON() { return {}; },
    });

    paintAxisTooltipSeriesFocus(tooltip, 4, true);
    expect(body.scrollTop).toBe(56);

    const handlers = new Map<string, (params: { componentType?: string; seriesIndex?: number }) => void>();
    const unbind = bindAxisTooltipSeriesFocus({
      getDom: () => chartDom,
      on: (event, handler) => { handlers.set(event, handler); },
      off: (event) => { handlers.delete(event); },
    });
    tooltip.matches = () => true;
    body.scrollTop = 12;
    handlers.get('mouseout')?.({ componentType: 'series', seriesIndex: 4 });
    await Promise.resolve();

    expect(row.classList.contains(ECHARTS_AXIS_TOOLTIP_ACTIVE_CLASS)).toBe(true);
    expect(body.scrollTop).toBe(12);
    unbind();
    chartDom.remove();
  });
});
