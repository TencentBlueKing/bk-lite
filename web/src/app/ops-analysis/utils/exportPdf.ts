import { getFontEmbedCSS, toCanvas } from 'html-to-image';
import jsPDF from 'jspdf';

import {
  PDF_EXPORT_IMAGE_QUALITY,
  layoutPdfRows,
  planPdfExportPages,
  resolvePdfExportPixelRatio,
  type PdfExportBlockMetrics,
  type PdfExportPlacement,
} from './pdfExportLayout';
import { PdfExportCancelledError } from './pdfExportReadiness';

const PDF_EXPORT_BLOCK_SELECTOR = '[data-pdf-export-block="true"]';
const EXPORT_BACKGROUND = '#f5f5f5';
const BAND_OVERLAP_EPSILON = 0.5;
const FULL_BLOCK_EPSILON = 0.01;

const GRID_CSS_VARIABLES = [
  '--gs-column-width',
  '--gs-cell-height',
  '--gs-item-margin-top',
  '--gs-item-margin-right',
  '--gs-item-margin-bottom',
  '--gs-item-margin-left',
] as const;

export interface PdfExportProgress {
  current: number;
  total: number;
}

export interface ExportDashboardToPdfOptions {
  signal?: AbortSignal;
  onProgress?: (progress: PdfExportProgress) => void;
}

interface ElementRect {
  left: number;
  top: number;
  right: number;
  bottom: number;
  width: number;
  height: number;
}

interface BlockSourceEntry {
  element: HTMLElement;
  rect: ElementRect;
}

interface BlockBand {
  blocks: BlockSourceEntry[];
  top: number;
  bottom: number;
  left: number;
  right: number;
}

interface CanvasSnapshot {
  target: HTMLCanvasElement;
  pixels: Promise<Blob | null | Error> | string;
}

interface StagedBlock extends PdfExportBlockMetrics {
  stageElement: HTMLElement;
  canvasSnapshots: CanvasSnapshot[];
}

interface StagedExport {
  stageHost: HTMLElement;
  rootWidthCss: number;
  blocks: StagedBlock[];
}

const waitForNextPaint = () =>
  new Promise<void>((resolve) => {
    requestAnimationFrame(() => {
      requestAnimationFrame(() => resolve());
    });
  });

const throwIfCancelled = (signal?: AbortSignal) => {
  if (signal?.aborted) {
    throw new PdfExportCancelledError();
  }
};

const ROOT_INHERITED_STYLE_PROPERTIES = [
  'color',
  'font-family',
  'font-size',
  'font-weight',
  'font-style',
  'line-height',
  'letter-spacing',
  'direction',
] as const;

const copyRootCssContext = (root: HTMLElement, stageHost: HTMLElement) => {
  const inlineStyle = root.style;
  for (let index = 0; index < inlineStyle.length; index += 1) {
    const name = inlineStyle.item(index);
    if (!name.startsWith('--')) continue;
    stageHost.style.setProperty(name, inlineStyle.getPropertyValue(name));
  }
  const computedStyle = window.getComputedStyle(root);
  for (let index = 0; index < computedStyle.length; index += 1) {
    const name = computedStyle.item(index);
    if (!name.startsWith('--')) continue;
    const value = computedStyle.getPropertyValue(name);
    if (value) {
      stageHost.style.setProperty(name, value);
    }
  }
  ROOT_INHERITED_STYLE_PROPERTIES.forEach((name) => {
    const value = computedStyle.getPropertyValue(name);
    if (value) {
      stageHost.style.setProperty(name, value);
    }
  });
};

const mountStageHost = (root: HTMLElement, stageHost: HTMLElement) => {
  copyRootCssContext(root, stageHost);
  const parent = root.parentElement;
  if (parent && parent !== document.body) {
    parent.appendChild(stageHost);
    return;
  }
  document.body.appendChild(stageHost);
};

