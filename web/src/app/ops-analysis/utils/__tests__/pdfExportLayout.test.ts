import { describe, expect, it } from 'vitest';

import {
  PDF_CONTENT_HEIGHT_MM,
  PDF_CONTENT_WIDTH_MM,
  PDF_EXPORT_MAX_CANVAS_AREA,
  PDF_EXPORT_MAX_CANVAS_SIDE,
  PDF_MARGIN_MM,
  planPdfExportPages,
  resolvePdfExportPixelRatio,
} from '@/app/ops-analysis/utils/pdfExportLayout';

describe('resolvePdfExportPixelRatio', () => {
  it('uses preferred ratio for small blocks', () => {
    expect(resolvePdfExportPixelRatio(800, 400)).toBe(2);
  });

  it('caps ratio by canvas side limit', () => {
    const ratio = resolvePdfExportPixelRatio(20000, 100);
    expect(ratio).toBeLessThanOrEqual(PDF_EXPORT_MAX_CANVAS_SIDE / 20000);
    expect(20000 * ratio).toBeLessThanOrEqual(PDF_EXPORT_MAX_CANVAS_SIDE);
  });

  it('caps ratio by canvas area limit', () => {
    const width = 1400;
    const height = 15000;
    const ratio = resolvePdfExportPixelRatio(width, height);
    expect(ratio).toBeLessThan(2);
    expect(width * height * ratio * ratio).toBeLessThanOrEqual(
      PDF_EXPORT_MAX_CANVAS_AREA,
    );
  });

  it('falls back to 1 for invalid dimensions', () => {
    expect(resolvePdfExportPixelRatio(0, 100)).toBe(1);
    expect(resolvePdfExportPixelRatio(100, Number.NaN)).toBe(1);
  });
});

describe('planPdfExportPages', () => {
  it('packs blocks on pages, preserves gaps and moves non-fitting blocks whole', () => {
    const rootWidthCss = 1000;
    const mmPerCssPx = PDF_CONTENT_WIDTH_MM / rootWidthCss;
    const capacityCss = PDF_CONTENT_HEIGHT_MM / mmPerCssPx;

    const plan = planPdfExportPages(
      [
        { widthCss: 1000, heightCss: 300, xOffsetCss: 0, gapBeforeCss: 0 },
        { widthCss: 500, heightCss: 300, xOffsetCss: 100, gapBeforeCss: 20 },
        { widthCss: 1000, heightCss: 200, xOffsetCss: 0, gapBeforeCss: 10 },
      ],
      rootWidthCss,
    );

    expect(plan.pageCount).toBe(2);
    expect(plan.placements).toHaveLength(3);

    const [first, second, third] = plan.placements;
    expect(first).toMatchObject({
      pageIndex: 0,
      blockIndex: 0,
      blockOffsetCss: 0,
      sliceHeightCss: 300,
      xMm: PDF_MARGIN_MM,
      yMm: PDF_MARGIN_MM,
      widthMm: 1000 * mmPerCssPx,
      heightMm: 300 * mmPerCssPx,
    });
    expect(second.xMm).toBeCloseTo(PDF_MARGIN_MM + 100 * mmPerCssPx);
    expect(second.yMm).toBeCloseTo(PDF_MARGIN_MM + 320 * mmPerCssPx);
    expect(second.widthMm).toBeCloseTo(500 * mmPerCssPx);
    // 300 + 20 + 300 已接近整页，第三个块整体挪到下一页
    expect(third).toMatchObject({
      pageIndex: 1,
      blockIndex: 2,
      blockOffsetCss: 0,
      sliceHeightCss: 200,
      yMm: PDF_MARGIN_MM,
    });
    expect(capacityCss).toBeGreaterThan(600);
  });

  it('splits a tall block at safe split points and conserves height', () => {
    const rootWidthCss = 1000;
    const mmPerCssPx = PDF_CONTENT_WIDTH_MM / rootWidthCss;
    const capacityCss = PDF_CONTENT_HEIGHT_MM / mmPerCssPx;
    const heightCss = Math.ceil(capacityCss * 2.4);
    const splitPointsCss = [400, 800, 1200, 1600];

    const plan = planPdfExportPages(
      [
        {
          widthCss: 1000,
          heightCss,
          xOffsetCss: 0,
          gapBeforeCss: 0,
          keepTogetherCss: splitPointsCss.map((bottom) => ({ top: bottom - 400, bottom })),
        },
      ],
      rootWidthCss,
    );

    expect(plan.placements.length).toBeGreaterThan(1);
    expect(plan.placements.every((placement) => placement.pageIndex >= 0)).toBe(true);
    plan.placements.forEach((placement, index) => {
      if (index > 0) {
        expect(placement.pageIndex).toBeGreaterThanOrEqual(
          plan.placements[index - 1].pageIndex,
        );
      }
      expect(placement.heightMm).toBeCloseTo(placement.sliceHeightCss * mmPerCssPx);
    });
    const totalHeightCss = plan.placements.reduce(
      (sum, placement) => sum + placement.sliceHeightCss,
      0,
    );
    expect(totalHeightCss).toBeCloseTo(heightCss, 5);
    // 使用块内安全切点而不是按页容量硬切
    const firstBoundary = plan.placements[0];
    expect(firstBoundary.sliceHeightCss).toBeLessThanOrEqual(capacityCss);
    expect(splitPointsCss).toContain(firstBoundary.sliceHeightCss);
  });

  it('splits by page capacity when no safe split point exists', () => {
    const rootWidthCss = 1000;
    const mmPerCssPx = PDF_CONTENT_WIDTH_MM / rootWidthCss;
    const capacityCss = PDF_CONTENT_HEIGHT_MM / mmPerCssPx;
    const heightCss = capacityCss * 2 + 50;

    const plan = planPdfExportPages(
      [{ widthCss: 1000, heightCss, xOffsetCss: 0, gapBeforeCss: 0 }],
      rootWidthCss,
    );

    expect(plan.placements).toHaveLength(3);
    expect(plan.placements[0].sliceHeightCss).toBeCloseTo(capacityCss);
    expect(plan.placements[1].sliceHeightCss).toBeCloseTo(capacityCss);
    expect(plan.placements[2].sliceHeightCss).toBeCloseTo(50);
    expect(plan.placements[0].widthMm).toBeCloseTo(1000 * mmPerCssPx, 5);
    expect(plan.placements[0].heightMm).toBeCloseTo(capacityCss * mmPerCssPx, 5);
  });

  it('returns an empty plan for empty blocks or invalid root width', () => {
    expect(planPdfExportPages([], 1000)).toEqual({ pageCount: 0, placements: [] });
    expect(
      planPdfExportPages(
        [{ widthCss: 1000, heightCss: 100, xOffsetCss: 0, gapBeforeCss: 0 }],
        0,
      ),
    ).toEqual({ pageCount: 0, placements: [] });
  });
});
