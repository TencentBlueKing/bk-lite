import assert from 'node:assert/strict';
import { describe, it } from 'vitest';
import zh from '../../../../locales/zh.json';
import en from '../../../../locales/en.json';
import {
  buildConnectorPayload,
  createDefaultTransformConfig,
  isLegacyEnabledPython,
  shouldCreateLibraryConnectionFromForm,
  transformConfigForSourceType,
  transformQueryValidationMessageKey,
} from '../operateModalUtils';

const leftoverTransform = {
  enabled: true,
  language: 'python' as const,
  script: 'def transform(rows, params): return rows',
};

describe('legacy python query validation', () => {
  const script = '  def transform(rows, params):\n    return rows\n  ';

  it('asks to switch when an enabled saved script has no query', () => {
    assert.equal(isLegacyEnabledPython({ enabled: true, script, query: '  ' }), true);
    assert.equal(
      transformQueryValidationMessageKey({ enabled: true, script, query: '' }),
      'dataSource.transform.switchToQuery',
    );
  });

  it('stops treating it as leftover once a query is entered, and returns when the query is cleared', () => {
    assert.equal(
      transformQueryValidationMessageKey({
        enabled: true,
        script,
        query: 'SELECT city FROM rows',
      }),
      null,
    );
    assert.equal(
      transformQueryValidationMessageKey({ enabled: true, script, query: '   ' }),
      'dataSource.transform.switchToQuery',
    );
  });

  it('uses the empty-query message for a new transform and stays quiet when the switch is off', () => {
    assert.equal(isLegacyEnabledPython({ enabled: false, script }), false);
    assert.equal(
      transformQueryValidationMessageKey({ enabled: true, query: '', script: '' }),
      'dataSource.transform.queryRequired',
    );
    assert.equal(
      transformQueryValidationMessageKey({ enabled: false, script, query: '' }),
      null,
    );
  });
});

describe('query transform copy', () => {
  it('does not prefill SELECT * FROM rows into the saved query', () => {
    assert.equal(createDefaultTransformConfig({ enabled: true }).query, '');
  });

  it('uses the confirmed editor and placeholder wording', () => {
    assert.equal(zh.dataSource.transform.queryRequired, '请输入查询语句');
    assert.equal(en.dataSource.transform.queryRequired, 'Enter a query');
    assert.equal(
      zh.dataSource.transform.switchToQuery,
      '请改用查询语句。已保存的 Python 转换不再执行。',
    );
    assert.equal(
      en.dataSource.transform.switchToQuery,
      'Switch to a query. The saved Python transform no longer runs.',
    );
    assert.equal(
      zh.dataSource.transform.helpBatch,
      '对当前这批数据写 SQL，临时表名是 rows。查询结果会替换原来的表。',
    );
    assert.equal(
      en.dataSource.transform.helpBatch,
      'Write SQL against this batch of data. The temporary table is named rows. The query result replaces the original table.',
    );
    assert.equal(
      zh.dataSource.transform.placeholder,
      '-- 临时表：rows\n-- 查询结果会替换原来的表；最多 10000 行 / 5 秒\nSELECT * FROM rows',
    );
    assert.equal(
      en.dataSource.transform.placeholder,
      '-- Temporary table: rows\n-- The result replaces the original table; 10,000 rows max / 5s\nSELECT * FROM rows',
    );
    assert.equal('queryLabel' in zh.dataSource.transform, false);
    assert.equal('helpTitle' in en.dataSource.transform, false);
  });
});

describe('transformConfigForSourceType', () => {
  it('keeps a leftover enabled python script so REST and Excel can ask the user to switch', () => {
    const rest = transformConfigForSourceType('rest_api', leftoverTransform);
    const excel = transformConfigForSourceType('excel', leftoverTransform);
    assert.equal(rest.enabled, true);
    assert.equal(rest.query, '');
    assert.equal(rest.script, leftoverTransform.script);
    assert.equal(excel.script, leftoverTransform.script);
  });

  it('keeps a query and drops the python script', () => {
    const config = transformConfigForSourceType('rest_api', {
      enabled: true,
      query: 'SELECT "姓名" FROM rows',
      script: leftoverTransform.script,
    });
    assert.deepEqual(config, {
      enabled: true,
      query: 'SELECT "姓名" FROM rows',
    });
  });

  it('disables leftover python transform for database and other types', () => {
    assert.deepEqual(transformConfigForSourceType('postgresql', leftoverTransform), {
      enabled: false,
      query: '',
    });
    assert.equal(transformConfigForSourceType('mysql', leftoverTransform).enabled, false);
    assert.equal(transformConfigForSourceType('prometheus', leftoverTransform).enabled, false);
    assert.equal(transformConfigForSourceType('elasticsearch', leftoverTransform).enabled, false);
    assert.equal(transformConfigForSourceType('nats', leftoverTransform).enabled, false);
  });
});