const readRect = (element: HTMLElement, root: HTMLElement): ElementRect => {
  const rect = element.getBoundingClientRect();
  // 筛选栏位于画布外。只还原导出时展开的容器，保留表格内部的滚动语义。
  let x = 0;
  let y = 0;
  for (let node = element.parentElement; node && node !== root; node = node.parentElement) {
    if (node.dataset.exportExpand === 'true') {
      x += node.scrollLeft;
      y += node.scrollTop;
    }
  }
  return {
    left: rect.left + x,
    top: rect.top + y,
    right: rect.right + x,
    bottom: rect.bottom + y,
    width: rect.width,
    height: rect.height,
  };
};

const syncFormState = (sourceRoot: HTMLElement, targetRoot: HTMLElement) => {
  const sourceFields = Array.from(
    sourceRoot.querySelectorAll('input, textarea, select'),
  ) as Array<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>;
  const targetFields = Array.from(
    targetRoot.querySelectorAll('input, textarea, select'),
  ) as Array<HTMLInputElement | HTMLTextAreaElement | HTMLSelectElement>;

  sourceFields.forEach((sourceField, index) => {
    const targetField = targetFields[index];
    if (!targetField) return;

    if (sourceField instanceof HTMLInputElement && targetField instanceof HTMLInputElement) {
      if (sourceField.type === 'checkbox' || sourceField.type === 'radio') {
        targetField.checked = sourceField.checked;
      } else {
        targetField.value = sourceField.value;
      }
      return;
    }

    if (sourceField instanceof HTMLTextAreaElement && targetField instanceof HTMLTextAreaElement) {
      targetField.value = sourceField.value;
      return;
    }

    if (sourceField instanceof HTMLSelectElement && targetField instanceof HTMLSelectElement) {
      targetField.value = sourceField.value;
      targetField.selectedIndex = sourceField.selectedIndex;
    }
  });
};

const captureCanvases = (source: HTMLElement, clone: HTMLElement): CanvasSnapshot[] => {
  const targets = clone.querySelectorAll('canvas');
  const snapshots: CanvasSnapshot[] = [];
  source.querySelectorAll('canvas').forEach((canvas, index) => {
    if (!canvas.width || !canvas.height) return;
    // toBlob 在调用时固定像素。取消导出时，尚未轮到的块也不能留下未处理的拒绝。
    const pixels = typeof canvas.toBlob === 'function'
      ? new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'))
        .catch((error: Error) => error)
      : canvas.toDataURL('image/png');
    snapshots.push({ target: targets[index], pixels });
  });
  return snapshots;
};

const blobToDataUrl = (blob: Blob): Promise<string> =>
  new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      if (typeof reader.result === 'string') {
        resolve(reader.result);
      } else {
        reject(new Error('PDF export image encoding failed'));
      }
    };
    reader.onerror = () => reject(reader.error ?? new Error('PDF export image encoding failed'));
    reader.readAsDataURL(blob);
  });

const embedCanvasSnapshot = async ({ target, pixels }: CanvasSnapshot) => {
  const image = new Image(target.width, target.height);
  const style = window.getComputedStyle(target);
  image.className = target.className;
  image.style.cssText = target.style.cssText;
  image.style.width = style.width;
  image.style.height = style.height;
  image.style.background = style.background;

  const data = await pixels;
  if (data instanceof Error) throw data;
  if (!data || data === 'data:,') throw new Error('PDF export canvas snapshot failed');
  image.src = typeof data === 'string' ? data : await blobToDataUrl(data);
  target.replaceWith(image);
};

const prepareExportVisibility = (root: HTMLElement) => {
  const expandElements = Array.from(
    root.querySelectorAll('[data-export-expand="true"]'),
  ) as HTMLElement[];
  const hiddenElements = Array.from(
    root.querySelectorAll('[data-export-hidden="true"]'),
  ) as HTMLElement[];

  expandElements.forEach((expandElement) => {
    expandElement.style.overflow = 'visible';
    expandElement.style.height = 'auto';
    expandElement.style.maxHeight = 'none';
    expandElement.style.minHeight = 'fit-content';
    expandElement.style.flex = 'none';
  });

  hiddenElements.forEach((hiddenElement) => {
    hiddenElement.style.display = 'none';
  });
};

