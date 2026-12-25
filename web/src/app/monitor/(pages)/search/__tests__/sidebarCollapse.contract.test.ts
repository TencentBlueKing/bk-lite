import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('监控搜索查询栏收起', () => {
  it('页面复用 ResizableSidebar，查询栏标题走 SidebarToolbar，时间选择器仍在右侧', () => {
    const page = readFileSync(resolve(here, '../page.tsx'), 'utf8');
    const panel = readFileSync(resolve(here, '../queryPanel.tsx'), 'utf8');

    expect(page).toContain('<ResizableSidebar');
    expect(page).toContain('storageKey="monitor.search.queryPanel.width"');
    expect(page).toContain('defaultWidth={400}');
    expect(page).not.toContain('collapseIcon');
    expect(page).not.toContain('expandIcon');
    expect(page).toContain('<TimeSelector');
    expect(page).toContain('<QueryPanel');
    expect(panel).toContain('<SidebarToolbar');
    expect(panel).toContain(
      'className="shrink-0 border-b border-solid border-[var(--color-border-2)] py-3 pl-4"',
    );
    expect(panel).not.toContain(
      'className="shrink-0 border-b border-solid border-[var(--color-border-2)] px-4 py-3"',
    );
    expect(panel).toContain('<DoubleLeftOutlined');
    expect(panel).toContain('-rotate-90');
    expect(panel).toContain('rotate-90');
    expect(panel).not.toContain('<DoubleUpOutlined');
    expect(panel).not.toContain('<DoubleDownOutlined');
    expect(panel).not.toContain('<DoubleRightOutlined');
    expect(panel).not.toContain('<UpOutlined');
    expect(panel).not.toContain('<DownOutlined');
    expect(panel).not.toContain('MenuFoldOutlined');
    expect(panel).not.toContain('MenuUnfoldOutlined');
    expect(panel).not.toContain('panelCollapsed');
    expect(panel).not.toContain('w-[400px]');
  });
});
