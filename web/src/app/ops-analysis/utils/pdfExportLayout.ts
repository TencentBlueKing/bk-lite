export const PDF_PAGE_WIDTH_MM = 297;
export const PDF_PAGE_HEIGHT_MM = 210;
export const PDF_MARGIN_MM = 10;
export const PDF_CONTENT_WIDTH_MM = PDF_PAGE_WIDTH_MM - PDF_MARGIN_MM * 2;
export const PDF_CONTENT_HEIGHT_MM = PDF_PAGE_HEIGHT_MM - PDF_MARGIN_MM * 2;

export const PDF_EXPORT_MAX_PIXEL_RATIO = 2;
export const PDF_EXPORT_MAX_CANVAS_SIDE = 16000;
export const PDF_EXPORT_MAX_CANVAS_AREA = 16_000_000;
export const PDF_EXPORT_IMAGE_QUALITY = 0.9;

const LAYOUT_EPSILON = 0.01;
export interface PdfVerticalRange {
  top: number;
  bottom: number;
}

const pageCapacity = (rootWidthCss: number) =>
  PDF_CONTENT_HEIGHT_MM / (PDF_CONTENT_WIDTH_MM / rootWidthCss);

// 同一行按能完整放入一页的最高组件计算。超高组件可切分，不阻挡相邻列分页。
export const layoutPdfRows = (items: PdfVerticalRange[], rootWidthCss: number) => {
  const capacity = pageCapacity(rootWidthCss);
  const rows = new Map<number, number>();
  for (const { top, bottom } of items) {
    const height = bottom - top;
    if (height <= 0) continue;
    const protectedHeight = height <= capacity + LAYOUT_EPSILON ? height : 0;
    rows.set(top, Math.max(rows.get(top) ?? 0, protectedHeight));
  }

  const offsets = new Map<number, number>();
  const keepTogetherCss: PdfVerticalRange[] = [];
  let offset = 0;
  for (const [top, height] of [...rows].sort(([a], [b]) => a - b)) {
    if (height > 0) {
      const previous = keepTogetherCss[keepTogetherCss.length - 1];
      const start = top + offset;
      const end = start + height;
      if (previous && start < previous.bottom && end - previous.top <= capacity + LAYOUT_EPSILON) {
        previous.bottom = Math.max(previous.bottom, end);
      } else {
        // 错列形成的连续区超过一页时，只下移冲突行及后续行，在两行之间留出切点。
        if (previous && start < previous.bottom) offset += previous.bottom - start;
        keepTogetherCss.push({ top: top + offset, bottom: top + offset + height });
      }
    }
    offsets.set(top, offset);
  }
  return { offsets, keepTogetherCss };
};

export interface PdfExportBlockMetrics {
  widthCss: number;
  heightCss: number;
  contentBottomCss?: number;
  xOffsetCss: number;
  gapBeforeCss: number;
  keepTogetherCss?: PdfVerticalRange[];
}

export interface PdfExportPlacement {
  pageIndex: number;
  blockIndex: number;
  blockOffsetCss: number;
  sliceHeightCss: number;
  xMm: number;
  yMm: number;
  widthMm: number;
  heightMm: number;
}

export interface PdfExportPagePlan {
  pageCount: number;
  placements: PdfExportPlacement[];
}

/**
 * 在浏览器 Canvas 安全上限内选择像素比：
 * 单边不超过 16000px，总面积不超过 1600 万像素（覆盖 Safari 限制）。
 */
export const resolvePdfExportPixelRatio = (
  widthCss: number,
  heightCss: number,
  preferred = PDF_EXPORT_MAX_PIXEL_RATIO,
): number => {
  if (
    !Number.isFinite(widthCss)
    || !Number.isFinite(heightCss)
    || widthCss <= 0
    || heightCss <= 0
  ) {
    return 1;
  }

  const sideLimit = Math.min(
    PDF_EXPORT_MAX_CANVAS_SIDE / widthCss,
    PDF_EXPORT_MAX_CANVAS_SIDE / heightCss,
  );
  const areaLimit = Math.sqrt(
    PDF_EXPORT_MAX_CANVAS_AREA / (widthCss * heightCss),
  );
  const capped = Math.min(preferred, sideLimit, areaLimit);
  const roundedDown = Math.floor(capped * 100) / 100;
  return Math.max(0.01, roundedDown);
};

