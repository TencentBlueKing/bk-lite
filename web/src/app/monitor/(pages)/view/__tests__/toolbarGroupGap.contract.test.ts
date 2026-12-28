import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('监控视图工具栏功能组间距', () => {
  it('列表把辅助导航与刷新、批量操作拆成 16px 分组，刷新在批量操作前', () => {
    const source = readFileSync(resolve(here, '../viewList.tsx'), 'utf8');
    const toolbarStart = source.indexOf('mb-4 flex shrink-0 flex-wrap items-center justify-between');
    const toolbar = source.slice(toolbarStart, source.indexOf('<OperateModal'));

    expect(toolbar).toContain('gap-x-4 gap-y-3');
    expect(toolbar).toContain('flex flex-wrap items-center gap-4');
    expect(toolbar).toContain('flex items-center gap-2');
    expect(toolbar).toContain('GoToIntegrationButton');
    expect(toolbar).toContain("t('monitor.views.batchActions')");
    expect(toolbar).toContain('<TimeSelector');
    expect(toolbar.indexOf('<TimeSelector')).toBeLessThan(toolbar.indexOf("t('monitor.views.batchActions')"));
    expect(toolbar).not.toMatch(/<div className="flex items-center gap-2">\s*\{showToolbarGoToIntegration/);
    expect(toolbar).toContain('getAssetSearchWidthClass(currentMonitorObject)');
    expect(toolbar).not.toContain('className="w-60"');
  });

  it('蜂巢把展示指标、去接入和刷新拆成 16px 分组', () => {
    const source = readFileSync(resolve(here, '../viewHive.tsx'), 'utf8');
    expect(source).toContain('ml-auto flex flex-wrap items-center gap-4');
    expect(source).toContain('flex items-center gap-2');
  });
});
