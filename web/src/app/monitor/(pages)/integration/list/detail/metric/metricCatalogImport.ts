export const METRIC_CATALOG_IMPORT_MAX_SIZE = 200;

export const SAMPLE_METRIC_CATALOG = {
  metrics: [
    {
      metric_group: 'Base',
      name: 'example_up',
      display_name: 'Example Up',
      query: 'example_up{__$labels__}',
      unit: 'none',
      data_type: 'Number',
      description: '1 when the collector is healthy.',
      dimensions: []
    },
    {
      metric_group: 'Base',
      name: 'example_value',
      display_name: 'Example Value',
      query: 'example_value{__$labels__}',
      unit: 'none',
      data_type: 'Number',
      description: 'Sample numeric metric.',
      dimensions: []
    }
  ]
};

export type MetricCatalogConflict = 'update_custom' | 'skip';

export interface MetricCatalogImportSkip {
  name: string;
  action?: string;
  code?: string;
  message?: string;
}

export interface MetricCatalogImportResult {
  dry_run?: boolean;
  created?: string[];
  updated?: string[];
  skipped?: MetricCatalogImportSkip[];
  groups_to_create?: string[];
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  Boolean(value) && typeof value === 'object' && !Array.isArray(value);

export const extractMetricCatalogItems = (
  raw: unknown
): Record<string, unknown>[] => {
  if (Array.isArray(raw)) {
    return raw.filter(isRecord);
  }
  if (isRecord(raw) && Array.isArray(raw.metrics)) {
    return raw.metrics.filter(isRecord);
  }
  return [];
};

export const parseMetricCatalogText = (
  text: string
): { metrics: Record<string, unknown>[] } => {
  let raw: unknown;
  try {
    raw = JSON.parse(text);
  } catch {
    throw new Error('invalid_json');
  }
  const metrics = extractMetricCatalogItems(raw);
  if (!metrics.length) {
    throw new Error('empty_metrics');
  }
  if (metrics.length > METRIC_CATALOG_IMPORT_MAX_SIZE) {
    throw new Error('too_many');
  }
  return { metrics };
};

export const downloadJsonFile = (filename: string, payload: unknown) => {
  const blob = new Blob([`${JSON.stringify(payload, null, 2)}\n`], {
    type: 'application/json;charset=utf-8'
  });
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
};

export const downloadSampleMetricCatalog = () => {
  downloadJsonFile('metrics-sample.json', SAMPLE_METRIC_CATALOG);
};
