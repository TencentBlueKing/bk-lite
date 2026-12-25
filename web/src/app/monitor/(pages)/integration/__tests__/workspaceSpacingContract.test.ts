import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { createElement } from 'react';
import { IntlProvider } from 'react-intl';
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
        /flex h-full min-h-0 w-full min-w-0 overflow-hidden rounded-lg bg-\[var\(--color-bg\)\]/,
      );
      expect(source).toMatch(/border-r border-\[var\(--color-border\)\] bg-\[var\(--color-bg\)\] pt-4 pb-3 pl-3/);
      expect(source).toMatch(
        /flex h-full min-h-0 min-w-0 flex-1 flex-col overflow-hidden bg-\[var\(--color-bg\)\] p-4/,
      );
      expect(source).toContain('<SearchActionBar');
      expect(source).not.toMatch(/spacing\s*=\s*\{?\s*["']flush["']/);
      expect(source).not.toMatch(/calc\(100vh/);
    },
  );

  it('keeps the default 16px gap below the shared search toolbar', () => {
    const { container } = render(
      createElement(IntlProvider, {
        locale: 'zh-CN',
        messages: { 'common.search': '搜索' },
      }, createElement(SearchActionBar, { searchProps: {} })),
    );
    const toolbar = container.firstElementChild;
    expect(toolbar?.classList.contains('mb-4')).toBe(true);
    expect(toolbar?.classList.contains('!mb-0')).toBe(false);
  });

  it('does not stack extra card padding under the integration list toolbar', () => {
    const source = read(root, 'list/page.tsx');
    expect(source).toMatch(/<SearchActionBar/);
    expect(source).toMatch(
      /-m-2 grid min-h-0 w-\[calc\(100%\+16px\)\] flex-1 gap-3 overflow-y-auto p-2/,
    );
    expect(source).not.toMatch(/className="p-2"/);
  });

  it('puts refresh, actions, then the primary access button on the asset toolbar', () => {
    const source = read(root, 'asset/page.tsx');
    const toolbarStart = source.indexOf('className={assetStyle.search}');
    const toolbar = source.slice(toolbarStart, source.indexOf('className="min-h-0 min-w-0 flex-1"'));
    const refreshAt = toolbar.indexOf('<TimeSelector');
    const actionAt = toolbar.indexOf("t('common.action')");
    const accessAt = toolbar.indexOf("t('monitor.integrations.access')");

    expect(refreshAt).toBeGreaterThan(-1);
    expect(actionAt).toBeGreaterThan(refreshAt);
    expect(accessAt).toBeGreaterThan(actionAt);
  });

  it('keeps the asset page on the same 12/12/16 gutters', () => {
    const source = read(root, 'asset/index.module.scss');
    expect(source).toMatch(/gap:\s*0;/);
    expect(source).toMatch(/padding:\s*16px 0 12px 12px;/);
    expect(source).toMatch(/padding:\s*16px;/);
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
