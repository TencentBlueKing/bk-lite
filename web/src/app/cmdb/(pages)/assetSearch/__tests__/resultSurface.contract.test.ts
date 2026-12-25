import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const page = readFileSync(resolve(here, '../page.tsx'), 'utf8');
const style = readFileSync(resolve(here, '../index.module.scss'), 'utf8');

describe('asset search result surface', () => {
  it('keeps model tabs and result panes on one white work surface', () => {
    expect(page).toMatch(
      /min-h-0 flex-1 overflow-hidden rounded-lg bg-\[var\(--color-bg\)\] p-4/,
    );
    const searchResult = style.slice(
      style.indexOf('.searchResult {'),
      style.indexOf('.landing {'),
    );
    expect(searchResult).not.toMatch(/gap:\s*12px/);
    expect(searchResult).toMatch(/border-left:\s*1px solid var\(--color-border-1\)/);
    expect(searchResult).not.toMatch(/border-radius:\s*8px/);
  });

  it('uses ordinary KeywordSearch on the result page', () => {
    expect(page).toContain('<KeywordSearch');
    expect(page).toContain('className="w-60 max-w-full"');
    expect(page).not.toContain('enterButton');
    expect(page).not.toContain('!w-80');
  });
});
