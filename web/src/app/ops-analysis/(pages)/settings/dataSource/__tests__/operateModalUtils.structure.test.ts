import assert from 'node:assert/strict';
import { describe, it } from 'vitest';
import {
  SOURCE_TYPE_ELASTICSEARCH,
  SOURCE_TYPE_EXCEL,
  SOURCE_TYPE_MYSQL,
  SOURCE_TYPE_NATS,
  SOURCE_TYPE_POSTGRESQL,
  SOURCE_TYPE_PROMETHEUS,
  SOURCE_TYPE_REST_API,
  TABLE_CHART_TYPE,
  TABULAR_CHART_TYPES,
  buildConnectorPayload,
  buildHydratedDatasourceFormState,
  canSaveExcelWithoutNewFile,
  getDatasourceSourceFlags,
  getPreviewFieldNames,
  sourceShowsDeclaredParamTable,
  normalizeTabularChartTypes,
  resolveDatasourceFormChartTypes,
  resolvePreviewParams,
  validateParams,
} from '../operateModalUtils';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import { resolveDatasourceChartTypes } from '@/app/ops-analysis/components/widgetConfig/utils/tableSettingsBehavior';
import { getChartTypeList } from '@/app/ops-analysis/constants/common';

describe('getDatasourceSourceFlags', () => {
  it('marks nats as neither transform nor shared connection', () => {
    assert.deepEqual(getDatasourceSourceFlags(SOURCE_TYPE_NATS), {
      isNatsSource: true,
      isRestApiSource: false,
      isPrometheusSource: false,
      isElasticsearchSource: false,
      isDatabaseSource: false,
      isExcelSource: false,
      supportsTransform: false,
      supportsSharedConnection: false,
    });
  });

  it('marks rest and excel as transform sources', () => {
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_REST_API).supportsTransform, true);
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_EXCEL).supportsTransform, true);
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_MYSQL).supportsTransform, false);
  });

  it('marks mysql, postgresql and rest as shared-connection sources', () => {
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_MYSQL).supportsSharedConnection, true);
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_POSTGRESQL).supportsSharedConnection, true);
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_REST_API).supportsSharedConnection, true);
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_PROMETHEUS).supportsSharedConnection, false);
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_ELASTICSEARCH).supportsSharedConnection, true);
    assert.equal(getDatasourceSourceFlags(SOURCE_TYPE_ELASTICSEARCH).supportsTransform, false);
  });
});

describe('sourceShowsDeclaredParamTable', () => {
  it('shows the parameter table for prometheus and nats', () => {
    assert.equal(sourceShowsDeclaredParamTable(SOURCE_TYPE_PROMETHEUS), true);
    assert.equal(sourceShowsDeclaredParamTable(SOURCE_TYPE_NATS), true);
  });
});

describe('getPreviewFieldNames', () => {
  it('validates rest inline url and method', () => {
    assert.deepEqual(
      getPreviewFieldNames({
        sourceType: SOURCE_TYPE_REST_API,
        useSharedConnection: false,
      }),
      ['source_type', ['connection_config', 'url'], ['connection_config', 'method']],
    );
  });

  it('validates rest shared connection plus method', () => {
    assert.deepEqual(
      getPreviewFieldNames({
        sourceType: SOURCE_TYPE_REST_API,
        useSharedConnection: true,
      }),
      ['source_type', 'connection', ['connection_config', 'method']],
    );
  });

  it('adds prometheus range fields only for range queries', () => {
    assert.deepEqual(
      getPreviewFieldNames({
        sourceType: SOURCE_TYPE_PROMETHEUS,
        useSharedConnection: false,
        prometheusQueryType: 'instant',
      }),
      [
        'source_type',
        ['connection_config', 'url'],
        ['query_config', 'query'],
        ['query_config', 'query_type'],
      ],
    );
    assert.deepEqual(
      getPreviewFieldNames({
        sourceType: SOURCE_TYPE_PROMETHEUS,
        useSharedConnection: false,
        prometheusQueryType: 'range',
      }),
      [
        'source_type',
        ['connection_config', 'url'],
        ['query_config', 'query'],
        ['query_config', 'query_type'],
        ['query_config', 'time_range'],
        ['query_config', 'step'],
      ],
    );
  });

  it('validates elasticsearch inline url, index and query body', () => {
    assert.deepEqual(
      getPreviewFieldNames({
        sourceType: SOURCE_TYPE_ELASTICSEARCH,
        useSharedConnection: false,
        elasticsearchAuthType: 'api_key',
      }),
      [
        'source_type',
        ['connection_config', 'url'],
        ['connection_config', 'index'],
        ['query_config', 'body'],
        ['connection_config', 'api_key'],
      ],
    );
  });

  it('falls back to source_type for nats', () => {
    assert.deepEqual(
      getPreviewFieldNames({
        sourceType: SOURCE_TYPE_NATS,
        useSharedConnection: false,
      }),
      ['source_type'],
    );
  });
});