const prepareFallbackRootClone = (cloneRoot: HTMLElement) => {
  cloneRoot.style.overflow = 'visible';
  cloneRoot.style.height = 'auto';
  cloneRoot.style.maxHeight = 'none';
  cloneRoot.style.minHeight = 'fit-content';
  cloneRoot.style.flex = 'none';
  prepareExportVisibility(cloneRoot);
};

const collectMarkedBlocks = (root: HTMLElement): BlockSourceEntry[] => {
  const sources: BlockSourceEntry[] = [];
  root.querySelectorAll<HTMLElement>(PDF_EXPORT_BLOCK_SELECTOR).forEach((element) => {
    const parentBlock = element.parentElement?.closest(PDF_EXPORT_BLOCK_SELECTOR);
    if (parentBlock && root.contains(parentBlock)) return;
    const rect = readRect(element, root);
    if (rect.width > 0 && rect.height > 0) sources.push({ element, rect });
  });
  return sources;
};

const groupSourcesIntoBands = (sources: BlockSourceEntry[]): BlockBand[] => {
  const sorted = [...sources].sort(
    (left, right) => left.rect.top - right.rect.top || left.rect.left - right.rect.left,
  );
  const bands: BlockBand[] = [];

  sorted.forEach((source) => {
    const current = bands[bands.length - 1];
    if (current && source.rect.top < current.bottom - BAND_OVERLAP_EPSILON) {
      current.blocks.push(source);
      current.top = Math.min(current.top, source.rect.top);
      current.bottom = Math.max(current.bottom, source.rect.bottom);
      current.left = Math.min(current.left, source.rect.left);
      current.right = Math.max(current.right, source.rect.right);
      return;
    }

    bands.push({
      blocks: [source],
      top: source.rect.top,
      bottom: source.rect.bottom,
      left: source.rect.left,
      right: source.rect.right,
    });
  });

  return bands;
};

const WIDGET_SELECTOR = '[data-node-kind="widget"]';
const SUBGRID_SELECTOR = '[data-subgrid-root]';

const measureBand = (band: BlockBand, root: HTMLElement, rootWidthCss: number) => {
  const blocks = band.blocks.map(({ element, rect }) => {
    const group = element.dataset.nodeKind === 'group';
    const grid = group && element.querySelector<HTMLElement>(SUBGRID_SELECTOR);
    const widgets = group
      ? Array.from(element.querySelectorAll<HTMLElement>(WIDGET_SELECTOR), (child) => readRect(child, root))
      : [];
    const header = group && element.querySelector<HTMLElement>('[data-group-header-host]');
    return {
      rect,
      widgets,
      grid: grid ? readRect(grid, root) : null,
      header: header ? readRect(header, root) : null,
    };
  });
  const items = blocks.flatMap(({ rect, widgets, header }) => {
    const visible = (header ? [header, ...widgets] : widgets)
      .filter(({ width, height }) => width > 0 && height > 0);
    return visible.length ? visible : [rect];
  });
  const { offsets, keepTogetherCss } = layoutPdfRows(
    items.map(({ top, bottom }) => ({ top: top - band.top, bottom: bottom - band.top })),
    rootWidthCss,
  );
  const offsetOf = (rect: ElementRect) => offsets.get(rect.top - band.top) ?? 0;
  const placements = blocks.map(({ rect, widgets, grid }) => {
    const offset = widgets.length ? 0 : offsetOf(rect);
    const extra = widgets.length
      ? Math.max(...widgets.map((item) => item.bottom + offsetOf(item)))
        - Math.max(...widgets.map((item) => item.bottom))
      : 0;
    return {
      top: rect.top + offset,
      height: rect.height + extra,
      gridHeight: grid && extra ? grid.height + extra : null,
      widgetTops: widgets.map((item) => offsetOf(item)
        ? item.top - (grid?.top ?? rect.top) + offsetOf(item)
        : null),
    };
  });
  const heightCss = Math.max(...placements.map(({ top, height }) => top + height)) - band.top;
  const contentBottomCss = Math.max(...items.map((item) => item.bottom + offsetOf(item))) - band.top;
  return { placements, keepTogetherCss, heightCss, contentBottomCss };
};

