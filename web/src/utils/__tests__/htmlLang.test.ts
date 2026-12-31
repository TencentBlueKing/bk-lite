import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { describe, expect, it } from 'vitest';

import { HTML_LANG_BOOTSTRAP_SCRIPT, htmlLangFromLocale } from '../htmlLang';

describe('htmlLangFromLocale', () => {
  it('maps Chinese locales to zh-Hans and everything else to en', () => {
    expect(htmlLangFromLocale('zh-Hans')).toBe('zh-Hans');
    expect(htmlLangFromLocale('zh-CN')).toBe('zh-Hans');
    expect(htmlLangFromLocale('en')).toBe('en');
    expect(htmlLangFromLocale('en-US')).toBe('en');
  });

  it('bootstraps html lang before hydration and keeps layout on the same script', () => {
    expect(HTML_LANG_BOOTSTRAP_SCRIPT).toContain("n.startsWith('zh')?'zh-Hans':'en'");
    expect(HTML_LANG_BOOTSTRAP_SCRIPT).toContain('document.documentElement.lang=l');

    const layout = readFileSync(resolve(__dirname, '../../app/layout.tsx'), 'utf8');
    expect(layout).toContain('HTML_LANG_BOOTSTRAP_SCRIPT');
    expect(layout).not.toContain('FONT_SMOOTH_BOOTSTRAP_SCRIPT');
    expect(layout).not.toContain('FontSmoothPreview');
  });
});
