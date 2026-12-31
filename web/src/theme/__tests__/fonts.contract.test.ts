import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

import { createAntdTheme } from '../antd-adapter';
import { createThemeCss } from '../css-adapter';
import { defaultTheme } from '../defaults';
import { FONT_MONO, FONT_SANS } from '../fonts';

describe('global font stack', () => {
  it('keeps Ant Design on the shared sans and mono stacks', () => {
    const theme = createAntdTheme('light', defaultTheme.light);
    expect(theme.token?.fontFamily).toBe(FONT_SANS);
    expect(theme.token?.fontFamilyCode).toBe(FONT_MONO);
    expect(theme.components?.Modal?.titleFontSize).toBe(15);
    expect(theme.components?.Table?.cellFontSize).toBe(14);
    expect(FONT_SANS).toContain('PingFang SC');
    expect(FONT_SANS).toContain('Microsoft YaHei');
    expect(FONT_SANS.indexOf('Segoe UI')).toBeLessThan(FONT_SANS.indexOf('PingFang SC'));
  });

  it('keeps globals.css on the same stacks', () => {
    const css = readFileSync(resolve(__dirname, '../../styles/globals.css'), 'utf8');
    expect(css).toContain(`--font-sans: ${FONT_SANS};`);
    expect(css).toContain(`--font-mono: ${FONT_MONO};`);
    expect(css).toContain('font-family: var(--font-sans);');
    expect(css).not.toContain('-webkit-font-smoothing: antialiased;');
    expect(css).not.toContain('-moz-osx-font-smoothing: grayscale;');
    expect(css).not.toContain('data-font-smooth');
  });

  it('maps placeholder color through the theme token pipeline', () => {
    expect(defaultTheme.light.textPlaceholder).toBe('#667085');
    expect(defaultTheme.dark.textPlaceholder).toBe('#B7BDC8');
    const themeCss = createThemeCss(defaultTheme);
    expect(themeCss).toContain('--theme-color-text-placeholder:#667085');
    expect(themeCss).toContain('--color-text-placeholder:var(--theme-color-text-placeholder)');
    expect(themeCss).toContain('--theme-color-text-placeholder:#B7BDC8');
  });
});