const copyGridCssVariables = (sourceElement: HTMLElement, targetElement: HTMLElement) => {
  const gridParent = sourceElement.parentElement?.closest<HTMLElement>('.grid-stack');
  if (!gridParent) return;

  const computedStyle = window.getComputedStyle(gridParent);
  GRID_CSS_VARIABLES.forEach((name) => {
    const value = gridParent.style.getPropertyValue(name)
      || computedStyle.getPropertyValue(name);
    if (value) {
      targetElement.style.setProperty(name, value);
    }
  });
};

const normalizeStagedBlockClone = (
  clone: HTMLElement,
  rect: ElementRect,
  band: BlockBand,
) => {
  clone.style.position = 'absolute';
  clone.style.left = `${rect.left - band.left}px`;
  clone.style.top = `${rect.top - band.top}px`;
  clone.style.right = 'auto';
  clone.style.bottom = 'auto';
  clone.style.width = `${rect.width}px`;
  clone.style.height = `${rect.height}px`;
  clone.style.margin = '0';
  clone.style.transform = 'none';
};

const buildStagedMarkedExport = async (root: HTMLElement): Promise<StagedExport | null> => {
  const sources = collectMarkedBlocks(root);
  if (sources.length === 0) {
    return null;
  }

  const rootRect = root.getBoundingClientRect();
  const bands = groupSourcesIntoBands(sources);
  const rootWidthCss = Math.max(
    rootRect.width,
    ...bands.map((band) => band.right - rootRect.left),
  );
  if (!Number.isFinite(rootWidthCss) || rootWidthCss <= 0) {
    return null;
  }

  // 在任何 DOM 写入前一次性量完安全切点，避免追加 staging 节点后触发同步回流。
  const layouts = bands.map((band) => measureBand(band, root, rootWidthCss));

  const stageHost = document.createElement('div');
  stageHost.style.position = 'fixed';
  stageHost.style.left = '-100000px';
  stageHost.style.top = '0';
  stageHost.style.zIndex = '-1';
  stageHost.style.pointerEvents = 'none';
  stageHost.style.background = EXPORT_BACKGROUND;
  stageHost.style.padding = '0';
  stageHost.style.margin = '0';

  try {
    mountStageHost(root, stageHost);

    const blocks: StagedBlock[] = [];
    bands.forEach((band, bandIndex) => {
      const widthCss = band.right - band.left;
      const { placements, heightCss, contentBottomCss, keepTogetherCss } = layouts[bandIndex];
      if (widthCss <= 0 || heightCss <= 0) {
        return;
      }

      const hasGridItems = band.blocks.some((block) =>
        block.element.classList.contains('grid-stack-item'));
      const stageElement = document.createElement('div');
      if (hasGridItems) {
        stageElement.className = 'grid-stack';
      }
      stageElement.style.position = 'relative';
      stageElement.style.width = `${widthCss}px`;
      stageElement.style.height = `${heightCss}px`;
      stageElement.style.margin = '0';
      stageElement.style.padding = '0';
      stageElement.style.overflow = 'visible';
      stageElement.style.background = 'transparent';
      if (hasGridItems) {
        copyGridCssVariables(band.blocks[0].element, stageElement);
      }

      const canvasSnapshots: CanvasSnapshot[] = [];
      band.blocks.forEach(({ element, rect }, index) => {
        const clone = element.cloneNode(true) as HTMLElement;
        prepareExportVisibility(clone);
        const { top, height, gridHeight, widgetTops } = placements[index];
        normalizeStagedBlockClone(clone, { ...rect, top, height }, band);
        if (widgetTops.length) {
          const grid = clone.querySelector<HTMLElement>(SUBGRID_SELECTOR);
          if (grid && gridHeight) grid.style.height = `${gridHeight}px`;
          clone.querySelectorAll<HTMLElement>(WIDGET_SELECTOR).forEach((child, childIndex) => {
            const childTop = widgetTops[childIndex];
            if (childTop !== null) child.style.top = `${childTop}px`;
          });
        }
        syncFormState(element, clone);
        stageElement.appendChild(clone);
        canvasSnapshots.push(...captureCanvases(element, clone));
      });
      stageHost.appendChild(stageElement);

      const previousBand = bandIndex > 0 ? bands[bandIndex - 1] : null;
      blocks.push({
        stageElement,
        widthCss,
        heightCss,
        contentBottomCss,
        xOffsetCss: Math.max(0, band.left - rootRect.left),
        gapBeforeCss: previousBand
          ? Math.max(0, band.top - previousBand.bottom)
          : 0,
        keepTogetherCss,
        canvasSnapshots,
      });
    });

    if (blocks.length === 0) {
      stageHost.remove();
      return null;
    }

    await waitForNextPaint();
    return { stageHost, rootWidthCss, blocks };
  } catch (error) {
    stageHost.remove();
    throw error;
  }
};

