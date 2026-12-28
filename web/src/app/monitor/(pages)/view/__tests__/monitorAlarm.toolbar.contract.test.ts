import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(resolve(here, '../monitorAlarm.tsx'), 'utf8');

describe('监控视图告警列表工具栏', () => {
  it('切换单独第一行，查询和刷新固定第二行', () => {
    const segmentedIndex = source.indexOf('<Segmented');
    const toolbarStart = source.indexOf('mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-3');
    const toolbar = source.slice(toolbarStart, source.indexOf('<CustomTable'));
    const firstRow = source.slice(segmentedIndex, toolbarStart);

    expect(segmentedIndex).toBeGreaterThan(-1);
    expect(toolbarStart).toBeGreaterThan(segmentedIndex);
    expect(firstRow).toContain('<Segmented');
    expect(firstRow).not.toContain('<KeywordSearch');
    expect(firstRow).not.toContain('onlyTimeSelect');
    expect(firstRow).not.toContain('onlyRefresh');
    expect(toolbar).toContain('<KeywordSearch');
    expect(toolbar).toContain('onlyRefresh');
    expect(toolbar).not.toContain('<Segmented');
    expect(source).toContain("y: 'calc(100vh - 401px)'");
  });

  it('活跃和历史共用同一套左右位置，搜索始终在左', () => {
    const toolbarStart = source.indexOf('mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-3');
    const toolbar = source.slice(toolbarStart, source.indexOf('<CustomTable'));
    const queryGroup = toolbar.slice(
      toolbar.indexOf('flex min-w-0 flex-wrap items-center gap-2'),
      toolbar.indexOf('onlyRefresh'),
    );

    expect(toolbar).toContain('justify-between');
    expect(queryGroup).toContain('<KeywordSearch');
    expect(queryGroup).toContain('className="w-60"');
    expect(toolbar.indexOf('<KeywordSearch')).toBeLessThan(toolbar.indexOf('onlyRefresh'));
    expect(toolbar).not.toContain('ml-auto');
    expect(toolbar).not.toContain('@min-[68rem]');
    expect(toolbar).not.toContain('order-3');
    expect(source).not.toContain("ml-auto flex min-w-0 flex-wrap items-center gap-2");
    expect(toolbar).not.toContain('w-80');
  });

  it('历史告警时间跟在搜索后面，活跃告警第二行不把搜索挪到右侧', () => {
    const toolbarStart = source.indexOf('mb-4 flex flex-wrap items-center justify-between gap-x-4 gap-y-3');
    const toolbar = source.slice(toolbarStart, source.indexOf('<CustomTable'));

    expect(toolbar.indexOf('<KeywordSearch')).toBeLessThan(toolbar.indexOf('onlyTimeSelect'));
    expect(toolbar.indexOf('onlyTimeSelect')).toBeLessThan(toolbar.indexOf('onlyRefresh'));
    expect(toolbar).toContain("activeTab === 'historicalAlarms'");
    expect(toolbar).not.toContain("activeTab === 'activeAlarms'");
    expect(toolbar).not.toContain('onlyRefresh={activeTab === \'activeAlarms\'}');
  });

  it('切换历史告警后仍记住已选时间范围', () => {
    expect(source).toContain('timeDefaultValue.selectValue = originValue ?? 0');
    expect(source).toContain('timeDefaultValue.rangePickerVaule');
  });
});
