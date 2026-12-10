import { describe, expect, it } from 'vitest';

import {
  buildCmdbDetailOpenHref,
  mergeCmdbOpenFields,
  modelOpenFieldsFromCatalog,
  readCmdbInstanceOpenFields,
} from '../detailOpenHref';

describe('buildCmdbDetailOpenHref', () => {
  it('puts the instance name, model label and icon on the detail query', () => {
    const href = buildCmdbDetailOpenHref('baseInfo', 'inst-1', {
      modelId: 'host',
      instName: '本地演示-host-03',
      ipAddr: '10.0.0.8',
      modelName: '主机',
      icn: 'icons/cc-host_主机',
    });
    const query = new URL(href, 'http://localhost').searchParams;
    expect(query.get('inst_uuid')).toBe('inst-1');
    expect(query.get('inst_name')).toBe('本地演示-host-03');
    expect(query.get('ip_addr')).toBeNull();
    expect(query.get('model_id')).toBe('host');
    expect(query.get('model_name')).toBe('主机');
    expect(query.get('icn')).toBe('icons/cc-host_主机');
    expect(href.startsWith('/cmdb/assetData/detail/baseInfo?')).toBe(true);
  });

  it('falls back to ip_addr when the instance has no name, including change records', () => {
    const href = buildCmdbDetailOpenHref('changeRecords', ' inst-2 ', {
      modelId: 'host',
      ipAddr: '10.24.10.13',
    });
    const query = new URL(href, 'http://localhost').searchParams;
    expect(query.get('inst_name')).toBeNull();
    expect(query.get('ip_addr')).toBe('10.24.10.13');
    expect(query.get('model_id')).toBe('host');
    expect(href.startsWith('/cmdb/assetData/detail/changeRecords?')).toBe(true);
  });

  it('returns an empty href without a uuid', () => {
    expect(buildCmdbDetailOpenHref('baseInfo', '  ', { instName: 'web-1' })).toBe('');
  });
});

describe('cmdb detail display fields', () => {
  it('reads the name from the instance and does not let the catalog replace it', () => {
    const fields = mergeCmdbOpenFields(
      readCmdbInstanceOpenFields({
        model_id: 'host',
        inst_name: 'web-1',
        ip_addr: '10.0.0.1',
      }),
      { modelName: '主机' },
      modelOpenFieldsFromCatalog(
        [{ model_id: 'host', model_name: '目录主机', icn: 'cc-host' }],
        'host',
      ),
    );
    expect(fields).toEqual({
      modelId: 'host',
      instName: 'web-1',
      ipAddr: '10.0.0.1',
      modelName: '主机',
      icn: 'cc-host',
    });
  });

  it('reads name and icon aliases and skips an unknown model', () => {
    expect(readCmdbInstanceOpenFields({ name: 'alias', icon: 'cc-default' })).toEqual({
      modelId: '',
      instName: 'alias',
      ipAddr: '',
      modelName: '',
      icn: 'cc-default',
    });
    expect(modelOpenFieldsFromCatalog([], 'host')).toEqual({});
  });
});
