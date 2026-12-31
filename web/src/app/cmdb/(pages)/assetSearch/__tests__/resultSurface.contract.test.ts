import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const page = readFileSync(resolve(here, '../page.tsx'), 'utf8');
const landing = readFileSync(resolve(here, '../landing.tsx'), 'utf8');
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

  it('aligns followed asset name, model, and organization as columns', () => {
    const listItems = style.slice(
      style.indexOf('.followedList {'),
      style.indexOf('.followedEmptyState {'),
    );
    const row = style.slice(
      style.indexOf('.followedAssetRow,'),
      style.indexOf('.followedAssetName {'),
    );
    const org = style.slice(
      style.indexOf('.followedAssetOrg {'),
      style.indexOf('.assetIcon {'),
    );
    expect(listItems).toMatch(
      /grid-template-columns:\s*28px minmax\(6em,\s*240px\) minmax\(48px,\s*164px\) minmax\(72px,\s*1fr\) max-content/,
    );
    expect(style).toMatch(/\.followedItem \{[\s\S]*grid-template-columns:\s*subgrid/);
    expect(row).toMatch(/display:\s*contents/);
    expect(style).toMatch(/\.followedAssetName \{[\s\S]*max-width:\s*100%/);
    expect(org).toMatch(/color:\s*var\(--color-text-2\)/);
    expect(org).toMatch(/max-width:\s*100%/);
    expect(org).not.toMatch(/max-width:\s*46%/);
    expect(style).toMatch(/\.assetModelPill \{[\s\S]*max-width:\s*100%/);
    expect(style).toMatch(/\.assetModelPill \{[\s\S]*justify-self:\s*start/);
    expect(style).toMatch(/\.assetModelPillText \{[\s\S]*text-overflow:\s*ellipsis/);
    expect(landing).toMatch(/followedAssetOrg[\s\S]*EllipsisWithTooltip/);
  });
});
