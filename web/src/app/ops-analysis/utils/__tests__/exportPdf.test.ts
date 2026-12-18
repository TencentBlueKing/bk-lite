import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getFontEmbedCSS, toCanvas } from 'html-to-image';

import { exportDashboardToPdf } from '@/app/ops-analysis/utils/exportPdf';

const pdfMocks = vi.hoisted(() => {
  const instances: Array<{
    addPage: ReturnType<typeof vi.fn>;
    addImage: ReturnType<typeof vi.fn>;
    save: ReturnType<typeof vi.fn>;
  }> = [];
  return { instances };
});

vi.mock('jspdf', () => ({
  default: class MockJsPDF {
    addPage = vi.fn();

    addImage = vi.fn();

    save = vi.fn();

    constructor() {
      pdfMocks.instances.push(this);
    }
  },
}));

vi.mock('html-to-image', () => ({
  toCanvas: vi.fn(),
  getFontEmbedCSS: vi.fn(),
}));

const mockRect = (
  element: HTMLElement,
  rect: { left: number; top: number; width: number; height: number },
) => {
  element.getBoundingClientRect = () =>
    ({
      left: rect.left,
      top: rect.top,
      right: rect.left + rect.width,
      bottom: rect.top + rect.height,
      width: rect.width,
      height: rect.height,
      x: rect.left,
      y: rect.top,
      toJSON: () => ({}),
    }) as DOMRect;
};

const createMarkedBlock = (
  documentRoot: Document,
  rect: { left: number; top: number; width: number; height: number },
  attributes: Record<string, string> = {},
) => {
  const element = documentRoot.createElement('div');
  element.dataset.pdfExportBlock = 'true';
  Object.entries(attributes).forEach(([name, value]) => {
    element.setAttribute(name, value);
  });
  mockRect(element, rect);
  return element;
};

