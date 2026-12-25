import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('ResizableSidebar collapsed gap', () => {
  it('keeps the CMDB and monitor workspace flush before and after collapse', () => {
    const sidebarStyle = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    const cmdbAssetStyle = readFileSync(
      resolve(here, '../../../app/cmdb/(pages)/assetData/index.module.scss'),
      'utf8',
    );
    const monitorViewStyle = readFileSync(
      resolve(here, '../../../app/monitor/(pages)/view/index.module.scss'),
      'utf8',
    );

    expect(cmdbAssetStyle).toMatch(/\.assetLoading\s*\{[\s\S]*\.assetData\s*\{[\s\S]*gap:\s*0;/);
    expect(monitorViewStyle).toMatch(/\.view\s*\{[\s\S]*gap:\s*0;/);
    expect(sidebarStyle).toContain(
      ":global(div:has(> [data-sidebar-collapsed='true'])) {\n  gap: 0 !important;\n}",
    );
  });

  it('keeps the collapse button 22px wide and 26px tall', () => {
    const sidebarStyle = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    expect(sidebarStyle).toMatch(/\.collapse,\s*\.expand\s*\{[\s\S]*width:\s*22px;[\s\S]*height:\s*26px;/);
  });

  it('keeps the collapse button half-border', () => {
    const sidebarStyle = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    expect(sidebarStyle).toMatch(
      /\.collapse,\s*\.expand\s*\{[\s\S]*border:\s*1px solid var\(--color-border\);/,
    );
    expect(sidebarStyle).toMatch(/\.collapse\s*\{[\s\S]*border-right:\s*0;/);
  });

  it('pins the collapse button to the sidebar edge and drops the extra divider', () => {
    const sidebarStyle = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    const sidebarSource = readFileSync(resolve(here, '../index.tsx'), 'utf8');
    const toolbarSource = readFileSync(resolve(here, '../sidebar-toolbar.tsx'), 'utf8');

    expect(sidebarStyle).toMatch(/\.collapseDock\s*\{[\s\S]*position:\s*absolute;[\s\S]*right:\s*0;/);
    expect(sidebarStyle).toContain(".wrap:not(.end) .inner > :not(.collapseDock)");
    expect(sidebarStyle).toContain('border-right: 0 !important;');
    expect(sidebarStyle).toContain("[data-resizable-sidebar][data-sidebar-placement='start'] + *");
    expect(sidebarSource).toContain('styles.collapseDock');
    expect(sidebarSource).not.toContain('toolbarCount');
    expect(toolbarSource).not.toContain('chrome.collapseButton');
  });
});
