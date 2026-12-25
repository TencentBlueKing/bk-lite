import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createElement } from 'react';
import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import SearchActionBar from '@/components/search-action-bar';

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..');

const read = (...segments: string[]) =>
  readFileSync(resolve(...segments), 'utf8');

const workspacePages = [
  ['list', read(root, 'list/page.tsx')],
  ['object', read(root, 'object/page.tsx')],
  ['group', read(root, 'group/page.tsx')],
] as const;

describe('monitor integration workspace spacing contract', () => {
  it.each(workspacePages)(
    '%s uses the shared tree workspace gutters',
    (_name, source) => {
      expect(source).toMatch(
        /flex h-full min-h-0 w-full min-w-0 gap-2\.5 overflow-hidden/,
      );
      expect(source).toMatch(/px-2\.5 py-5/);
      expect(source).toMatch(
        /flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-\[var\(--color-bg-1\)\] p-5/,
      );
      expect(source).toContain('<SearchActionBar');
      expect(source).not.toMatch(/spacing\s*=\s*\{?\s*["']flush["']/);
      expect(source).not.toMatch(/calc\(100vh/);
    },
  );

  it('keeps the default 16px gap below the shared search toolbar', () => {
    const { container } = render(createElement(SearchActionBar, { searchProps: {} }));
    const toolbar = container.firstElementChild;
    expect(toolbar?.classList.contains('mb-4')).toBe(true);
    expect(toolbar?.classList.contains('!mb-0')).toBe(false);
  });

  it('keeps the asset page on the same 10/20/16 gutters', () => {
    const source = read(root, 'asset/index.module.scss');
    expect(source).toMatch(/gap:\s*10px;/);
    expect(source).toMatch(/padding:\s*20px 10px;/);
    expect(source).toMatch(/padding:\s*20px;/);
    expect(source).toMatch(/margin-bottom:\s*16px;/);
  });

  it('keeps portal overlays out of the workspace flex gap', () => {
    const overlaySources = [
      read(root, 'asset/editInstance.tsx'),
      read(root, 'asset/templateConfigDrawer.tsx'),
      read(root, 'group/ruleModal.tsx'),
      read(root, 'group/deleteRuleModal.tsx'),
      read(root, 'list/importModal.tsx'),
    ];
    overlaySources.forEach((source) => {
      expect(source).not.toMatch(/return \(\s*<div>\s*</);
    });
    expect(read(root, 'asset/page.tsx')).toMatch(
      /<>\s*\{modalContextHolder\}\s*<div className=\{assetStyle\.asset\}>/,
    );
  });
});
