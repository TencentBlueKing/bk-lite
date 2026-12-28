import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(resolve(here, '../page.tsx'), 'utf8');

function readToolbar() {
  const start = source.indexOf('alertStyle.searchCondition');
  const toolbar = source.slice(start, source.indexOf('alertStyle.chartWrapper', start));
  return { start, toolbar };
}

describe('告警列表工具栏', () => {
  it('顶部用 placeholder 筛选，搜索留在表格区，刷新同一行右侧，时间范围只属于历史告警', () => {
    const { start, toolbar } = readToolbar();
    const table = source.slice(source.indexOf('alertStyle.tablePanel'));
    const levelIndex = toolbar.indexOf("placeholder={t('monitor.events.level')}");
    const stateIndex = toolbar.indexOf("placeholder={t('monitor.events.state')}");
    const timeGuardIndex = toolbar.indexOf('{!isActiveAlarm ? (');
    const timeIndex = toolbar.indexOf('onlyTimeSelect');
    const noticeIndex = toolbar.indexOf("t('monitor.events.noticeFailedOnly')");
    const refreshIndex = toolbar.indexOf('onlyRefresh');

    expect(start).toBeGreaterThan(-1);
    expect(source.indexOf('alertStyle.searchCondition')).toBeGreaterThan(source.indexOf('<Tabs'));
    expect(levelIndex).toBeGreaterThan(-1);
    expect(stateIndex).toBeGreaterThan(levelIndex);
    expect(timeGuardIndex).toBeGreaterThan(stateIndex);
    expect(timeIndex).toBeGreaterThan(timeGuardIndex);
    expect(noticeIndex).toBeGreaterThan(timeIndex);
    expect(refreshIndex).toBeGreaterThan(noticeIndex);
    expect(toolbar.split('style={{ width: 160 }}').length - 1).toBe(2);
    expect(toolbar).not.toContain('style={{ width: 200 }}');
    expect(toolbar).not.toContain('appearance="toolbar"');
    expect(toolbar).toContain('whitespace-nowrap');
    expect(toolbar).toContain('shrink-0');
    expect(toolbar).not.toContain('flex-nowrap');
    expect(toolbar).not.toContain("t('monitor.search.searchCriteria')");
    expect(toolbar).not.toContain('<KeywordSearch');
    expect(toolbar).not.toContain("t('monitor.events.searchAlertContent')");
    expect(toolbar).not.toContain("t('monitor.events.myAlert')");
    expect(table).toContain('<SearchActionBar');
    expect(table).toContain("t('monitor.events.searchAlertContent')");
    expect(table).toContain("t('monitor.events.myAlert')");
    expect(source.indexOf("t('monitor.events.searchAlertContent')")).toBeGreaterThan(source.indexOf('alertStyle.chartWrapper'));
  });
});
