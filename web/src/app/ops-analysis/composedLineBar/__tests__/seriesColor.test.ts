import { describe, expect, it } from 'vitest';

import { randomColorForLegend } from '@/app/ops-analysis/utils/randomColorForChart';

import {
  assignComposedSeriesColors,
  composedColorsTooClose,
} from '@/app/ops-analysis/composedLineBar/seriesColor';

const LIGHT_GREEN = '#91CC75';
const SECOND_GREEN = '#3BA272';
const BLUE = '#5470C6';
const PURPLE = '#9A60B4';

describe('assignComposedSeriesColors', () => {
  it('treats a nearby hue as a conflict and keeps the initiator color', () => {
    expect(composedColorsTooClose(LIGHT_GREEN, SECOND_GREEN)).toBe(true);
    const [initiator, partner] = assignComposedSeriesColors(1, 1, [
      LIGHT_GREEN,
      SECOND_GREEN,
      PURPLE,
    ]);
    expect(initiator).toEqual([LIGHT_GREEN]);
    expect(partner).toEqual([PURPLE]);
  });

  it('still avoids an exact color match, including the same rgb written as rgba', () => {
    expect(composedColorsTooClose(BLUE, 'rgba(84, 112, 198, 1)')).toBe(true);
    const [initiator, partner] = assignComposedSeriesColors(1, 1, [
      BLUE,
      'rgba(84, 112, 198, 1)',
      LIGHT_GREEN,
    ]);
    expect(initiator).toEqual([BLUE]);
    expect(partner).toEqual([LIGHT_GREEN]);
  });

  it('does not recolor the initiator when its own series are close to each other', () => {
    const [initiator, partner] = assignComposedSeriesColors(2, 1, [
      LIGHT_GREEN,
      SECOND_GREEN,
      PURPLE,
    ]);
    expect(initiator).toEqual([LIGHT_GREEN, SECOND_GREEN]);
    expect(partner).toEqual([PURPLE]);
    expect(composedColorsTooClose(partner[0] ?? '', LIGHT_GREEN)).toBe(false);
    expect(composedColorsTooClose(partner[0] ?? '', SECOND_GREEN)).toBe(false);
  });

  it('does not fall back to the conflicting color or a translucent variant when the palette runs out', () => {
    const palette = [
      LIGHT_GREEN,
      'rgba(145, 204, 117, 0.8)',
      'rgba(145, 204, 117, 0.6)',
      'rgba(145, 204, 117, 0.4)',
      'rgba(154, 96, 180, 0.8)',
    ];
    const [initiator, partner] = assignComposedSeriesColors(1, 1, palette);
    expect(initiator).toEqual([LIGHT_GREEN]);
    expect(palette).not.toContain(partner[0]);
    expect(partner[0]).not.toBe(LIGHT_GREEN);
    expect(partner[0]).not.toMatch(/rgba\(/i);
    expect(composedColorsTooClose(partner[0] ?? '', LIGHT_GREEN)).toBe(false);
  });

  it('skips a translucent far color and uses the later opaque one', () => {
    const [initiator, partner] = assignComposedSeriesColors(1, 1, [
      BLUE,
      'rgba(154, 96, 180, 0.8)',
      PURPLE,
    ]);
    expect(initiator).toEqual([BLUE]);
    expect(partner).toEqual([PURPLE]);
  });

  it('on the default light palette keeps the four bar colors, cyan, and moves the second line off green', () => {
    const palette = randomColorForLegend('light');
    const [initiator, partner] = assignComposedSeriesColors(4, 2, palette);
    expect(initiator).toEqual(palette.slice(0, 4));
    expect(partner[0]).toBe(palette[4]);
    expect(partner[1]).toBe(palette[7]);
    expect(partner[1]).not.toBe(palette[5]);
    expect(composedColorsTooClose(partner[1] ?? '', palette[1] ?? '')).toBe(false);
    expect(composedColorsTooClose(partner[1] ?? '', palette[4] ?? '')).toBe(false);
    palette.slice(20, 80).forEach((color) => {
      expect(partner).not.toContain(color);
    });
  });
});
