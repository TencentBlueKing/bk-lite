import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';

import { describe, expect, it } from 'vitest';

import { COLLECT_INTERVAL_MIN_SECONDS, collectIntervalInputMin } from '../collectInterval';

describe('采集间隔下限', () => {
  it('产品下限是 10，模板自己更大的 min 保留', () => {
    expect(COLLECT_INTERVAL_MIN_SECONDS).toBe(10);
    expect(collectIntervalInputMin(30)).toBe(30);
    expect(collectIntervalInputMin(1)).toBe(10);
    expect(collectIntervalInputMin(undefined)).toBe(10);
  });

  it('渲染器按字段名 interval 使用这道下限，不改模板 default', () => {
    const source = readFileSync(
      resolve(process.cwd(), 'src/app/monitor/hooks/integration/useConfigRenderer.tsx'),
      'utf8'
    );
    expect(source).toContain('num < COLLECT_INTERVAL_MIN_SECONDS');
    expect(source).toContain('collectIntervalInputMin(widget_props.min)');
  });
});