describe('buildHydratedDatasourceFormState', () => {
  it('fills create defaults including selected group', () => {
    const state = buildHydratedDatasourceFormState(undefined, {
      selectedGroupId: 7,
      createId: () => 'id-1',
    });
    assert.equal(state.formValues.source_type, undefined);
    assert.deepEqual(state.formValues.groups, [7]);
    assert.deepEqual(state.params, []);
    assert.deepEqual(state.schemaFields, []);
    assert.equal(state.excelPreview, null);
  });

  it('masks prometheus secrets and keeps an empty chart type list', () => {
    const state = buildHydratedDatasourceFormState(
      {
        id: 3,
        created_at: '',
        updated_at: '',
        created_by: '',
        updated_by: '',
        domain: '',
        updated_by_domain: '',
        name: 'prom',
        desc: '',
        source_type: SOURCE_TYPE_PROMETHEUS,
        connection_config: {
          url: 'http://prom',
          auth_type: 'basic',
          password: 'secret',
          token: 'tok',
        },
        query_config: { query: 'up', query_type: 'range', time_range: 120 },
        params: [],
        chart_type: [],
        namespaces: [],
      },
      { createId: () => 'id-1' },
    );
    const connectionConfig = state.formValues.connection_config as Record<string, unknown>;
    assert.equal(connectionConfig.password, '******');
    assert.equal(connectionConfig.token, '******');
    assert.deepEqual(state.formValues.chart_type, []);
    assert.ok(state.params.length > 0);
  });

  it('restores excel imported preview and falls back from unsupported chart types to table', () => {
    const state = buildHydratedDatasourceFormState(
      {
        id: 4,
        created_at: '',
        updated_at: '',
        created_by: '',
        updated_by: '',
        domain: '',
        updated_by_domain: '',
        name: 'excel',
        desc: '',
        source_type: SOURCE_TYPE_EXCEL,
        query_config: {
          imported_items: [{ a: 1 }],
          imported_count: 1,
          imported_fields: [{ key: 'a', title: 'A', value_type: 'number' }],
        },
        params: [],
        chart_type: ['topologyMap'],
        namespaces: [],
        field_schema: [{ key: 'a', title: 'A', value_type: 'number' }],
      },
      { createId: () => 'schema-1' },
    );
    assert.deepEqual(state.formValues.chart_type, [TABLE_CHART_TYPE]);
    assert.equal(state.excelPreview?.count, 1);
    assert.equal(state.schemaFields[0]?.id, 'schema-1');
  });

  it('hydrates elasticsearch like other tabular sources', () => {
    const state = buildHydratedDatasourceFormState(
      {
        id: 8,
        created_at: '',
        updated_at: '',
        created_by: '',
        updated_by: '',
        domain: '',
        updated_by_domain: '',
        name: 'es',
        desc: '',
        source_type: SOURCE_TYPE_ELASTICSEARCH,
        query_config: {
          time_field: '@timestamp',
          body: { size: 10, query: { match_all: {} } },
        },
        params: [],
        chart_type: ['pie', 'table'],
        namespaces: [],
      },
      { createId: () => 'id-1' },
    );
    const queryConfig = state.formValues.query_config as Record<string, unknown>;
    assert.equal(queryConfig.time_field, undefined);
    assert.deepEqual(state.formValues.chart_type, ['pie', 'table']);
    assert.deepEqual(state.params, []);
  });
});

