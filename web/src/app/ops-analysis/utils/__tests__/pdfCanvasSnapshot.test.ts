import { toCanvas } from 'html-to-image';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { exportDashboardToPdf } from '@/app/ops-analysis/utils/exportPdf';

vi.mock('html-to-image', () => ({ getFontEmbedCSS: vi.fn(), toCanvas: vi.fn() }));
vi.mock('jspdf', () => ({
  default: class {
    addImage = vi.fn();
    save = vi.fn();
  },
}));

describe('PDF chart snapshots', () => {
  const pixels = new WeakMap<HTMLCanvasElement, string>();
  let renderedChart: HTMLCanvasElement | HTMLImageElement;
  let renderedTitle: string;

  beforeEach(() => {
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => callback(0));
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockImplementation(function () {
      return {
        drawImage: (source: HTMLCanvasElement) => pixels.set(this, pixels.get(source)),
      } as unknown as CanvasRenderingContext2D;
    });
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(function (callback, type) {
      const bytes = pixels.get(this) ?? 'page';
      queueMicrotask(() => callback(new Blob([bytes], { type: type ?? 'image/png' })));
    });
    vi.mocked(toCanvas).mockImplementation(async (stage) => {
      const chart = stage.querySelector<HTMLCanvasElement | HTMLImageElement>('canvas:not([width="0"]), img');
      renderedChart = chart;
      renderedTitle = stage.querySelector('span')?.textContent;
      return document.createElement('canvas');
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    vi.clearAllMocks();
    document.body.replaceChildren();
  });

  it.each([true, false])('keeps the same title and pixels when a chart updates (marked=%s)', async (marked) => {
    const root = document.createElement('div');
    root.getBoundingClientRect = () => new DOMRect(0, 0, 1000, 400);
    root.innerHTML = '<div>first</div><div><span>old</span><canvas style="width: 150px; height: 75px; background: lime"></canvas></div>';
    if (marked) {
      Array.from(root.children).forEach((node, index) => {
        node.setAttribute('data-pdf-export-block', 'true');
        node.getBoundingClientRect = () => new DOMRect(0, index * 200, 1000, 180);
      });
    }
    document.body.appendChild(root);
    const canvas = root.querySelector('canvas');
    pixels.set(canvas, 'blue');
    await exportDashboardToPdf(root, 'chart', {
      onProgress: ({ current, total }) => {
        if (current !== total) return;
        root.querySelector('span').textContent = 'new';
        pixels.set(canvas, 'red');
      },
    });

    expect(renderedTitle).toBe('old');
    const color = renderedChart instanceof HTMLCanvasElement
      ? pixels.get(renderedChart)
      : atob(renderedChart.src.split(',')[1]);
    expect(color).toBe('blue');
    expect(renderedChart.style.width).toBe('150px');
    expect(renderedChart.style.height).toBe('75px');
    expect(getComputedStyle(renderedChart).backgroundColor).toBe('rgb(0, 255, 0)');
    expect(pixels.get(canvas)).toBe('red');
  });

  it('preserves the displayed dimensions and background of a CSS-sized chart', async () => {
    const style = document.createElement('style');
    style.textContent = 'canvas.chart { width: 100px; height: 50px; background: lime; }';
    const root = document.createElement('div');
    root.getBoundingClientRect = () => new DOMRect(0, 0, 1000, 400);
    root.innerHTML = '<canvas width="200" height="100" class="chart"></canvas>';
    document.body.append(style, root);
    await exportDashboardToPdf(root);
    expect(renderedChart.style.width).toBe('100px');
    expect(renderedChart.style.height).toBe('50px');
    expect(getComputedStyle(renderedChart).backgroundColor).toBe('rgb(0, 255, 0)');
  });

  it('ignores zero-sized layers and captures the remaining chart without toBlob support', async () => {
    const root = document.createElement('div');
    root.getBoundingClientRect = () => new DOMRect(0, 0, 1000, 400);
    root.innerHTML = '<canvas width="0"></canvas><canvas></canvas>';
    document.body.appendChild(root);
    const [empty, chart] = root.querySelectorAll('canvas');
    empty.toBlob = vi.fn();
    chart.toBlob = undefined;
    chart.toDataURL = () => 'data:image/png;base64,Ymx1ZQ==';
    await exportDashboardToPdf(root);
    expect(empty.toBlob).not.toHaveBeenCalled();
    expect((renderedChart as HTMLImageElement).src).toBe('data:image/png;base64,Ymx1ZQ==');
  });

  it('discards the export when the snapshot could not be encoded', async () => {
    const root = document.createElement('div');
    root.getBoundingClientRect = () => new DOMRect(0, 0, 1000, 400);
    const canvas = document.createElement('canvas');
    canvas.toBlob = (callback) => callback(null);
    root.appendChild(canvas);
    document.body.appendChild(root);
    await expect(exportDashboardToPdf(root)).rejects.toThrow('canvas snapshot failed');
    expect(toCanvas).not.toHaveBeenCalled();
    expect(Array.from(document.body.children)).toEqual([root]);
  });
});
