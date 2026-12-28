import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import en from '@/app/monitor/locales/en.json';
import zh from '@/app/monitor/locales/zh.json';

const here = dirname(fileURLToPath(import.meta.url));

describe('监控视图指标选择占位词', () => {
  it('中英文都提供 monitor.views.selectMetric', () => {
    expect(zh.monitor.views.selectMetric).toBe('选择指标');
    expect(en.monitor.views.selectMetric).toBe('Select metric');
  });

  it('视图抽屉和指标页用这条文案，不回落到缺失 key', () => {
    const directoryControls = readFileSync(
      resolve(here, '../../../components/metric-views/directoryControls.tsx'),
      'utf8',
    );

    expect(directoryControls).toContain("placeholder={t('monitor.views.selectMetric')}");
    expect(directoryControls).not.toContain('common.searchPlaceHolder');
  });
});
