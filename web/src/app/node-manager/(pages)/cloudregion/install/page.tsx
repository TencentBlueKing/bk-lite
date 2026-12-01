'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, Drawer, Modal, Space, Tabs, message } from 'antd';
import type { TableProps } from 'antd';
import dayjs, { type Dayjs } from 'dayjs';
import CustomTable from '@/components/custom-table';
import PermissionWrapper from '@/components/permission';
import SearchCombination from '@/components/search-combination';
import type { FieldConfig, SearchFilters } from '@/components/search-combination/types';
import { useTranslation } from '@/utils/i18n';
import usePermissions from '@/hooks/usePermissions';
import useCloudId from '@/app/node-manager/hooks/useCloudRegionId';
import useControllerApi from '@/app/node-manager/api/useControllerApi';
import useNodeApi from '@/app/node-manager/api/useNodeApi';
import MainLayout from '../mainlayout/layout';
import ControllerInstall from '../node/controllerInstall';
import RetryInstallModal from '../node/controllerInstall/installing/retryInstallModal';
import { saveBlobAsFile } from '../node/controllerInstall/installConfig/bulkInstall';
import type { ModalRef } from '@/app/node-manager/types';
import type {
  InstallPageBulkAttempt,
  InstallPageBulkBatch,
  InstallPageManualHost,
  InstallPageManualRecord,
  InstallPageRemoteNode,
  InstallPageRemoteTask,
  RetryInstallParams
} from '@/app/node-manager/types/controller';
import AdjustBatchModal, { type AdjustPackageOption } from './adjustBatchModal';

type InstallTab = 'remote' | 'manual' | 'bulk';
type TimeRange = [Dayjs, Dayjs] | null;

interface DeliveryFilter {
  os: string;
  version: string;
  ip: string;
  created: TimeRange;
}

type RemoteFilter = DeliveryFilter & { type: string };
type ManualFilter = DeliveryFilter & { architecture: string };
type BulkFilter = DeliveryFilter & { status: string; expires: TimeRange };

const emptyDelivery = (): DeliveryFilter => ({
  os: '',
  version: '',
  ip: '',
  created: null
});

const rangeValue = (range: TimeRange) =>
  range ? `${range[0].format('YYYY-MM-DD')} ~ ${range[1].format('YYYY-MM-DD')}` : undefined;

const filterText = (filters: SearchFilters, name: string) => {
  const value = filters[name]?.at(-1)?.value;
  return typeof value === 'string' ? value.trim() : '';
};

const filterRange = (filters: SearchFilters, name: string): TimeRange => {
  const [start, end] = filterText(filters, name).split(' ~ ');
  if (!start || !end) {
    return null;
  }
  const from = dayjs(start);
  const to = dayjs(end);
  return from.isValid() && to.isValid() ? [from, to] : null;
};

const choiceField = (
  name: string,
  label: string,
  value: string,
  options: Array<{ id: string; name: string }>
): FieldConfig => ({
  name,
  label,
  lookup_expr: 'eq',
  value: value || undefined,
  options
});

const rangeField = (name: string, label: string, value: TimeRange): FieldConfig => ({
  name,
  label,
  lookup_expr: 'range',
  value: rangeValue(value)
});

const textField = (name: string, label: string, value: string): FieldConfig => ({
  name,
  label,
  lookup_expr: 'exact',
  value: value || undefined
});

const RETRYABLE_STATUSES = new Set(['error', 'timeout', 'cancelled']);
const ADJUSTABLE_STATUSES = new Set(['active', 'expired']);
const PAGE_SIZE_OPTIONS = ['20', '50', '100'];

const formatTime = (value?: string) => {
  if (!value) {
    return '';
  }
  const parsed = dayjs(value);
  return parsed.isValid() ? parsed.format('YYYY-MM-DD HH:mm:ss') : value;
};

const osLabel = (os: string, linux: string, windows: string) =>
  os
    .split(',')
    .filter(Boolean)
    .map((item) => (item === 'linux' ? linux : item === 'windows' ? windows : item))
    .join(',');