/**
 * 按块排版 A4 横向页面：
 * - 块整体放不下时优先挪到下一页，不拆块；
 * - 单块高于整页时按安全切点切片，跨页继续；
 * - 所有块共享同一 CSS→mm 比例，保持视觉尺寸一致。
 */
export const planPdfExportPages = (
  blocks: PdfExportBlockMetrics[],
  rootWidthCss: number,
): PdfExportPagePlan => {
  if (!Number.isFinite(rootWidthCss) || rootWidthCss <= 0 || blocks.length === 0) {
    return { pageCount: 0, placements: [] };
  }

  const mmPerCssPx = PDF_CONTENT_WIDTH_MM / rootWidthCss;
  const pageCapacityCss = pageCapacity(rootWidthCss);
  const placements: PdfExportPlacement[] = [];
  let pageIndex = 0;
  let usedCss = 0;

  const pushPlacement = (
    blockIndex: number,
    block: PdfExportBlockMetrics,
    blockOffsetCss: number,
    sliceHeightCss: number,
    usedBeforeCss: number,
  ) => {
    placements.push({
      pageIndex,
      blockIndex,
      blockOffsetCss,
      sliceHeightCss,
      xMm: PDF_MARGIN_MM + Math.max(0, block.xOffsetCss) * mmPerCssPx,
      yMm: PDF_MARGIN_MM + usedBeforeCss * mmPerCssPx,
      widthMm: block.widthCss * mmPerCssPx,
      heightMm: sliceHeightCss * mmPerCssPx,
    });
  };

  blocks.forEach((block, blockIndex) => {
    if (block.widthCss <= 0 || block.heightCss <= 0) {
      return;
    }

    const gapBeforeCss = blockIndex === 0 ? 0 : Math.max(0, block.gapBeforeCss);
    let blockOffsetCss = 0;
    let remainingCss = block.heightCss;

    while (remainingCss > LAYOUT_EPSILON) {
      if (usedCss > LAYOUT_EPSILON) {
        const usedWithGapCss = usedCss + gapBeforeCss;
        if (usedWithGapCss + remainingCss <= pageCapacityCss + LAYOUT_EPSILON) {
          pushPlacement(
            blockIndex,
            block,
            blockOffsetCss,
            remainingCss,
            usedWithGapCss,
          );
          usedCss = usedWithGapCss + remainingCss;
          blockOffsetCss += remainingCss;
          remainingCss = 0;
          break;
        }

        pageIndex += 1;
        usedCss = 0;
        continue;
      }

      if (remainingCss <= pageCapacityCss + LAYOUT_EPSILON) {
        pushPlacement(blockIndex, block, blockOffsetCss, remainingCss, 0);
        usedCss = remainingCss;
        blockOffsetCss += remainingCss;
        remainingCss = 0;
        break;
      }

      const maxSliceEndCss = blockOffsetCss + pageCapacityCss;
      const crossing = block.keepTogetherCss?.find(({ top, bottom }) =>
        top > blockOffsetCss && top < maxSliceEndCss && bottom > maxSliceEndCss + LAYOUT_EPSILON);
      const sliceEndCss = crossing?.top ?? maxSliceEndCss;
      const sliceHeightCss = sliceEndCss - blockOffsetCss;
      pushPlacement(blockIndex, block, blockOffsetCss, sliceHeightCss, 0);
      usedCss = sliceHeightCss;
      blockOffsetCss = sliceEndCss;
      // 保留页内的分组边框和间距，只有底部留白时不再续页。
      if (blockOffsetCss + LAYOUT_EPSILON >= (block.contentBottomCss ?? block.heightCss)) break;
      remainingCss = block.heightCss - blockOffsetCss;
      if (remainingCss > LAYOUT_EPSILON) {
        pageIndex += 1;
        usedCss = 0;
      }
    }
  });

  return {
    pageCount: placements.length === 0
      ? 0
      : Math.max(...placements.map((placement) => placement.pageIndex)) + 1,
    placements,
  };
};