describe('tabular datasource chart selection', () => {
  for (const sourceType of [
    SOURCE_TYPE_REST_API,
    SOURCE_TYPE_MYSQL,
    SOURCE_TYPE_POSTGRESQL,
    SOURCE_TYPE_EXCEL,
    SOURCE_TYPE_ELASTICSEARCH,
  ]) {
    it(`preserves record-based chart selections through save and edit for ${sourceType}`, () => {
      for (const selected of [...TABULAR_CHART_TYPES.map((type) => [type]), [...TABULAR_CHART_TYPES]]) {
        const savedChartTypes = normalizeTabularChartTypes(selected);
        assert.deepEqual(savedChartTypes, selected);
        const state = buildHydratedDatasourceFormState({
          source_type: sourceType,
          chart_type: savedChartTypes,
        } as DatasourceItem);
        assert.deepEqual(state.formValues.chart_type, selected);
        for (const surface of ['dashboard', 'screen'] as const) {
          const available = resolveDatasourceChartTypes({
            chartTypes: savedChartTypes,
            chartTypeDefinitions: getChartTypeList(),
            surface,
          });
          assert.deepEqual(available.map((item) => item.value), selected);
        }
        const reportTypes = resolveDatasourceChartTypes({
          chartTypes: savedChartTypes,
          chartTypeDefinitions: getChartTypeList(),
          surface: 'report',
        });
        assert.deepEqual(reportTypes.map((item) => item.value), selected.filter((type) => ['table', 'eventTable'].includes(type)));
      }
    });
  }

  it('keeps an empty chart type list and excludes unsupported visualizations', () => {
    assert.deepEqual(normalizeTabularChartTypes(), []);
    assert.deepEqual(normalizeTabularChartTypes([]), []);
    assert.deepEqual(normalizeTabularChartTypes(['topologyMap', 'room3D']), ['table']);
    assert.deepEqual(normalizeTabularChartTypes(['topologyMap', 'cardList']), ['cardList']);
  });
});

describe('empty chart types stay option-only through save and edit', () => {
  const sourceTypes = [
    SOURCE_TYPE_NATS,
    SOURCE_TYPE_REST_API,
    SOURCE_TYPE_MYSQL,
    SOURCE_TYPE_POSTGRESQL,
    SOURCE_TYPE_EXCEL,
    SOURCE_TYPE_ELASTICSEARCH,
    SOURCE_TYPE_PROMETHEUS,
  ] as const;

  for (const sourceType of sourceTypes) {
    it(`keeps empty chart types for ${sourceType}`, () => {
      const savedChartTypes = resolveDatasourceFormChartTypes(sourceType, []);
      assert.deepEqual(savedChartTypes, []);
      const state = buildHydratedDatasourceFormState({
        source_type: sourceType,
        chart_type: savedChartTypes,
      } as DatasourceItem);
      assert.deepEqual(state.formValues.chart_type, []);
    });

    it(`keeps selected chart types for ${sourceType}`, () => {
      const selected = sourceType === SOURCE_TYPE_PROMETHEUS ? ['line', 'table'] : ['pie', 'table'];
      const savedChartTypes = resolveDatasourceFormChartTypes(sourceType, selected);
      assert.deepEqual(savedChartTypes, selected);
      const state = buildHydratedDatasourceFormState({
        source_type: sourceType,
        chart_type: savedChartTypes,
      } as DatasourceItem);
      assert.deepEqual(state.formValues.chart_type, selected);
    });
  }
});

describe('canSaveExcelWithoutNewFile', () => {
  it('requires a new file on create', () => {
    assert.equal(
      canSaveExcelWithoutNewFile({ isEdit: false, hasLegacyImported: true }),
      false,
    );
  });

  it('allows edit when a previous successful import exists', () => {
    assert.equal(
      canSaveExcelWithoutNewFile({
        isEdit: true,
        hasLegacyImported: false,
        excelStatus: 'ready',
      }),
      true,
    );
    assert.equal(
      canSaveExcelWithoutNewFile({
        isEdit: true,
        hasLegacyImported: false,
        excelStatus: 'failed',
        hasSavedSource: true,
      }),
      true,
    );
    assert.equal(
      canSaveExcelWithoutNewFile({
        isEdit: true,
        hasLegacyImported: false,
        excelStatus: 'needs_upload',
      }),
      false,
    );
  });
});