const stepSummary = (result: unknown) => {
  if (!result || typeof result !== 'object') {
    return '';
  }
  const value = result as {
    failure?: { message?: string };
    steps?: Array<{ action?: string; status?: string; message?: string }>;
  };
  const steps = Array.isArray(value.steps)
    ? value.steps
      .map((step) => [step.action, step.status, step.message].filter(Boolean).join(' '))
      .filter(Boolean)
    : [];
  const failure = value.failure?.message || '';
  return [...steps, failure].filter(Boolean).join('；');
};

const LIST_SCROLL = { x: 'max-content' as const, y: 'calc(100vh - 520px)' };
const DETAIL_SCROLL = { x: 'max-content' as const, y: 'auto' as const };

const InstallPage = () => {
  const { t } = useTranslation();
  const cloudId = useCloudId();
  const { hasPermission } = usePermissions();
  const canInstall = hasPermission(['InstallController']);
  const canEdit = hasPermission(['Edit']);
  const {
    listInstallPageRemote,
    listInstallPageRemoteNodes,
    retryInstallPage,
    listInstallPageManual,
    listInstallPageManualHosts,
    listInstallPageBulk,
    listInstallPageBulkAttempts,
    adjustInstallPageBulk,
    copyBulkInstall,
    revokeBulkInstall,
    downloadBulkBootstrap
  } = useControllerApi();
  const { getPackages } = useNodeApi();
  const retryRef = useRef<ModalRef>(null);
  const [installing, setInstalling] = useState(false);
  const [tab, setTab] = useState<InstallTab>('remote');
  const [remoteFilter, setRemoteFilter] = useState<RemoteFilter>({ ...emptyDelivery(), type: '' });
  const [manualFilter, setManualFilter] = useState<ManualFilter>({ ...emptyDelivery(), architecture: '' });
  const [bulkFilter, setBulkFilter] = useState<BulkFilter>({ ...emptyDelivery(), status: '', expires: null });
  const [versionPackages, setVersionPackages] = useState<AdjustPackageOption[]>([]);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(false);
  const [remoteRows, setRemoteRows] = useState<InstallPageRemoteTask[]>([]);
  const [manualRows, setManualRows] = useState<InstallPageManualRecord[]>([]);
  const [bulkRows, setBulkRows] = useState<InstallPageBulkBatch[]>([]);
  const [detail, setDetail] = useState<{
    kind: InstallTab;
    id: number;
    taskType?: string;
  } | null>(null);
  const [detailPage, setDetailPage] = useState(1);
  const [detailPageSize, setDetailPageSize] = useState(20);
  const [detailTotal, setDetailTotal] = useState(0);
  const [detailLoading, setDetailLoading] = useState(false);
  const [remoteNodes, setRemoteNodes] = useState<InstallPageRemoteNode[]>([]);
  const [manualHosts, setManualHosts] = useState<InstallPageManualHost[]>([]);
  const [bulkAttempts, setBulkAttempts] = useState<InstallPageBulkAttempt[]>([]);
  const [adjustBatch, setAdjustBatch] = useState<InstallPageBulkBatch | null>(null);
  const [packages, setPackages] = useState<AdjustPackageOption[]>([]);
  const [adjusting, setAdjusting] = useState(false);
  const [reloadKey, setReloadKey] = useState(0);
  const apiRef = useRef({
    listInstallPageRemote,
    listInstallPageRemoteNodes,
    listInstallPageManual,
    listInstallPageManualHosts,
    listInstallPageBulk,
    listInstallPageBulkAttempts
  });
  apiRef.current = {
    listInstallPageRemote,
    listInstallPageRemoteNodes,
    listInstallPageManual,
    listInstallPageManualHosts,
    listInstallPageBulk,
    listInstallPageBulkAttempts
  };

  const linuxLabel = t('node-manager.cloudregion.Configuration.linux');
  const windowsLabel = t('node-manager.cloudregion.Configuration.windows');
  const packageLoader = useRef(getPackages);
  packageLoader.current = getPackages;

  const refresh = () => setReloadKey((value) => value + 1);

  const versionOptions = useMemo(
    () => [...new Set(versionPackages.map((item) => item.version).filter(Boolean))]
      .sort()
      .map((version) => ({ id: version, name: version })),
    [versionPackages]
  );

  const fieldConfigs = useMemo(() => {
    const osOptions = [
      { id: 'linux', name: linuxLabel },
      { id: 'windows', name: windowsLabel }
    ];
    const version = (os: string, value: string) => choiceField(
      'version',
      t('node-manager.cloudregion.installPage.version'),
      value,
      versionOptions.filter((item) => !os || versionPackages.some(
        (pkg) => pkg.version === item.id && (!pkg.os || pkg.os === os)
      ))
    );
    const created = (value: TimeRange) => rangeField(
      'created',
      t('node-manager.cloudregion.installPage.createdAt'),
      value
    );
    const ip = (label: string, value: string) => textField('ip', label, value);
    if (tab === 'manual') {
      return [
        created(manualFilter.created),
        choiceField('os', t('node-manager.cloudregion.Configuration.system'), manualFilter.os, osOptions),
        choiceField('architecture', t('node-manager.cloudregion.installPage.architecture'), manualFilter.architecture, [
          { id: 'x86_64', name: 'x86_64' },
          { id: 'arm64', name: 'arm64' }
        ]),
        version(manualFilter.os, manualFilter.version),
        ip(t('node-manager.cloudregion.installPage.ipPlaceholder'), manualFilter.ip)
      ];
    }
    if (tab === 'bulk') {
      return [
        created(bulkFilter.created),
        rangeField('expires', t('node-manager.cloudregion.installPage.expiresAt'), bulkFilter.expires),
        choiceField('os', t('node-manager.cloudregion.Configuration.system'), bulkFilter.os, osOptions),
        version(bulkFilter.os, bulkFilter.version),
        choiceField('status', t('node-manager.cloudregion.node.status'), bulkFilter.status, [
          { id: 'active', name: t('node-manager.cloudregion.node.bulkStatusActive') },
          { id: 'expired', name: t('node-manager.cloudregion.node.bulkStatusExpired') },
          { id: 'revoked', name: t('node-manager.cloudregion.node.bulkStatusRevoked') },
          { id: 'disabled', name: t('node-manager.cloudregion.node.bulkStatusDisabled') }
        ]),
        ip(t('node-manager.cloudregion.installPage.acceptedIp'), bulkFilter.ip)
      ];
    }
    return [
      created(remoteFilter.created),
      choiceField('type', t('node-manager.cloudregion.installPage.type'), remoteFilter.type, [
        { id: 'install', name: t('node-manager.cloudregion.installPage.typeInstall') },
        { id: 'uninstall', name: t('node-manager.cloudregion.installPage.typeUninstall') }
      ]),
      choiceField('os', t('node-manager.cloudregion.Configuration.system'), remoteFilter.os, osOptions),
      version(remoteFilter.os, remoteFilter.version),
      ip(t('node-manager.cloudregion.installPage.ipPlaceholder'), remoteFilter.ip)
    ];
  }, [bulkFilter, linuxLabel, manualFilter, remoteFilter, t, tab, versionOptions, versionPackages, windowsLabel]);

  const applyCombination = useCallback((filters: SearchFilters) => {
    setPage(1);
    if (tab === 'manual') {
      setManualFilter({
        os: filterText(filters, 'os'),
        version: filterText(filters, 'version'),
        ip: filterText(filters, 'ip'),
        created: filterRange(filters, 'created'),
        architecture: filterText(filters, 'architecture')
      });
      return;
    }
    if (tab === 'bulk') {
      setBulkFilter({
        os: filterText(filters, 'os'),
        version: filterText(filters, 'version'),
        ip: filterText(filters, 'ip'),
        created: filterRange(filters, 'created'),
        status: filterText(filters, 'status'),
        expires: filterRange(filters, 'expires')
      });
      return;
    }
    setRemoteFilter({
      type: filterText(filters, 'type'),
      os: filterText(filters, 'os'),
      version: filterText(filters, 'version'),
      ip: filterText(filters, 'ip'),
      created: filterRange(filters, 'created')
    });
  }, [tab]);

  useEffect(() => {
    let cancelled = false;
    Promise.resolve(packageLoader.current({ type: 'controller', object: 'Controller' }))
      .then((data) => {
        if (!cancelled) {
          setVersionPackages(Array.isArray(data) ? data : []);
        }
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    if (installing) {
      return undefined;
    }
    let cancelled = false;
    const params = {
      cloud_region_id: cloudId,
      page,
      page_size: pageSize
    };
    const timeParams = (range: TimeRange, from: string, to: string) =>
      range
        ? {
          [from]: range[0].startOf('day').format('YYYY-MM-DD HH:mm:ss'),
          [to]: range[1].endOf('day').format('YYYY-MM-DD HH:mm:ss')
        }
        : {};
    setLoading(true);
    const request =
      tab === 'remote'
        ? apiRef.current.listInstallPageRemote({
          ...params,
          type: remoteFilter.type || undefined,
          os: remoteFilter.os || undefined,
          package_version: remoteFilter.version || undefined,
          ip: remoteFilter.ip || undefined,
          ...timeParams(remoteFilter.created, 'created_from', 'created_to')
        })
        : tab === 'manual'
          ? apiRef.current.listInstallPageManual({
            ...params,
            os: manualFilter.os || undefined,
            cpu_architecture: manualFilter.architecture || undefined,
            package_version: manualFilter.version || undefined,
            ip: manualFilter.ip || undefined,
            ...timeParams(manualFilter.created, 'created_from', 'created_to')
          })
          : apiRef.current.listInstallPageBulk({
            ...params,
            os: bulkFilter.os || undefined,
            package_version: bulkFilter.version || undefined,
            status: bulkFilter.status || undefined,
            ip: bulkFilter.ip || undefined,
            ...timeParams(bulkFilter.created, 'created_from', 'created_to'),
            ...timeParams(bulkFilter.expires, 'expires_from', 'expires_to')
          });
    request
      .then((data) => {
        if (cancelled) {
          return;
        }
        setTotal(data?.count || 0);
        if (tab === 'remote') {
          setRemoteRows((data?.items || []) as InstallPageRemoteTask[]);
          return;
        }
        if (tab === 'manual') {
          setManualRows((data?.items || []) as InstallPageManualRecord[]);
          return;
        }
        setBulkRows((data?.items || []) as InstallPageBulkBatch[]);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [bulkFilter, cloudId, installing, manualFilter, page, pageSize, reloadKey, remoteFilter, tab]);

  useEffect(() => {
    if (!detail) {
      return undefined;
    }
    let cancelled = false;
    const params = {
      cloud_region_id: cloudId,
      page: detailPage,
      page_size: detailPageSize
    };
    setDetailLoading(true);
    const request =
      detail.kind === 'remote'
        ? apiRef.current.listInstallPageRemoteNodes(detail.id, params)
        : detail.kind === 'manual'
          ? apiRef.current.listInstallPageManualHosts(detail.id, params)
          : apiRef.current.listInstallPageBulkAttempts(detail.id, params);
    request
      .then((data) => {
        if (cancelled) {
          return;
        }
        setDetailTotal(data?.count || 0);
        if (detail.kind === 'remote') {
          setRemoteNodes((data?.items || []) as InstallPageRemoteNode[]);
          return;
        }
        if (detail.kind === 'manual') {
          setManualHosts((data?.items || []) as InstallPageManualHost[]);
          return;
        }
        setBulkAttempts((data?.items || []) as InstallPageBulkAttempt[]);
      })
      .catch(() => undefined)
      .finally(() => {
        if (!cancelled) {
          setDetailLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [cloudId, detail, detailPage, detailPageSize, reloadKey]);

  const openDetail = (next: { kind: InstallTab; id: number; taskType?: string }) => {
    setDetailPage(1);
    setDetail(next);
  };

  const changePage = (nextPage: number, nextSize: number) => {
    setPage(nextSize === pageSize ? nextPage : 1);
    setPageSize(nextSize);
  };

  const changeDetailPage = (nextPage: number, nextSize: number) => {
    setDetailPage(nextSize === detailPageSize ? nextPage : 1);
    setDetailPageSize(nextSize);
  };

  const pagination = {
    current: page,
    pageSize,
    total,
    showSizeChanger: true,
    pageSizeOptions: PAGE_SIZE_OPTIONS,
    onChange: changePage
  };

  const detailPagination = {
    current: detailPage,
    pageSize: detailPageSize,
    total: detailTotal,
    showSizeChanger: true,
    pageSizeOptions: PAGE_SIZE_OPTIONS,
    onChange: changeDetailPage
  };

  const statusText = useCallback(
    (status: string) => {
      const labels: Record<string, string> = {
        success: t('node-manager.cloudregion.installPage.statusSuccess'),
        error: t('node-manager.cloudregion.installPage.statusError'),
        timeout: t('node-manager.cloudregion.installPage.statusTimeout'),
        cancelled: t('node-manager.cloudregion.installPage.statusCancelled'),
        waiting: t('node-manager.cloudregion.installPage.statusWaiting'),
        running: t('node-manager.cloudregion.installPage.statusRunning'),
        installed: t('node-manager.cloudregion.installPage.installed'),
        incomplete: t('node-manager.cloudregion.installPage.incomplete'),
        active: t('node-manager.cloudregion.node.bulkStatusActive'),
        expired: t('node-manager.cloudregion.node.bulkStatusExpired'),
        revoked: t('node-manager.cloudregion.node.bulkStatusRevoked'),
        disabled: t('node-manager.cloudregion.node.bulkStatusDisabled'),
        installing: t('node-manager.cloudregion.node.bulkAttemptInstalling'),
        duplicate: t('node-manager.cloudregion.node.bulkAttemptDuplicate'),
        failed: t('node-manager.cloudregion.node.bulkAttemptFailed')
      };
      return labels[status] || status;
    },
    [t]
  );

  const copyBatch = async (row: InstallPageBulkBatch) => {
    const result = await copyBulkInstall(row.id);
    const command = result?.command ?? '';
    if (!command) {
      message.warning(t('node-manager.cloudregion.installPage.batchUnavailable'));
      return;
    }
    await navigator.clipboard.writeText(command);
    if (row.os === 'windows' && result.download?.filename) {
      const blob = await downloadBulkBootstrap(row.id);
      saveBlobAsFile(blob, result.download.filename);
    }
    message.success(t('common.copySuccess'));
  };

  const revokeBatch = (row: InstallPageBulkBatch) => {
    Modal.confirm({
      title: t('node-manager.cloudregion.node.bulkRevoke'),
      content: t('node-manager.cloudregion.node.bulkRevokeConfirm'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      onOk: async () => {
        await revokeBulkInstall(row.id);
        refresh();
      }
    });
  };

  const openAdjust = async (row: InstallPageBulkBatch) => {
    const data = await getPackages({
      os: row.os,
      type: 'controller',
      object: 'Controller'
    });
    setPackages(Array.isArray(data) ? data : []);
    setAdjustBatch(row);
  };

  const submitAdjust = async (values: {
    expires_in_days: number;
    max_success_count: number;
    package_id: number;
  }) => {
    if (!adjustBatch) {
      return;
    }
    setAdjusting(true);
    try {
      await adjustInstallPageBulk(adjustBatch.id, {
        cloud_region_id: cloudId,
        ...values
      });
      setAdjustBatch(null);
      refresh();
    } finally {
      setAdjusting(false);
    }
  };

  const submitRetry = async (params: RetryInstallParams) => {
    if (!detail) {
      return;
    }
    await retryInstallPage(detail.id, {
      ...params,
      cloud_region_id: cloudId
    });
  };

  const remoteColumns: TableProps<InstallPageRemoteTask>['columns'] = useMemo(
    () => [
      {
        title: t('node-manager.cloudregion.installPage.createdAt'),
        dataIndex: 'created_at',
        key: 'created_at',
        width: 176,
        render: (value: string) => <span className="block truncate">{formatTime(value)}</span>
      },
      {
        title: t('node-manager.cloudregion.installPage.createdBy'),
        dataIndex: 'created_by',
        key: 'created_by',
        width: 96
      },
      {
        title: t('node-manager.cloudregion.installPage.type'),
        dataIndex: 'type',
        key: 'type',
        width: 72,
        render: (value: string) =>
          value === 'uninstall'
            ? t('node-manager.cloudregion.installPage.typeUninstall')
            : t('node-manager.cloudregion.installPage.typeInstall')
      },
      {
        title: t('node-manager.cloudregion.Configuration.system'),
        dataIndex: 'os',
        key: 'os',
        width: 88,
        render: (value: string) => osLabel(value || '', linuxLabel, windowsLabel)
      },
      {
        title: t('node-manager.cloudregion.installPage.version'),
        dataIndex: 'package_version',
        key: 'package_version',
        width: 160
      },
      {
        title: t('node-manager.cloudregion.installPage.result'),
        key: 'result',
        width: 240,
        render: (_value, row) => (
          <span className="block truncate">
            {`${t('node-manager.cloudregion.installPage.success')} ${row.success_count} / ${t('node-manager.cloudregion.installPage.failure')} ${row.failure_count} / ${t('node-manager.cloudregion.installPage.running')} ${row.running_count}`}
          </span>
        )
      },
      {
        title: t('node-manager.cloudregion.installPage.actions'),
        key: 'actions',
        width: 72,
        render: (_value, row) => (
          <Button type="link" onClick={() => openDetail({ kind: 'remote', id: row.id, taskType: row.type })}>
            {t('node-manager.cloudregion.installPage.detail')}
          </Button>
        )
      }
    ],
    [linuxLabel, t, windowsLabel]
  );

  const manualColumns: TableProps<InstallPageManualRecord>['columns'] = useMemo(
    () => [
      {
        title: t('node-manager.cloudregion.installPage.createdAt'),
        dataIndex: 'created_at',
        key: 'created_at',
        width: 168,
        render: (value: string) => <span className="block truncate">{formatTime(value)}</span>
      },
      {
        title: t('node-manager.cloudregion.installPage.createdBy'),
        dataIndex: 'created_by',
        key: 'created_by',
        width: 88
      },
      {
        title: t('node-manager.cloudregion.Configuration.system'),
        dataIndex: 'os',
        key: 'os',
        width: 80,
        render: (value: string) => osLabel(value || '', linuxLabel, windowsLabel)
      },
      {
        title: t('node-manager.cloudregion.installPage.architecture'),
        dataIndex: 'cpu_architecture',
        key: 'cpu_architecture',
        width: 72
      },
      {
        title: t('node-manager.cloudregion.installPage.version'),
        dataIndex: 'package_version',
        key: 'package_version',
        width: 140
      },
      {
        title: t('node-manager.cloudregion.installPage.hostCount'),
        dataIndex: 'host_count',
        key: 'host_count',
        width: 64
      },
      {
        title: t('node-manager.cloudregion.installPage.result'),
        key: 'result',
        width: 240,
        render: (_value, row) => (
          <span className="block truncate">
            {`${t('node-manager.cloudregion.installPage.waiting')} ${row.waiting_count} / ${t('node-manager.cloudregion.installPage.installed')} ${row.installed_count} / ${t('node-manager.cloudregion.installPage.incomplete')} ${row.incomplete_count}`}
          </span>
        )
      },
      {
        title: t('node-manager.cloudregion.installPage.actions'),
        key: 'actions',
        width: 64,
        render: (_value, row) => (
          <Button type="link" onClick={() => openDetail({ kind: 'manual', id: row.id })}>
            {t('node-manager.cloudregion.installPage.detail')}
          </Button>
        )
      }
    ],
    [linuxLabel, t, windowsLabel]
  );

  const bulkColumns: TableProps<InstallPageBulkBatch>['columns'] = [
    {
      title: t('node-manager.cloudregion.installPage.createdAt'),
      dataIndex: 'created_at',
      key: 'created_at',
      width: 168,
      render: (value: string) => <span className="block truncate">{formatTime(value)}</span>
    },
    {
      title: t('node-manager.cloudregion.installPage.createdBy'),
      dataIndex: 'created_by',
      key: 'created_by',
      width: 88
    },
    {
      title: t('node-manager.cloudregion.Configuration.system'),
      dataIndex: 'os',
      key: 'os',
      width: 80,
      render: (value: string) => osLabel(value || '', linuxLabel, windowsLabel)
    },
    {
      title: t('node-manager.cloudregion.installPage.version'),
      dataIndex: 'package_version',
      key: 'package_version',
      width: 136
    },
    {
      title: t('node-manager.cloudregion.installPage.accepted'),
      key: 'accepted',
      width: 72,
      render: (_value, row) => `${row.accepted_count} / ${row.max_success_count}`
    },
    {
      title: t('node-manager.cloudregion.installPage.expiresAt'),
      dataIndex: 'expires_at',
      key: 'expires_at',
      width: 168,
      render: (value: string) => <span className="block truncate">{formatTime(value)}</span>
    },
    {
      title: t('node-manager.cloudregion.node.status'),
      dataIndex: 'status',
      key: 'status',
      width: 72,
      render: (value: string) => statusText(value)
    },
    {
      title: t('node-manager.cloudregion.installPage.actions'),
      key: 'actions',
      width: 196,
      render: (_value, row) => (
          <Space size={8} wrap={false}>
            <Button type="link" onClick={() => openDetail({ kind: 'bulk', id: row.id })}>
              {t('node-manager.cloudregion.installPage.detail')}
            </Button>
            {canEdit ? (
              <PermissionWrapper requiredPermissions={['Edit']}>
                <Button type="link" onClick={() => copyBatch(row)}>
                  {t('node-manager.cloudregion.installPage.copy')}
                </Button>
              </PermissionWrapper>
            ) : null}
            {canEdit && ADJUSTABLE_STATUSES.has(row.status) ? (
              <PermissionWrapper requiredPermissions={['Edit']}>
                <Button type="link" onClick={() => revokeBatch(row)}>
                  {t('node-manager.cloudregion.installPage.revoke')}
                </Button>
              </PermissionWrapper>
            ) : null}
            {canEdit && ADJUSTABLE_STATUSES.has(row.status) ? (
              <PermissionWrapper requiredPermissions={['Edit']}>
                <Button type="link" onClick={() => openAdjust(row)}>
                  {t('node-manager.cloudregion.installPage.adjust')}
                </Button>
              </PermissionWrapper>
            ) : null}
          </Space>
      )
    }
  ];

  const remoteNodeColumns: TableProps<InstallPageRemoteNode>['columns'] = [
    { title: 'IP', dataIndex: 'ip', key: 'ip' },
    {
      title: t('node-manager.cloudregion.installPage.nodeName'),
      dataIndex: 'node_name',
      key: 'node_name'
    },
    {
      title: t('node-manager.cloudregion.Configuration.system'),
      dataIndex: 'os',
      key: 'os',
      render: (value: string) => osLabel(value || '', linuxLabel, windowsLabel)
    },
    {
      title: t('node-manager.cloudregion.installPage.username'),
      dataIndex: 'username',
      key: 'username'
    },
    {
      title: t('node-manager.cloudregion.installPage.port'),
      dataIndex: 'port',
      key: 'port'
    },
    {
      title: t('node-manager.cloudregion.node.status'),
      dataIndex: 'status',
      key: 'status',
      render: (value: string) => statusText(value)
    },
    {
      title: t('node-manager.cloudregion.installPage.steps'),
      key: 'steps',
      render: (_value, row) => stepSummary(row.result)
    },
    {
      title: t('node-manager.cloudregion.installPage.actions'),
      key: 'actions',
      render: (_value, row) =>
        canEdit && detail?.taskType === 'install' && RETRYABLE_STATUSES.has(row.status) ? (
          <PermissionWrapper requiredPermissions={['Edit']}>
            <Button
              type="link"
              onClick={() =>
                retryRef.current?.showModal({
                  type: 'retry',
                  task_id: detail.id,
                  task_node_id: row.task_node_id,
                  ip: row.ip,
                  node_name: row.node_name,
                  os: row.os,
                  username: row.username,
                  port: row.port,
                  winrm_scheme: row.winrm_scheme,
                  winrm_transport: row.winrm_transport,
                  winrm_cert_validation: row.winrm_cert_validation
                })
              }
            >
              {t('node-manager.cloudregion.installPage.retry')}
            </Button>
          </PermissionWrapper>
        ) : null
    }
  ];

  const manualHostColumns: TableProps<InstallPageManualHost>['columns'] = [
    { title: 'IP', dataIndex: 'ip', key: 'ip' },
    {
      title: t('node-manager.cloudregion.installPage.nodeName'),
      dataIndex: 'node_name',
      key: 'node_name'
    },
    {
      title: t('node-manager.cloudregion.node.status'),
      dataIndex: 'status',
      key: 'status',
      render: (value: string) => statusText(value)
    }
  ];

  const bulkAttemptColumns: TableProps<InstallPageBulkAttempt>['columns'] = [
    { title: 'IP', dataIndex: 'ip', key: 'ip' },
    {
      title: t('node-manager.cloudregion.installPage.nodeName'),
      dataIndex: 'node_name',
      key: 'node_name'
    },
    {
      title: t('node-manager.cloudregion.installPage.architecture'),
      dataIndex: 'cpu_architecture',
      key: 'cpu_architecture'
    },
    {
      title: t('node-manager.cloudregion.node.status'),
      dataIndex: 'status',
      key: 'status',
      render: (value: string) => statusText(value)
    },
    {
      title: t('node-manager.cloudregion.installPage.steps'),
      dataIndex: 'message',
      key: 'message'
    }
  ];

  if (installing) {
    return (
      <MainLayout>
        <ControllerInstall cancel={() => setInstalling(false)} />
      </MainLayout>
    );
  }

  return (
    <MainLayout>
      <div className="flex h-full min-h-0 w-full min-w-0 flex-col">
        <Tabs
          activeKey={tab}
          onChange={(key) => {
            setTab(key as InstallTab);
            setPage(1);
            setDetail(null);
          }}
          tabBarExtraContent={
            canInstall ? (
              <PermissionWrapper requiredPermissions={['InstallController']}>
                <Button type="primary" onClick={() => setInstalling(true)}>
                  {t('node-manager.cloudregion.node.installController')}
                </Button>
              </PermissionWrapper>
            ) : null
          }
          items={[
            { key: 'remote', label: t('node-manager.cloudregion.installPage.remoteTab') },
            { key: 'manual', label: t('node-manager.cloudregion.installPage.manualTab') },
            { key: 'bulk', label: t('node-manager.cloudregion.installPage.bulkTab') }
          ]}
        />
        <div className="mb-4 flex">
          <SearchCombination
            key={tab}
            fieldWidth={120}
            selectWidth={260}
            fieldConfigs={fieldConfigs}
            onChange={applyCombination}
          />
        </div>
        <div className="min-h-0 min-w-0 w-full flex-1">
          {tab === 'remote' ? (
            <CustomTable
              rowKey="id"
              size="small"
              loading={loading}
              columns={remoteColumns}
              dataSource={remoteRows}
              pagination={pagination}
              scroll={LIST_SCROLL}
            />
          ) : null}
          {tab === 'manual' ? (
            <CustomTable
              rowKey="id"
              size="small"
              loading={loading}
              columns={manualColumns}
              dataSource={manualRows}
              pagination={pagination}
              scroll={LIST_SCROLL}
            />
          ) : null}
          {tab === 'bulk' ? (
            <CustomTable
              rowKey="id"
              size="small"
              loading={loading}
              columns={bulkColumns}
              dataSource={bulkRows}
              pagination={pagination}
              scroll={LIST_SCROLL}
            />
          ) : null}
        </div>
      </div>
      <Drawer
        open={detail != null}
        width={880}
        title={t('node-manager.cloudregion.installPage.detail')}
        onClose={() => setDetail(null)}
      >
        {detail?.kind === 'manual' ? (
          <CustomTable
            rowKey="id"
            size="small"
            loading={detailLoading}
            columns={manualHostColumns}
            dataSource={manualHosts}
            pagination={detailPagination}
            scroll={DETAIL_SCROLL}
          />
        ) : null}
        {detail?.kind === 'bulk' ? (
          <CustomTable
            rowKey="id"
            size="small"
            loading={detailLoading}
            columns={bulkAttemptColumns}
            dataSource={bulkAttempts}
            pagination={detailPagination}
            scroll={DETAIL_SCROLL}
          />
        ) : null}
        {detail == null || detail.kind === 'remote' ? (
          <CustomTable
            rowKey="task_node_id"
            size="small"
            loading={detailLoading}
            columns={remoteNodeColumns}
            dataSource={remoteNodes}
            pagination={detailPagination}
            scroll={DETAIL_SCROLL}
          />
        ) : null}
      </Drawer>
      <RetryInstallModal
        ref={retryRef}
        onSuccess={refresh}
        submitRetry={submitRetry}
      />
      <AdjustBatchModal
        open={adjustBatch != null}
        batch={adjustBatch}
        packages={packages}
        confirmLoading={adjusting}
        onCancel={() => setAdjustBatch(null)}
        onSubmit={submitAdjust}
      />
    </MainLayout>
  );
};

export default InstallPage;