describe('exportDashboardToPdf', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    pdfMocks.instances.length = 0;
    document.body.innerHTML = '';
    vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => {
      callback(0);
      return 1;
    });
    vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue({
      drawImage: vi.fn(),
    } as unknown as CanvasRenderingContext2D);
    vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(
      function toBlob(callback, type) {
        callback(new Blob(['jpeg'], { type: type ?? 'image/jpeg' }));
      },
    );
    vi.spyOn(FileReader.prototype, 'readAsDataURL').mockImplementation(
      function readAsDataURL() {
        Object.defineProperty(this, 'result', {
          configurable: true,
          value: 'data:image/jpeg;base64,AAA',
        });
        const onload = this.onload;
        if (typeof onload === 'function') {
          onload.call(this, new ProgressEvent('load'));
        }
      },
    );
    vi.mocked(getFontEmbedCSS).mockResolvedValue('@font-face {}');
    vi.mocked(toCanvas).mockImplementation(async (_node, options) => {
      const canvas = document.createElement('canvas');
      canvas.width = Math.round((options?.width ?? 100) * (options?.pixelRatio ?? 1));
      canvas.height = Math.round((options?.height ?? 100) * (options?.pixelRatio ?? 1));
      return canvas;
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
    document.body.innerHTML = '';
  });

  it('renders marked blocks separately and reports progress', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    const first = createMarkedBlock(document, {
      left: 0,
      top: 0,
      width: 1000,
      height: 300,
    });
    const second = createMarkedBlock(document, {
      left: 0,
      top: 320,
      width: 1000,
      height: 300,
    });
    first.appendChild(document.createElement('canvas'));
    root.append(first, second);
    document.body.appendChild(root);

    const onProgress = vi.fn();
    await exportDashboardToPdf(root, 'dashboard', { onProgress });

    expect(toCanvas).toHaveBeenCalledTimes(2);
    expect(toCanvas).toHaveBeenNthCalledWith(
      1,
      expect.any(HTMLElement),
      expect.objectContaining({
        width: 1000,
        height: 300,
        pixelRatio: 2,
        backgroundColor: '#f5f5f5',
        skipAutoScale: true,
        fontEmbedCSS: '@font-face {}',
      }),
    );
    expect(getFontEmbedCSS).toHaveBeenCalledTimes(1);
    expect(onProgress.mock.calls).toEqual([
      [{ current: 1, total: 2 }],
      [{ current: 2, total: 2 }],
    ]);
    expect(pdfMocks.instances).toHaveLength(1);
    const pdf = pdfMocks.instances[0];
    expect(pdf.addImage).toHaveBeenCalledWith(
      'data:image/jpeg;base64,AAA',
      'JPEG',
      expect.any(Number),
      expect.any(Number),
      expect.any(Number),
      expect.any(Number),
    );
    expect(pdf.save).toHaveBeenCalledWith('dashboard.pdf');
    expect(Array.from(document.body.children)).toEqual([root]);
  });

  it('keeps the filter before scrolled cards without scrolling the live page', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 20, top: 50, width: 1000, height: 510 });
    const filter = createMarkedBlock(document, { left: 20, top: 50, width: 1000, height: 60 });
    const panel = document.createElement('div');
    panel.dataset.exportExpand = 'true';
    panel.scrollTop = 650;
    panel.scrollLeft = 40;
    const cards = [0, 1, 2].map((index) => createMarkedBlock(document, {
      left: 0, top: -540 + index * 420, width: 960, height: 420,
    }));
    panel.append(...cards);
    root.append(filter, panel);
    document.body.appendChild(root);

    await exportDashboardToPdf(root);

    expect(vi.mocked(toCanvas).mock.calls.map(([, options]) => options?.height))
      .toEqual([60, 420, 420, 420]);
    const images = pdfMocks.instances[0].addImage.mock.calls;
    expect(images[1][2]).toBeCloseTo(15.54);
    expect(images[1][3]).toBeCloseTo(26.62);
    expect([panel.scrollLeft, panel.scrollTop]).toEqual([40, 650]);
  });

  it('groups side-by-side blocks into one band and preserves grid variables', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    const grid = document.createElement('div');
    grid.className = 'grid-stack';
    grid.style.setProperty('--gs-column-width', '8.3333%');
    grid.style.setProperty('--gs-item-margin-top', '4px');
    mockRect(grid, { left: 0, top: 0, width: 1000, height: 300 });
    const left = createMarkedBlock(
      document,
      { left: 0, top: 0, width: 500, height: 300 },
      { 'data-node-kind': 'widget' },
    );
    left.className = 'grid-stack-item';
    const right = createMarkedBlock(
      document,
      { left: 500, top: 0, width: 500, height: 300 },
      { 'data-node-kind': 'widget' },
    );
    right.className = 'grid-stack-item';
    grid.append(left, right);
    root.appendChild(grid);
    document.body.appendChild(root);

    await exportDashboardToPdf(root, 'row');

    expect(toCanvas).toHaveBeenCalledTimes(1);
    const [wrapper] = vi.mocked(toCanvas).mock.calls[0];
    expect((wrapper as HTMLElement).classList.contains('grid-stack')).toBe(true);
    expect((wrapper as HTMLElement).style.getPropertyValue('--gs-column-width')).toBe(
      '8.3333%',
    );
    expect((wrapper as HTMLElement).style.getPropertyValue('--gs-item-margin-top')).toBe(
      '4px',
    );
    expect(wrapper.querySelectorAll('.grid-stack-item')).toHaveLength(2);
  });

  it.each([
    { name: 'staggered cards', rightTop: 200, rightHeight: 400, cut: 600, total: 1000 },
    { name: 'top-aligned cards', rightTop: 0, rightHeight: 600, cut: 600, total: 1000 },
    { name: 'an oversized neighbor', rightTop: 0, rightHeight: 1000, cut: 400, total: 1000 },
  ])('keeps both 400px cards intact alongside $name', async ({ rightTop, rightHeight, cut, total }) => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    const first = createMarkedBlock(document, { left: 0, top: 0, width: 500, height: 400 });
    const right = createMarkedBlock(document, { left: 500, top: rightTop, width: 500, height: rightHeight });
    const last = createMarkedBlock(document, { left: 0, top: 400, width: 500, height: 400 });
    root.append(first, right, last);
    document.body.appendChild(root);

    await exportDashboardToPdf(root);

    const [stage, options] = vi.mocked(toCanvas).mock.calls[0];
    expect(options.height).toBe(total);
    expect((stage.lastElementChild as HTMLElement).style.top).toBe(`${cut}px`);
    expect(last.style.top).toBe('');
    const images = pdfMocks.instances[0].addImage.mock.calls;
    expect(images).toHaveLength(2);
    expect(images[0][5]).toBeCloseTo(cut * 0.277);
    expect(images[1][5]).toBeCloseTo((total - cut) * 0.277);
  });

  it('moves overlapping rows inside a scrolled group and expands only its cloned grid', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 450 });
    const panel = document.createElement('div');
    panel.dataset.exportExpand = 'true';
    panel.scrollTop = 300;
    const group = createMarkedBlock(document, { left: 0, top: -300, width: 1000, height: 850 },
      { 'data-node-kind': 'group' });
    const subgrid = document.createElement('div');
    subgrid.dataset.subgridRoot = 'group';
    mockRect(subgrid, { left: 0, top: -250, width: 1000, height: 800 });
    for (const [left, top, height] of [[0, -250, 400], [500, -250, 600], [0, 150, 400]]) {
      const widget = document.createElement('div');
      widget.dataset.nodeKind = 'widget';
      mockRect(widget, { left, top, width: 500, height });
      subgrid.appendChild(widget);
    }
    group.appendChild(subgrid);
    panel.appendChild(group);
    root.appendChild(panel);
    document.body.appendChild(root);

    await exportDashboardToPdf(root);

    const [stage, options] = vi.mocked(toCanvas).mock.calls[0];
    const grid = stage.querySelector<HTMLElement>('[data-subgrid-root]');
    expect(options.height).toBe(1050);
    expect(grid.style.height).toBe('1000px');
    expect((grid.lastElementChild as HTMLElement).style.top).toBe('600px');
    expect(subgrid.style.height).toBe('');
    const images = pdfMocks.instances[0].addImage.mock.calls;
    expect(images[0][5]).toBeCloseTo(650 * 0.277);
    expect(images[1][5]).toBeCloseTo(400 * 0.277);
  });

  it.each([
    { name: 'trailing padding', height: 690, widgetHeight: 630, following: false, pages: 1 },
    { name: 'padding before another block', height: 690, widgetHeight: 630, following: true, pages: 2 },
    { name: 'padding after two pages', height: 1380, widgetHeight: 1320, following: false, pages: 2 },
    { name: 'a real 4px overflow', height: 1380, widgetHeight: 1328, following: false, pages: 3 },
  ])('keeps the expected page count for $name', async ({ height, widgetHeight, following, pages }) => {
    const root = document.createElement('div');
    const rect = { left: 0, top: 0, width: 1000, height };
    mockRect(root, rect);
    const group = createMarkedBlock(document, rect, { 'data-node-kind': 'group' });
    const header = document.createElement('div');
    header.dataset.groupHeaderHost = 'g';
    mockRect(header, { ...rect, height: 48 });
    const widget = document.createElement('div');
    widget.dataset.nodeKind = 'widget';
    mockRect(widget, { ...rect, top: 48, height: widgetHeight });
    group.append(header, widget);
    root.appendChild(group);
    if (following) {
      root.appendChild(createMarkedBlock(document, { ...rect, top: height, height: 685 }));
    }
    document.body.appendChild(root);

    await exportDashboardToPdf(root);

    const pdf = pdfMocks.instances[0];
    expect(pdf.addPage).toHaveBeenCalledTimes(pages - 1);
    expect(pdf.addImage).toHaveBeenCalledTimes(pages);
    const groupImages = pdf.addImage.mock.calls.slice(0, following ? 1 : pages);
    const renderedMm = groupImages.reduce((sum, image) => sum + image[5], 0);
    expect(renderedMm).toBeGreaterThanOrEqual((48 + widgetHeight) * 0.277);
  });

  it('splits a tall block across pages with sliced canvases', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    const block = createMarkedBlock(
      document,
      { left: 0, top: 0, width: 1000, height: 2000 },
      { 'data-node-kind': 'group' },
    );
    block.className = 'grid-stack-item';
    const grid = document.createElement('div');
    grid.className = 'grid-stack';
    mockRect(grid, { left: 0, top: 0, width: 1000, height: 2000 });
    grid.appendChild(block);
    root.appendChild(grid);
    document.body.appendChild(root);

    await exportDashboardToPdf(root, 'tall');

    expect(toCanvas).toHaveBeenCalledTimes(1);
    expect(toCanvas).toHaveBeenCalledWith(
      expect.any(HTMLElement),
      expect.objectContaining({
        width: 1000,
        height: 2000,
        pixelRatio: 2,
      }),
    );
    const pdf = pdfMocks.instances[0];
    expect(pdf.addPage).toHaveBeenCalledTimes(2);
    expect(pdf.addImage).toHaveBeenCalledTimes(3);
    expect(pdf.save).toHaveBeenCalledWith('tall.pdf');
  });

  it('hides export-hidden elements inside cloned blocks', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    const block = createMarkedBlock(document, {
      left: 0,
      top: 0,
      width: 1000,
      height: 300,
    });
    const hidden = document.createElement('div');
    hidden.dataset.exportHidden = 'true';
    block.appendChild(hidden);
    root.appendChild(block);
    document.body.appendChild(root);

    await exportDashboardToPdf(root, 'hidden');

    const [wrapper] = vi.mocked(toCanvas).mock.calls[0];
    const clonedHidden = (wrapper as HTMLElement).querySelector<HTMLElement>(
      '[data-export-hidden="true"]',
    );
    expect(clonedHidden?.style.display).toBe('none');
  });

  it('removes staging DOM when staging throws midway', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    const block = createMarkedBlock(document, {
      left: 0,
      top: 0,
      width: 1000,
      height: 300,
    });
    root.appendChild(block);
    document.body.appendChild(root);

    vi.spyOn(HTMLElement.prototype, 'cloneNode').mockImplementation(() => {
      throw new Error('clone failed');
    });

    await expect(exportDashboardToPdf(root, 'boom')).rejects.toThrow('clone failed');
    expect(Array.from(document.body.children)).toEqual([root]);
  });

  it('mounts staging under the export root parent to keep ancestor context', async () => {
    const ancestor = document.createElement('div');
    ancestor.className = 'theme-scope';
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    const block = createMarkedBlock(document, {
      left: 0,
      top: 0,
      width: 1000,
      height: 300,
    });
    root.appendChild(block);
    ancestor.appendChild(root);
    document.body.appendChild(ancestor);

    let parentClass = '';
    vi.mocked(toCanvas).mockImplementation(async (_node, options) => {
      let current = (_node as HTMLElement).parentElement;
      while (current && current !== document.body) {
        if (current.className === 'theme-scope') {
          parentClass = String(current.className);
          break;
        }
        current = current.parentElement;
      }
      const canvas = document.createElement('canvas');
      canvas.width = Math.round((options?.width ?? 100) * (options?.pixelRatio ?? 1));
      canvas.height = Math.round((options?.height ?? 100) * (options?.pixelRatio ?? 1));
      return canvas;
    });

    await exportDashboardToPdf(root, 'context');

    expect(parentClass).toBe('theme-scope');
    expect(ancestor.children).toHaveLength(1);
  });

  it('copies css variables and inherited text context from the export root to staging', async () => {
    const root = document.createElement('div');
    root.style.setProperty('--color-bg-2', '#123456');
    root.style.setProperty('--widget-gap', '8px');
    root.style.color = 'rgb(10, 20, 30)';
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    root.appendChild(createMarkedBlock(document, {
      left: 0,
      top: 0,
      width: 1000,
      height: 300,
    }));
    document.body.appendChild(root);

    let stageHost: HTMLElement | null = null;
    vi.mocked(toCanvas).mockImplementationOnce(async (_node, options) => {
      stageHost = (_node as HTMLElement).parentElement;
      const canvas = document.createElement('canvas');
      canvas.width = Math.round((options?.width ?? 100) * (options?.pixelRatio ?? 1));
      canvas.height = Math.round((options?.height ?? 100) * (options?.pixelRatio ?? 1));
      return canvas;
    });

    await exportDashboardToPdf(root, 'css-context');

    expect(stageHost?.style.getPropertyValue('--color-bg-2')).toBe('#123456');
    expect(stageHost?.style.getPropertyValue('--widget-gap')).toBe('8px');
    expect(stageHost?.style.color).toBe('rgb(10, 20, 30)');
  });

  it('aborts mid-export, saves nothing, and cleans up staging DOM', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    root.appendChild(createMarkedBlock(document, {
      left: 0,
      top: 0,
      width: 1000,
      height: 300,
    }));
    root.appendChild(createMarkedBlock(document, {
      left: 0,
      top: 400,
      width: 1000,
      height: 300,
    }));
    document.body.appendChild(root);

    const controller = new AbortController();
    vi.mocked(toCanvas).mockImplementationOnce(async () => {
      controller.abort();
      const canvas = document.createElement('canvas');
      canvas.width = 100;
      canvas.height = 100;
      return canvas;
    });

    await expect(
      exportDashboardToPdf(root, 'mid-cancel', { signal: controller.signal }),
    ).rejects.toMatchObject({ name: 'PdfExportCancelledError' });
    expect(pdfMocks.instances).toHaveLength(1);
    expect(pdfMocks.instances[0].save).not.toHaveBeenCalled();
    expect(Array.from(document.body.children)).toEqual([root]);
  });

  it('stops before staging when the export signal is already aborted', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    document.body.appendChild(root);
    const controller = new AbortController();
    controller.abort();

    await expect(
      exportDashboardToPdf(root, 'cancelled', { signal: controller.signal }),
    ).rejects.toMatchObject({ name: 'PdfExportCancelledError' });
    expect(Array.from(document.body.children)).toEqual([root]);
  });

  it('falls back to whole-root capture when no marked blocks exist', async () => {
    const root = document.createElement('div');
    mockRect(root, { left: 0, top: 0, width: 1000, height: 800 });
    root.textContent = 'legacy page';
    document.body.appendChild(root);

    await exportDashboardToPdf(root, 'legacy');

    expect(toCanvas).toHaveBeenCalledTimes(1);
    const [wrapper, options] = vi.mocked(toCanvas).mock.calls[0];
    expect((wrapper as HTMLElement).textContent).toContain('legacy page');
    expect(options).toMatchObject({
      width: 1000,
      backgroundColor: '#f5f5f5',
      skipAutoScale: true,
    });
  });
});