describe('buildConnectorPayload type-specific transform', () => {
  const t = (key: string) => key;

  it('strips enabled python transform when saving a postgresql source', () => {
    const payload = buildConnectorPayload(
      {
        source_type: 'postgresql',
        connection: 1,
        connection_mode: 'connection',
        query_config: { sql: 'SELECT 1', table: '' },
        transform_config: leftoverTransform,
      },
      { t },
    );
    assert.equal(payload.source_type, 'postgresql');
    assert.deepEqual(payload.transform_config, {
      enabled: false,
      query: '',
    });
  });

  it('does not invent a python template when saving a disabled REST transform', () => {
    const payload = buildConnectorPayload(
      {
        source_type: 'rest_api',
        connection_mode: 'inline',
        connection_config: {
          url: 'https://example.com/orders',
          method: 'GET',
          timeout: 10,
          headersText: '{}',
        },
        query_config: { response_path: '', paramsText: '{}', bodyText: '{}' },
        transform_config: { enabled: false, script: 'def transform(rows, params):\n    return rows\n' },
      },
      { t },
    );
    assert.deepEqual(payload.transform_config, { enabled: false, query: '' });
  });

  it('sends the query and not a python script when saving a REST source', () => {
    const payload = buildConnectorPayload(
      {
        source_type: 'rest_api',
        connection_mode: 'inline',
        connection_config: {
          url: 'https://example.com/orders',
          method: 'GET',
          timeout: 10,
          headersText: '{}',
        },
        query_config: { response_path: '', paramsText: '{}', bodyText: '{}' },
        transform_config: {
          enabled: true,
          query: 'SELECT "n" FROM rows',
          script: leftoverTransform.script,
        },
      },
      { t },
    );
    assert.equal(payload.source_type, 'rest_api');
    assert.deepEqual(payload.transform_config, {
      enabled: true,
      query: 'SELECT "n" FROM rows',
    });
  });

  it('clears leftover shared connection when saving excel/nats/prometheus', () => {
    const leftoverConnection = {
      connection: 9,
      connection_overrides: { path: 'orders', method: 'GET', timeout: 10 },
    };
    const excelPayload = buildConnectorPayload(
      {
        ...leftoverConnection,
        source_type: 'excel',
        connection_config: { filename: 'demo.xlsx' },
        query_config: {},
      },
      { t },
    );
    assert.equal(excelPayload.connection, null);
    assert.deepEqual(excelPayload.connection_overrides, {});

    const natsPayload = buildConnectorPayload(
      { ...leftoverConnection, source_type: 'nats' },
      { t },
    );
    assert.equal(natsPayload.connection, null);
    assert.deepEqual(natsPayload.connection_overrides, {});

    const prometheusPayload = buildConnectorPayload(
      {
        ...leftoverConnection,
        source_type: 'prometheus',
        connection_config: { url: 'http://prom.example', auth_type: 'none' },
        query_config: { query: 'up', query_type: 'instant' },
      },
      { t },
    );
    assert.equal(prometheusPayload.connection, null);
    assert.deepEqual(prometheusPayload.connection_overrides, {});
  });

  it('keeps elasticsearch query body on the datasource and overrides only the index', () => {
    const shared = buildConnectorPayload(
      {
        source_type: 'elasticsearch',
        connection: 4,
        connection_mode: 'connection',
        connection_overrides: { index: 'logs-today' },
        connection_config: { url: 'http://10.0.0.8:9200', index: 'logs' },
        query_config: {
          body: '{ "size": 20, "query": { "match_all": {} } }',
        },
        transform_config: leftoverTransform,
      },
      { t },
    );
    assert.equal(shared.connection, 4);
    assert.deepEqual(shared.connection_config, {});
    assert.deepEqual(shared.connection_overrides, { index: 'logs-today' });
    assert.deepEqual(shared.query_config.body, { size: 20, query: { match_all: {} } });
    assert.equal(shared.query_config.time_field, undefined);
    assert.equal(shared.transform_config.enabled, false);

    const inline = buildConnectorPayload(
      {
        source_type: 'elasticsearch',
        connection_mode: 'inline',
        connection_config: {
          url: 'https://10.0.0.8:9200',
          auth_type: 'api_key',
          api_key: 'id:secret',
          index: 'logs-*',
          timeout_seconds: 15,
        },
        query_config: { body: '{ "query": { "match_all": {} } }' },
      },
      { t },
    );
    assert.equal(inline.connection, null);
    assert.equal(inline.connection_config.auth_type, 'api_key');
    assert.equal(inline.connection_config.api_key, 'id:secret');
    assert.equal(inline.connection_config.index, 'logs-*');
    assert.equal(inline.connection_config.password, undefined);
  });
});

describe('shouldCreateLibraryConnectionFromForm', () => {
  it('creates a library connection for unsaved datasources', () => {
    assert.equal(shouldCreateLibraryConnectionFromForm(null, 'postgresql'), true);
  });

  it('creates a library connection when the saved source already has a public connection', () => {
    assert.equal(
      shouldCreateLibraryConnectionFromForm(
        { id: 1, source_type: 'rest_api', connection_id: 9 },
        'postgresql',
      ),
      true,
    );
  });

  it('creates a library connection when the form source type changed', () => {
    assert.equal(
      shouldCreateLibraryConnectionFromForm(
        { id: 1, source_type: 'rest_api' },
        'postgresql',
      ),
      true,
    );
  });

  it('extracts in place for a saved inline source of the same type', () => {
    assert.equal(
      shouldCreateLibraryConnectionFromForm(
        { id: 1, source_type: 'postgresql', connection: null, connection_id: null },
        'postgresql',
      ),
      false,
    );
  });
});
