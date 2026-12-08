import { describe, expect, it } from 'vitest';

import en from '@/app/monitor/locales/en.json';
import zh from '@/app/monitor/locales/zh.json';
import {
  METRIC_CATALOG_IMPORT_MAX_SIZE,
  SAMPLE_METRIC_CATALOG,
  extractMetricCatalogItems,
  parseMetricCatalogText
} from '../metricCatalogImport';

describe('parseMetricCatalogText', () => {
  it('accepts a raw metrics array', () => {
    const parsed = parseMetricCatalogText(
      JSON.stringify(SAMPLE_METRIC_CATALOG.metrics)
    );
    expect(parsed.metrics).toHaveLength(2);
    expect(parsed.metrics[0].name).toBe('example_up');
  });

  it('accepts plugin-export shape with a metrics key', () => {
    const parsed = parseMetricCatalogText(
      JSON.stringify({
        plugin: 'ignored',
        metrics: SAMPLE_METRIC_CATALOG.metrics
      })
    );
    expect(parsed.metrics.map((item) => item.name)).toEqual([
      'example_up',
      'example_value'
    ]);
  });

  it('rejects invalid JSON', () => {
    expect(() => parseMetricCatalogText('{')).toThrow('invalid_json');
  });

  it('rejects empty catalogs', () => {
    expect(() => parseMetricCatalogText('{"metrics":[]}')).toThrow(
      'empty_metrics'
    );
  });

  it('rejects catalogs larger than the import limit', () => {
    const metrics = Array.from(
      { length: METRIC_CATALOG_IMPORT_MAX_SIZE + 1 },
      (_, index) => ({ name: `m_${index}` })
    );
    expect(() => parseMetricCatalogText(JSON.stringify(metrics))).toThrow(
      'too_many'
    );
  });
});

describe('extractMetricCatalogItems', () => {
  it('drops non-object rows', () => {
    expect(extractMetricCatalogItems(['x', { name: 'ok' }, 1])).toEqual([
      { name: 'ok' }
    ]);
  });
});

describe('metric catalog i18n', () => {
  it('keeps import/export copy in both locales', () => {
    const keys = [
      'importMetrics',
      'exportMetrics',
      'downloadSampleMetrics',
      'emptyMetricCatalog',
      'metricImportPreviewFailed',
      'metricImportFailed'
    ] as const;
    for (const key of keys) {
      expect(zh.monitor.integrations[key]).toBeTruthy();
      expect(en.monitor.integrations[key]).toBeTruthy();
    }
  });
});
