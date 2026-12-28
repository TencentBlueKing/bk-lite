import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('告警列表筛选占位', () => {
  it('级别和状态写进下拉 placeholder，顶部不再单独放搜索条件和字段名', () => {
    const source = readFileSync(resolve(here, '../page.tsx'), 'utf8');
    const start = source.indexOf('alertStyle.searchCondition');
    const toolbar = source.slice(start, source.indexOf('alertStyle.chartWrapper', start));

    expect(toolbar).toContain("placeholder={t('monitor.events.level')}");
    expect(toolbar).toContain("placeholder={t('monitor.events.state')}");
    expect(toolbar).toContain("aria-label={t('monitor.events.level')}");
    expect(toolbar).toContain("aria-label={t('monitor.events.state')}");
    expect(toolbar).not.toContain("t('monitor.search.searchCriteria')");
    expect(toolbar).not.toContain('<span');
    expect(toolbar).not.toContain("t('monitor.events.searchAlertContent')");
  });
});
