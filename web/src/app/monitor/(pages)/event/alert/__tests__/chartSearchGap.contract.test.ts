import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));

describe('告警列表图表与搜索间隙', () => {
  it('分布图和下面的搜索表格分成两块工作面，中间留 12px', () => {
    const scss = readFileSync(resolve(here, '../index.module.scss'), 'utf8');
    const alarmList = scss.slice(scss.indexOf('.alarmList'), scss.indexOf('.searchCondition'));

    expect(alarmList).toContain('gap: 12px');
    expect(alarmList).toContain('border-radius: 8px');
    expect(alarmList).not.toContain('gap: 0');
    expect(alarmList).not.toContain('border-bottom: 1px solid var(--color-border)');
  });
});