const buildStagedFallbackExport = async (root: HTMLElement): Promise<StagedExport> => {
  const container = document.createElement('div');
  container.style.position = 'fixed';
  container.style.left = '-100000px';
  container.style.top = '0';
  container.style.zIndex = '-1';
  container.style.pointerEvents = 'none';
  container.style.background = EXPORT_BACKGROUND;
  container.style.padding = '0';
  container.style.margin = '0';

  try {
    const widthCss = Math.max(1, Math.ceil(root.getBoundingClientRect().width));
    const clone = root.cloneNode(true) as HTMLElement;
    clone.style.width = `${widthCss}px`;
    clone.style.margin = '0';
    prepareFallbackRootClone(clone);

    container.appendChild(clone);
    mountStageHost(root, container);

    syncFormState(root, clone);
    const canvasSnapshots = captureCanvases(root, clone);
    await waitForNextPaint();

    const measuredHeight = clone.getBoundingClientRect().height || clone.scrollHeight;
    const heightCss = Math.max(1, Math.ceil(measuredHeight));

    const stageElement = document.createElement('div');
    stageElement.style.position = 'relative';
    stageElement.style.width = `${widthCss}px`;
    stageElement.style.height = `${heightCss}px`;
    stageElement.style.margin = '0';
    stageElement.style.padding = '0';
    stageElement.style.overflow = 'visible';
    stageElement.style.background = 'transparent';

    clone.style.position = 'absolute';
    clone.style.left = '0';
    clone.style.top = '0';
    clone.style.right = 'auto';
    clone.style.bottom = 'auto';
    clone.style.width = `${widthCss}px`;
    clone.style.height = `${heightCss}px`;
    clone.style.transform = 'none';

    stageElement.appendChild(clone);
    container.appendChild(stageElement);

    return {
      stageHost: container,
      rootWidthCss: widthCss,
      blocks: [
        {
          stageElement,
          widthCss,
          heightCss,
          xOffsetCss: 0,
          gapBeforeCss: 0,
          canvasSnapshots,
        },
      ],
    };
  } catch (error) {
    container.remove();
    throw error;
  }
};

const resolveFontEmbedCSS = async (stageHost: HTMLElement): Promise<string | undefined> => {
  try {
    return await getFontEmbedCSS(stageHost);
  } catch {
    return undefined;
  }
};

const renderStagedBlock = async (
  block: StagedBlock,
  fontEmbedCSS: string | undefined,
): Promise<HTMLCanvasElement> => {
  await Promise.all(block.canvasSnapshots.map(embedCanvasSnapshot));
  block.canvasSnapshots.length = 0;
  const pixelRatio = resolvePdfExportPixelRatio(block.widthCss, block.heightCss);
  return toCanvas(block.stageElement, {
    width: block.widthCss,
    height: block.heightCss,
    pixelRatio,
    backgroundColor: EXPORT_BACKGROUND,
    skipAutoScale: true,
    ...(fontEmbedCSS !== undefined ? { fontEmbedCSS } : {}),
  });
};

const canvasToJpegDataUrl = async (canvas: HTMLCanvasElement): Promise<string> => {
  if (typeof canvas.toBlob === 'function') {
    const blob = await new Promise<Blob | null>((resolve) =>
      canvas.toBlob(resolve, 'image/jpeg', PDF_EXPORT_IMAGE_QUALITY));
    if (blob) return blobToDataUrl(blob);
  }
  return canvas.toDataURL('image/jpeg', PDF_EXPORT_IMAGE_QUALITY);
};