describe('validateParams for declared datasources', () => {
  const param = (name: string, type: string) => ({
    id: name,
    name,
    alias_name: name,
    type,
    filterType: 'params' as const,
    value:
      type === 'timeRange'
        ? 60
        : type === 'dateRange'
          ? { rangeType: 'last_7_days' }
          : 'x',
  });

  it('允许选填和未声明必填的固定参数留空', () => {
    const fixed = { ...param('host', 'string'), filterType: 'fixed' as const };
    const result = validateParams([
      { ...fixed, required: false, value: '' },
      { ...fixed, name: 'limit', type: 'number', value: null },
      { ...fixed, name: 'date', type: 'date', value: undefined },
      { ...fixed, name: 'period', type: 'dateRange', value: null },
    ]);
    assert.equal(result.isValid, true);
    assert.deepEqual(result.missingFixedParams, []);
  });

  it('requires fixed values at save time but lets a component supply other required values', () => {
    const fixed = { ...param('host', 'string'), filterType: 'fixed' as const, required: true };
    const missing = validateParams([
      { ...fixed, value: '  ' },
      { ...fixed, name: 'period', type: 'dateRange', value: null },
      { ...fixed, name: 'region', filterType: 'filter', value: '' },
    ]);
    assert.equal(missing.isValid, false);
    assert.deepEqual(missing.missingFixedParams.map(({ name }) => name), ['host', 'period']);
    assert.equal(validateParams([
      { ...fixed, name: 'enabled', type: 'boolean', value: false },
      { ...fixed, name: 'limit', type: 'number', value: 0 },
      { ...fixed, name: 'period', type: 'dateRange', filterType: 'params', value: null },
    ]).isValid, true);
  });

  it('allows one english range on mysql and rejects a second range or a chinese name', () => {
    assert.equal(
      validateParams([param('bill_date', 'dateRange')], { sourceType: SOURCE_TYPE_MYSQL }).isValid,
      true,
    );
    assert.equal(
      validateParams(
        [param('bill_date', 'dateRange'), param('created_at', 'timeRange')],
        { sourceType: SOURCE_TYPE_MYSQL },
      ).hasTooManyRanges,
      true,
    );
    assert.equal(
      validateParams([param('账单日期', 'string')], { sourceType: SOURCE_TYPE_POSTGRESQL }).isValid,
      false,
    );
  });

  it('names invalid URL params after the URL params field', () => {
    const labels: Record<string, string> = {
      'dataSource.urlParams': 'URL 参数',
      'dataSource.queryParams': '查询参数',
      'dataSource.jsonObjectRequired': '请输入合法的 JSON 对象',
    };
    assert.throws(
      () => buildConnectorPayload(
        {
          source_type: SOURCE_TYPE_REST_API,
          connection_mode: 'inline',
          connection_config: { url: 'http://127.0.0.1', method: 'GET' },
          query_config: { paramsText: 'not-json', bodyText: '' },
        },
        { t: (key: string) => labels[key] ?? key },
      ),
      (error: unknown) => (error as Error).message === 'URL 参数请输入合法的 JSON 对象',
    );
  });

  it('resolves a relative date range in the supplied timezone before preview', () => {
    const [resolved] = resolvePreviewParams(
      [param('bill', 'dateRange')],
      { referenceNow: '2026-11-26T16:30:00Z', timezone: 'Asia/Shanghai' },
    );
    assert.deepEqual(resolved.value, ['2026-11-21', '2026-11-27']);
  });

  it('allows a chinese excel column and still rejects condition filters', () => {
    assert.equal(
      validateParams([param('账单日期', 'dateRange')], { sourceType: SOURCE_TYPE_EXCEL }).isValid,
      true,
    );
    assert.equal(
      validateParams([param('账单日期', 'conditionFilter')], { sourceType: SOURCE_TYPE_EXCEL }).hasConditionFilter,
      true,
    );
  });
});
