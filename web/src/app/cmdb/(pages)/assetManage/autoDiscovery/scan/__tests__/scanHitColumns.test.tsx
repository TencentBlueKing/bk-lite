import { expect, it } from 'vitest';
import { buildHitColumns } from '../scanHitColumns';
import type { ScanHitItem } from '../scanHits';

const columns = (family: string) => buildHitColumns((key) => key, family, (id) => id);

const row: ScanHitItem = {
  id: 1, host: 'asset', status: 'completed', protocol: '', soid: '',
  cmdb_model_id: '', credential_id: '', inst_uuid: '',
  snapshot: { inst_name: 'Sample', version: '', db_version: 'v2' },
};

it('设备展示名有回退，未匹配明细保留两种列顺序', () => {
  const { networkUnmatchedColumns, dbUnmatchedColumns } = columns('network');
  expect(networkUnmatchedColumns.map((col) => col.key)).toEqual([
    'host', 'sysname', 'soid', 'credential', 'cmdb_managed', 'monitor_managed', 'reason',
  ]);
  expect(dbUnmatchedColumns.map((col) => col.key)).toEqual([
    'host', 'port', 'model', 'cmdb_managed', 'monitor_managed', 'reason',
  ]);
  const name = networkUnmatchedColumns.find((col) => col.key === 'sysname');
  expect(name?.render('', row)).toBe('Sample');
});

it('仅数据库视图使用 db_version 作为版本缺省值', () => {
  const version = (family: string) =>
    columns(family).matchedColumns.find((col) => col.key === 'version')?.render('', row);
  expect(version('mysql')).toBe('v2');
  expect(version('middleware')).toBe('--');
  expect(version('nginx')).toBe('--');
});