const encodePlacementDataUrl = async (
  sourceCanvas: HTMLCanvasElement,
  block: StagedBlock,
  placement: PdfExportPlacement,
): Promise<string> => {
  const coversWholeBlock =
    placement.blockOffsetCss <= FULL_BLOCK_EPSILON
    && placement.sliceHeightCss >= block.heightCss - FULL_BLOCK_EPSILON;

  if (coversWholeBlock) {
    return canvasToJpegDataUrl(sourceCanvas);
  }

  const ratioY = sourceCanvas.height / block.heightCss;
  const srcY = Math.max(0, Math.round(placement.blockOffsetCss * ratioY));
  const requestedEnd = placement.blockOffsetCss + placement.sliceHeightCss;
  const srcEnd = requestedEnd >= block.heightCss - FULL_BLOCK_EPSILON
    ? sourceCanvas.height
    : Math.round(requestedEnd * ratioY);
  const sliceHeightPx = Math.max(1, Math.min(sourceCanvas.height - srcY, srcEnd - srcY));

  const pageCanvas = document.createElement('canvas');
  pageCanvas.width = sourceCanvas.width;
  pageCanvas.height = sliceHeightPx;
  try {
    const context = pageCanvas.getContext('2d');
    if (!context) {
      throw new Error('PDF export canvas context unavailable');
    }
    context.drawImage(
      sourceCanvas,
      0,
      srcY,
      sourceCanvas.width,
      sliceHeightPx,
      0,
      0,
      sourceCanvas.width,
      sliceHeightPx,
    );
    return await canvasToJpegDataUrl(pageCanvas);
  } finally {
    pageCanvas.width = 0;
    pageCanvas.height = 0;
  }
};

export async function exportDashboardToPdf(
  element: HTMLElement,
  filename: string = 'dashboard',
  options: ExportDashboardToPdfOptions = {},
) {
  let staged: StagedExport | null = null;
  try {
    throwIfCancelled(options.signal);
    staged = await buildStagedMarkedExport(element);
    if (!staged) {
      staged = await buildStagedFallbackExport(element);
    }
    throwIfCancelled(options.signal);

    const fontEmbedCSS = await resolveFontEmbedCSS(staged.stageHost);
    const plan = planPdfExportPages(staged.blocks, staged.rootWidthCss);
    const placementsByBlock = new Map<number, PdfExportPlacement[]>();
    plan.placements.forEach((placement) => {
      const list = placementsByBlock.get(placement.blockIndex) ?? [];
      list.push(placement);
      placementsByBlock.set(placement.blockIndex, list);
    });

    const pdf = new jsPDF({
      orientation: 'landscape',
      unit: 'mm',
      format: 'a4',
    });
    let currentPageIndex = 0;

    const total = staged.blocks.length;
    staged.blocks.reverse();
    for (let blockIndex = 0; blockIndex < total; blockIndex += 1) {
      throwIfCancelled(options.signal);
      const block = staged.blocks.pop()!;
      const placements = placementsByBlock.get(blockIndex) ?? [];
      if (placements.length === 0) continue;

      options.onProgress?.({
        current: blockIndex + 1,
        total,
      });

      try {
        const blockCanvas = await renderStagedBlock(block, fontEmbedCSS);
        try {
          for (const placement of placements) {
            throwIfCancelled(options.signal);
            while (currentPageIndex < placement.pageIndex) {
              pdf.addPage();
              currentPageIndex += 1;
            }

            const dataUrl = await encodePlacementDataUrl(blockCanvas, block, placement);
            throwIfCancelled(options.signal);
            pdf.addImage(
              dataUrl,
              'JPEG',
              placement.xMm,
              placement.yMm,
              placement.widthMm,
              placement.heightMm,
            );
          }
        } finally {
          blockCanvas.width = 0;
          blockCanvas.height = 0;
        }
      } finally {
        // 每块渲染完就释放 staging 克隆，避免整页克隆常驻内存。
        block.stageElement.remove();
      }
    }

    throwIfCancelled(options.signal);
    pdf.save(`${filename}.pdf`);
  } finally {
    staged?.stageHost.remove();
  }
}
