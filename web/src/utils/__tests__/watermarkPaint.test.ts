import { describe, expect, it } from 'vitest';

import { defaultTheme } from '@/theme/defaults';
import { watermarkFontColor } from '../watermarkPaint';

const linear = (channel: number) => {
  const value = channel / 255;
  return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
};

const luminance = ([red, green, blue]: [number, number, number]) =>
  0.2126 * linear(red) + 0.7152 * linear(green) + 0.0722 * linear(blue);

const contrast = (foreground: [number, number, number], background: [number, number, number]) => {
  const lighter = Math.max(luminance(foreground), luminance(background));
  const darker = Math.min(luminance(foreground), luminance(background));
  return (lighter + 0.05) / (darker + 0.05);
};

const parseColor = (color: string): [number, number, number, number] => {
  const hex = color.trim().match(/^#([0-9a-f]{6})$/i);
  if (hex) {
    const value = hex[1];
    return [
      parseInt(value.slice(0, 2), 16),
      parseInt(value.slice(2, 4), 16),
      parseInt(value.slice(4, 6), 16),
      1,
    ];
  }

  const rgba = color.trim().match(/^rgba\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*,\s*([0-9.]+)\s*\)$/i);
  if (!rgba) {
    throw new Error(`unsupported color ${color}`);
  }
  return [Number(rgba[1]), Number(rgba[2]), Number(rgba[3]), Number(rgba[4])];
};

const over = (color: string, background: string): [number, number, number] => {
  const [red, green, blue, alpha] = parseColor(color);
  const [bgRed, bgGreen, bgBlue] = parseColor(background);
  return [
    Math.round(bgRed * (1 - alpha) + red * alpha),
    Math.round(bgGreen * (1 - alpha) + green * alpha),
    Math.round(bgBlue * (1 - alpha) + blue * alpha),
  ];
};

describe('watermarkFontColor', () => {
  it('stays readable on the light page and stronger than the old 6% gray', () => {
    const page = defaultTheme.light.surfacePage;
    const next = contrast(over(watermarkFontColor(defaultTheme.light), page), parseColor(page).slice(0, 3) as [number, number, number]);
    const previous = contrast(
      over('rgba(93,103,121,0.06)', page),
      parseColor(page).slice(0, 3) as [number, number, number],
    );

    expect(defaultTheme.light.watermark).toBe('#98A2B3');
    expect(watermarkFontColor(defaultTheme.light)).toBe(defaultTheme.light.watermark);
    expect(watermarkFontColor(defaultTheme.light)).not.toBe(defaultTheme.light.textDisabled);
    expect(previous).toBeLessThan(1.2);
    expect(next).toBeGreaterThan(1.5);
    expect(next).toBeLessThan(2.5);
  });

  it('stays readable on the dark page without turning into body text', () => {
    const page = defaultTheme.dark.surfacePage;
    const next = contrast(over(watermarkFontColor(defaultTheme.dark), page), parseColor(page).slice(0, 3) as [number, number, number]);

    expect(defaultTheme.dark.watermark).toBe('#667085');
    expect(watermarkFontColor(defaultTheme.dark)).toBe(defaultTheme.dark.watermark);
    expect(next).toBeGreaterThan(2);
    expect(next).toBeLessThan(4.2);
  });
});
