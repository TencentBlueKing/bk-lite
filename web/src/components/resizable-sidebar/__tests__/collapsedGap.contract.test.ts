import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('ResizableSidebar collapsed gap', () => {
  it('overrides nested page gap after the sidebar collapses', () => {
    const sidebarStyle = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    const cmdbAssetStyle = readFileSync(
      resolve(here, '../../../app/cmdb/(pages)/assetData/index.module.scss'),
      'utf8',
    );
    const monitorViewStyle = readFileSync(
      resolve(here, '../../../app/monitor/(pages)/view/index.module.scss'),
      'utf8',
    );

    expect(cmdbAssetStyle).toMatch(/\.assetLoading\s*\{[\s\S]*\.assetData\s*\{[\s\S]*gap:\s*12px;/);
    expect(monitorViewStyle).toMatch(/\.view\s*\{[\s\S]*gap:\s*12px;/);
    expect(sidebarStyle).toContain(
      ":global(div:has(> [data-sidebar-collapsed='true'])) {\n  gap: 0 !important;\n}",
    );
  });

  it('keeps the collapse button 22px wide and 24px tall', () => {
    const sidebarStyle = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    expect(sidebarStyle).toMatch(/\.collapse,\s*\.expand\s*\{[\s\S]*width:\s*22px;[\s\S]*height:\s*24px;/);
  });

  it('keeps the collapse button half-border', () => {
    const sidebarStyle = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    expect(sidebarStyle).toMatch(
      /\.collapse,\s*\.expand\s*\{[\s\S]*border:\s*1px solid var\(--color-border\);/,
    );
    expect(sidebarStyle).toMatch(/\.collapse\s*\{[\s\S]*border-right:\s*0;/);
  });
});
