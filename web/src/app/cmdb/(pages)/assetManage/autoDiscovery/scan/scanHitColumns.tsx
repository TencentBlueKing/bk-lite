import type { ReactNode } from 'react';
import { Tag } from 'antd';
import {
  displayValue,
  hitConfidence,
  hitIsCmdbManaged,
  hitIsMonitorManaged,
  hitSoid,
  isScanMiddlewareType,
  snapshotText,
  type ScanHitItem,
} from './scanHits';

const infoClass = '!m-0 !rounded !border-[var(--color-border-2)] !bg-[var(--color-fill-1)] !px-1.5 !text-xs !text-[var(--color-text-2)]';
const modelClass = '!m-0 !rounded !border-0 !bg-[color-mix(in_srgb,var(--color-primary)_10%,transparent)] !px-1.5 !text-xs !text-[var(--color-primary)]';

const column = (title: string, key: string, read: (item: ScanHitItem) => ReactNode) => ({
  title,
  key,
  render: (_: unknown, item: ScanHitItem) => read(item),
});

const snapshotColumn = (title: string, key: string, ...fields: string[]) =>
  column(title, key, (item) => snapshotText(item, fields));

export function buildHitColumns(
  t: (key: string) => string,
  family: string,
  familyLabel: (modelId: string) => string
) {
  const confidenceLabels = {
    high: t('Scan.confidenceHigh'),
    medium: t('Scan.confidenceMedium'),
    low: t('Scan.confidenceLow'),
  };
  const managedFlag = (managed: boolean) => (
    <Tag
      className={`!m-0 !rounded !border-0 !px-1.5 !text-xs ${
        managed
          ? '!bg-[color-mix(in_srgb,var(--color-success)_14%,transparent)] !text-[var(--color-success)]'
          : '!bg-[var(--color-fill-2)] !text-[var(--color-text-3)]'
      }`}
    >
      {managed ? t('Scan.managed') : t('Scan.unmanaged')}
    </Tag>
  );
  const managed = [
    {
      ...column(t('Scan.cmdbManagedCol'), 'cmdb_managed', (item) => managedFlag(hitIsCmdbManaged(item))),
      width: 96,
    },
    {
      ...column(t('Scan.monitorManagedCol'), 'monitor_managed', (item) => managedFlag(hitIsMonitorManaged(item))),
      width: 96,
    },
  ];
  const host = {
    ...column(t('Scan.host'), 'host', (item) => (
      <span className="font-mono font-medium text-[var(--color-text-1)]">{item.host || '--'}</span>
    )),
    dataIndex: 'host',
  };
  const model = {
    title: t('Scan.model'),
    key: 'cmdb_model_id',
    dataIndex: 'cmdb_model_id',
    render: (value: string) => value || '--',
  };
  const port = column(t('Scan.port'), 'port', (item) => displayValue(item.port || item.snapshot?.port));
  const sysname = snapshotColumn(t('Scan.sysname'), 'sysname', 'sysname', 'inst_name');
  const soid = column(t('Scan.soid'), 'soid', (item) => {
    const value = hitSoid(item);
    return value ? <span className="font-mono text-xs text-[var(--color-text-2)]">{value}</span> : '--';
  });
  const confidence = column(t('Scan.confidence'), 'confidence', (item) => (
    <Tag className={infoClass}>{confidenceLabels[hitConfidence(item)]}</Tag>
  ));
  const credential = column(t('Scan.credential'), 'credential', (item) => {
    const label = item.credential_label || item.credential_id;
    return label ? <Tag className={infoClass}>{label}</Tag> : '--';
  });

  const familyColumns = () => {
    if (family === 'host') {
      return [
        snapshotColumn(t('Scan.hostname'), 'hostname', 'hostname'),
        snapshotColumn(t('Scan.osType'), 'osType', 'os_type'),
        snapshotColumn(t('Scan.osName'), 'osName', 'os_name'),
        snapshotColumn(t('Scan.osVersion'), 'osVersion', 'os_version'),
      ];
    }
    if (family === 'physcial_server') {
      return [
        snapshotColumn(t('Scan.serialNumber'), 'serial', 'serial_number'),
        snapshotColumn(t('Scan.uuid'), 'uuid', 'uuid'),
        model,
      ];
    }
    if (family === 'network') {
      return [
        sysname,
        column(t('Scan.deviceType'), 'deviceType', (item) => (
          <Tag className={modelClass}>{item.cmdb_model_id || snapshotText(item, ['device_type'])}</Tag>
        )),
        snapshotColumn(t('Scan.brand'), 'brand', 'brand'),
        snapshotColumn(t('Scan.modelName'), 'modelName', 'model'),
        soid,
      ];
    }
    if (family === 'middleware' || isScanMiddlewareType(family)) {
      return [
        port,
        snapshotColumn(t('Scan.version'), 'version', 'version'),
        model,
        snapshotColumn(
          t('Scan.middlewarePath'), 'middlewarePath',
          'conf_path', 'config_path', 'install_path', 'bin_path', 'nginx_path'
        ),
      ];
    }
    return [port, snapshotColumn(t('Scan.version'), 'version', 'version', 'db_version'), model];
  };

  const networkReason = column(t('Scan.unmatchReason'), 'reason', (item) => {
    const empty = item.unmatch_reason === 'empty_soid';
    return (
      <Tag
        className={`!m-0 !rounded !border-0 !px-1.5 !text-xs ${
          empty
            ? '!bg-[var(--color-fill-2)] !text-[var(--color-text-3)]'
            : '!bg-[color-mix(in_srgb,var(--color-warning)_14%,transparent)] !text-[var(--color-warning)]'
        }`}
      >
        {empty ? t('Scan.emptySoid') : t('Scan.unknownSoid')}
      </Tag>
    );
  });
  const databaseModel = column(t('Scan.model'), 'model', (item) => (
    <Tag className={modelClass}>{familyLabel(item.family_model_id || '') || item.family_model_id}</Tag>
  ));
  const databaseReason = column(t('Scan.unmatchReason'), 'reason', () => (
    <Tag className="!m-0 !rounded !border-0 !bg-[color-mix(in_srgb,var(--color-warning)_14%,transparent)] !px-1.5 !text-xs !text-[var(--color-warning)]">
      {t('Scan.credentialFailed')}
    </Tag>
  ));

  return {
    confidenceLabels,
    matchedColumns: [host, ...familyColumns(), confidence, ...managed, credential],
    networkUnmatchedColumns: [host, sysname, soid, credential, ...managed, networkReason],
    dbUnmatchedColumns: [host, port, databaseModel, ...managed, databaseReason],
  };
}
