'use client';

import useLatestRef from '@/hooks/useLatestRef';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  message,
  Modal,
  Pagination,
  Popconfirm,
  Popover,
  Select,
  Space,
  Spin,
  Tabs,
  Tag,
  Tooltip,
} from 'antd';
import type { ColumnsType } from 'antd/es/table';
import { ExportOutlined, QuestionCircleOutlined, ReloadOutlined } from '@ant-design/icons';

import OperateDrawer from '@/components/operate-drawer';
import CustomTable from '@/components/custom-table';
import CompactEmptyState from '@/components/compact-empty-state';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import FilterToolbar from '@/components/filter-toolbar';
import KeywordSearch from '@/components/keyword-search';
import PermissionWrapper from '@/components/permission';
import ComplianceTag from '@/app/patch-manager/components/compliance-tag';
import SeverityTag from '@/app/patch-manager/components/severity-tag';
import usePatchManagerApi from '@/app/patch-manager/api';
import type {
  BaselineComplianceDetailsResponse,
  BaselineComplianceDistribution,
  BaselineComplianceHostDetail,
  BaselineComplianceHostObject,
  BaselineComplianceObjectsResponse,
  BaselineCompliancePatchDetail,
  BaselineCompliancePatchObject,
  BaselineCompliancePerspective,
  BaselineComplianceResultStatus,
} from '@/app/patch-manager/types';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useTranslation } from '@/utils/i18n';
import { useScreenAwareRouter } from '@/console-layout';
import {
  formatComplianceEvidence,
  getComplianceObjectBorderColor,
  getComplianceResultPresentation,
} from './presentation';
import styles from './index.module.scss';

interface BaselineSummary {
  id: number;
  name: string;
  bound_host_count?: number;
  can_assess?: boolean;
  assess_disabled_reason?: string;
}

interface BaselineComplianceDetailProps {
  open: boolean;
  baseline: BaselineSummary | null;
  initialStatus?: BaselineComplianceResultStatus;
  onClose: () => void;
  onRefresh?: () => void | Promise<void>;
}

type ComplianceDetailSource = BaselineComplianceHostDetail | BaselineCompliancePatchDetail;
type ComplianceDetailRow = ComplianceDetailSource & {
  evidence_display: string;
  reason_display: string;
  evaluated_at_display: string;
};

function ResultTag({ status }: { status: BaselineComplianceResultStatus }) {
  const { t } = useTranslation();
  const presentation = getComplianceResultPresentation(status, 'requirement');
  return (
    <Tag color={presentation.color} style={{ marginInlineEnd: 0 }}>
      {t(presentation.labelKey)}
    </Tag>
  );
}

function DistributionTags({ items }: { items: BaselineComplianceDistribution[] }) {
  const { t } = useTranslation();
  if (!items.length) return null;
  return (
    <Space size={[4, 4]} wrap>
      {items.map((item) => {
        const presentation = getComplianceResultPresentation(item.status, 'requirement');
        return (
          <Tag key={item.status} color={presentation.color} style={{ marginInlineEnd: 0 }}>
            {t(presentation.labelKey)} {item.count}
          </Tag>
        );
      })}
    </Space>
  );
}

export default function BaselineComplianceDetail({
  open,
  baseline,
  initialStatus,
  onClose,
  onRefresh,
}: BaselineComplianceDetailProps) {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const router = useScreenAwareRouter();
  const api = usePatchManagerApi();
  const apiRef = useLatestRef(api);
  const onRefreshRef = useLatestRef(onRefresh);
  const [perspective, setPerspective] = useState<BaselineCompliancePerspective>('host');
  const [objectsData, setObjectsData] = useState<BaselineComplianceObjectsResponse | null>(null);
  const [detailsData, setDetailsData] = useState<BaselineComplianceDetailsResponse | null>(null);
  const [objectsLoading, setObjectsLoading] = useState(false);
  const [detailsLoading, setDetailsLoading] = useState(false);
  const [assessing, setAssessing] = useState(false);
  const [objectSearch, setObjectSearch] = useState('');
  const [detailSearch, setDetailSearch] = useState('');
  const [appliedDetailSearch, setAppliedDetailSearch] = useState('');
  const [detailStatus, setDetailStatus] = useState<BaselineComplianceResultStatus>();
  const [selectedId, setSelectedId] = useState<number>();
  const [detailPage, setDetailPage] = useState(1);
  const [detailPageSize, setDetailPageSize] = useState(20);
  const [selectedDetailKeys, setSelectedDetailKeys] = useState<React.Key[]>([]);
  const [confirmRow, setConfirmRow] = useState<ComplianceDetailRow | null>(null);
  const [confirmRows, setConfirmRows] = useState<ComplianceDetailRow[]>([]);
  const [confirming, setConfirming] = useState(false);
  const [confirmErrors, setConfirmErrors] = useState<string[]>([]);
  const autoOpenedConfirmRef = useRef('');
  const selectedIdRef = useRef<number | undefined>(undefined);
  selectedIdRef.current = selectedId;
  const objectsRequestRef = useRef<AbortController | null>(null);
  const detailsRequestRef = useRef<AbortController | null>(null);
  const objectsRequestKeyRef = useRef('');
  const detailsRequestKeyRef = useRef('');
  const objectsGenerationRef = useRef(0);
  const detailsGenerationRef = useRef(0);

  const loadObjects = useCallback(async (force = false) => {
    if (!open || !baseline) return;
    const requestKey = `${baseline.id}:${perspective}`;
    if (
      !force
      && objectsRequestKeyRef.current === requestKey
      && objectsRequestRef.current
      && !objectsRequestRef.current.signal.aborted
    ) return;
    objectsRequestRef.current?.abort();
    const controller = new AbortController();
    objectsRequestRef.current = controller;
    objectsRequestKeyRef.current = requestKey;
    const generation = ++objectsGenerationRef.current;
    setObjectsLoading(true);
    try {
      const response = await apiRef.current.getBaselineComplianceObjects(
        baseline.id,
        {
          perspective,
          page: 1,
          page_size: -1,
        },
        { signal: controller.signal },
      );
      if (generation === objectsGenerationRef.current && !controller.signal.aborted) {
        setObjectsData(response);
        const pendingObject = initialStatus === 'pending_confirm'
          ? response.items.find((item) => (
            item.distribution?.some((entry) => entry.status === 'pending_confirm' && entry.count > 0)
          ))
          : undefined;
        if (initialStatus === 'pending_confirm' && !pendingObject) {
          setDetailStatus((current) => (current === 'pending_confirm' ? 'unknown' : current));
        }
        setSelectedId((current) => {
          if (current && response.items.some((item) => item.id === current)) return current;
          if (pendingObject) return pendingObject.id;
          return response.items[0]?.id;
        });
      }
    } catch {
      if (generation === objectsGenerationRef.current && !controller.signal.aborted) {
        setObjectsData(null);
        setSelectedId(undefined);
      }
    } finally {
      if (generation === objectsGenerationRef.current) {
        setObjectsLoading(false);
        objectsRequestRef.current = null;
        objectsRequestKeyRef.current = '';
      }
    }
  }, [baseline?.id, open, perspective, initialStatus]);

  const loadDetails = useCallback(async (force = false) => {
    if (!open || !baseline || !selectedId) {
      setDetailsData(null);
      return;
    }
    const requestKey = [
      baseline.id,
      perspective,
      selectedId,
      detailPage,
      detailPageSize,
      appliedDetailSearch,
      detailStatus || '',
    ].join(':');
    if (
      !force
      && detailsRequestKeyRef.current === requestKey
      && detailsRequestRef.current
      && !detailsRequestRef.current.signal.aborted
    ) return;
    detailsRequestRef.current?.abort();
    const controller = new AbortController();
    detailsRequestRef.current = controller;
    detailsRequestKeyRef.current = requestKey;
    const generation = ++detailsGenerationRef.current;
    setDetailsLoading(true);
    try {
      const response = await apiRef.current.getBaselineComplianceDetails(
        baseline.id,
        {
          perspective,
          selected_id: selectedId,
          page: detailPage,
          page_size: detailPageSize,
          search: appliedDetailSearch || undefined,
          status: detailStatus,
        },
        { signal: controller.signal },
      );
      if (generation === detailsGenerationRef.current && !controller.signal.aborted) {
        setDetailsData(response);
      }
    } catch {
      // 保留已展示的明细，让用户可以修改搜索条件或重试。
    } finally {
      if (generation === detailsGenerationRef.current) {
        setDetailsLoading(false);
        detailsRequestRef.current = null;
        detailsRequestKeyRef.current = '';
      }
    }
  }, [
    appliedDetailSearch,
    baseline?.id,
    detailPage,
    detailPageSize,
    detailStatus,
    open,
    perspective,
    selectedId,
  ]);

  useEffect(() => {
    void loadObjects();
  }, [loadObjects]);

  useEffect(() => {
    void loadDetails();
  }, [loadDetails]);

  useEffect(() => {
    if (open) return;
    objectsRequestRef.current?.abort();
    detailsRequestRef.current?.abort();
    setPerspective('host');
    setObjectsData(null);
    setDetailsData(null);
    setObjectSearch('');
    setDetailSearch('');
    setAppliedDetailSearch('');
    setDetailStatus(undefined);
    setSelectedId(undefined);
    setDetailPage(1);
    setSelectedDetailKeys([]);
    setConfirmRow(null);
    setConfirmRows([]);
    setConfirmErrors([]);
    autoOpenedConfirmRef.current = '';
  }, [open]);

  useEffect(() => {
    if (!open) return;
    setDetailStatus(initialStatus);
  }, [open, initialStatus]);

  useEffect(() => {
    setSelectedDetailKeys([]);
  }, [
    appliedDetailSearch,
    detailPage,
    detailPageSize,
    detailStatus,
    perspective,
    selectedId,
  ]);

  const statusOptions = useMemo(() => (
    (['satisfied', 'missing', 'not_applicable', 'pending_confirm', 'declined', 'unknown', 'pending', 'evaluating', 'failed'] as BaselineComplianceResultStatus[])
      .map((status) => ({
        value: status,
        label: t(`patchManager.baseline.complianceDetail.status.${status}`),
      }))
  ), [t]);

  const handlePerspectiveChange = (key: string) => {
    objectsRequestRef.current?.abort();
    detailsRequestRef.current?.abort();
    setObjectsData(null);
    setDetailsData(null);
    setPerspective(key as BaselineCompliancePerspective);
    setSelectedId(undefined);
    setDetailPage(1);
    setDetailStatus(undefined);
    setObjectSearch('');
    setDetailSearch('');
    setAppliedDetailSearch('');
  };

  const selectObject = (id: number) => {
    if (id === selectedIdRef.current) return;
    selectedIdRef.current = id;
    setDetailsData(null);
    setSelectedId(id);
    setDetailPage(1);
  };

  const refreshDrawer = async () => {
    await Promise.allSettled([loadObjects(true), loadDetails(true)]);
  };

  const refreshAll = async () => {
    await Promise.allSettled([
      refreshDrawer(),
      Promise.resolve(onRefreshRef.current?.()),
    ]);
  };

  const confirmRequirementId = (row: ComplianceDetailRow) => (
    perspective === 'host'
      ? (row as BaselineComplianceHostDetail).requirement_id
      : (selectedId as number)
  );

  const openConfirm = (row: ComplianceDetailRow) => {
    setConfirmErrors([]);
    setConfirmRows([row]);
    setConfirmRow(row);
  };

  const openBatchConfirm = () => {
    const rows = detailRows.filter((row) => row.can_confirm && selectedDetailKeys.includes(detailRowKey(row)));
    if (!rows.length) return;
    setConfirmErrors([]);
    setConfirmRows(rows);
    setConfirmRow(rows[0]);
  };

  const closeConfirm = () => {
    setConfirmRow(null);
    setConfirmRows([]);
    setConfirmErrors([]);
  };

  const submitConfirm = async (decision: 'install' | 'skip') => {
    if (!baseline || !confirmRows.length) return;
    if (decision === 'install' && confirmRows.some((row) => !row.has_manual_package)) {
      message.warning(t('patchManager.baseline.complianceDetail.confirmNeedPackage'));
      return;
    }
    setConfirming(true);
    try {
      const items = confirmRows
        .filter((row) => row.binding_id)
        .map((row) => ({
          binding_id: row.binding_id as number,
          requirement_id: confirmRequirementId(row),
        }));
      const result = items.length === 1
        ? await apiRef.current.confirmPatchDecision(baseline.id, { ...items[0], decision })
        : await apiRef.current.confirmPatchDecision(baseline.id, { decision, items });
      const failed = result.failed || 0;
      if (items.length > 1 && failed > 0) {
        setConfirmErrors((result.errors || []).map((item) => item.detail).filter(Boolean));
        message.warning(t('patchManager.baseline.complianceDetail.confirmBatchPartial', undefined, {
          succeeded: result.succeeded || 0,
          failed,
        }));
        await refreshAll();
        return;
      }
      message.success(
        items.length === 1
          ? (decision === 'install'
            ? t('patchManager.baseline.complianceDetail.confirmSuccessInstall')
            : t('patchManager.baseline.complianceDetail.confirmSuccessSkip'))
          : t('patchManager.baseline.complianceDetail.confirmBatchSuccess', undefined, {
            succeeded: result.succeeded || 0,
            failed: 0,
          }),
      );
      closeConfirm();
      setSelectedDetailKeys([]);
      if (detailStatus === 'pending_confirm') setDetailStatus(undefined);
      await refreshAll();
    } finally {
      setConfirming(false);
    }
  };

  const assessNow = async () => {
    if (!baseline) return;
    setAssessing(true);
    try {
      const result = await apiRef.current.assessBaseline(baseline.id);
      message.success(t('patchManager.baseline.assessCreated', undefined, { count: result.host_count || 0 }));
      await Promise.resolve(onRefreshRef.current?.());
    } finally {
      setAssessing(false);
    }
  };

  const commonColumns: ColumnsType<ComplianceDetailRow> = [
    {
      title: t('patchManager.baseline.complianceDetail.assessmentStatus'),
      dataIndex: 'status',
      width: 120,
      render: (status: BaselineComplianceResultStatus) => (
        <><ResultTag status={status} /></>
      ),
    },
    {
      title: t('patchManager.baseline.complianceDetail.evidence'),
      dataIndex: 'evidence_display',
      width: 180,
      ellipsis: true,
    },
    {
      title: t('patchManager.baseline.complianceDetail.reason'),
      dataIndex: 'reason_display',
      width: 190,
      ellipsis: true,
    },
    {
      title: t('patchManager.baseline.complianceDetail.assessedAt'),
      dataIndex: 'evaluated_at_display',
      width: 165,
    },
  ];

  const [assessmentStatusColumn, evidenceColumn, reasonColumn, assessedAtColumn] = commonColumns;
  const hostColumns: ColumnsType<ComplianceDetailRow> = [
    {
      title: t('patchManager.baseline.complianceDetail.patch'),
      dataIndex: 'identifier',
      width: 108,
      fixed: 'left',
    },
    {
      title: t('patchManager.severity'),
      dataIndex: 'severity',
      width: 95,
      render: (severity: BaselineComplianceHostDetail['severity']) => <><SeverityTag severity={severity} /></>,
    },
    {
      title: t('patchManager.baseline.description'),
      dataIndex: 'title',
      width: 210,
      ellipsis: true,
    },
    assessmentStatusColumn,
    evidenceColumn,
    reasonColumn,
    {
      title: t('patchManager.baseline.complianceDetail.requirement'),
      dataIndex: 'condition',
      width: 210,
      ellipsis: true,
    },
    assessedAtColumn,
    {
      title: t('patchManager.operation'),
      key: 'confirm',
      width: 130,
      fixed: 'right',
      render: (_: unknown, row: ComplianceDetailRow) => (
        row.can_confirm ? (
          <PermissionWrapper requiredPermissions={['Add']} permissionPath="/patch-manager/risk-pending">
            <Button type="link" size="small" onClick={() => openConfirm(row)}>
              {row.decision
                ? t('patchManager.baseline.complianceDetail.changeConfirm')
                : t('patchManager.baseline.complianceDetail.confirmInstall')}
            </Button>
          </PermissionWrapper>
        ) : null
      ),
    },
  ];

  const patchColumns: ColumnsType<ComplianceDetailRow> = [
    {
      title: t('patchManager.baseline.complianceDetail.host'),
      dataIndex: 'target_name',
      width: 150,
      ellipsis: true,
      fixed: 'left',
    },
    { title: 'IP', dataIndex: 'target_ip', width: 130 },
    ...commonColumns,
    {
      title: t('patchManager.operation'),
      key: 'confirm',
      width: 130,
      fixed: 'right',
      render: (_: unknown, row: ComplianceDetailRow) => (
        row.can_confirm ? (
          <PermissionWrapper requiredPermissions={['Add']} permissionPath="/patch-manager/risk-pending">
            <Button type="link" size="small" onClick={() => openConfirm(row)}>
              {row.decision
                ? t('patchManager.baseline.complianceDetail.changeConfirm')
                : t('patchManager.baseline.complianceDetail.confirmInstall')}
            </Button>
          </PermissionWrapper>
        ) : null
      ),
    },
  ];

  const normalizedObjectSearch = objectSearch.trim().toLocaleLowerCase();
  const objectItems = (objectsData?.items || []).filter((item) => {
    if (!normalizedObjectSearch) return true;
    if (perspective === 'host') {
      const host = item as BaselineComplianceHostObject;
      return [host.name, host.ip].some((value) => value.toLocaleLowerCase().includes(normalizedObjectSearch));
    }
    const patch = item as BaselineCompliancePatchObject;
    return [patch.identifier, patch.title, patch.condition]
      .some((value) => value.toLocaleLowerCase().includes(normalizedObjectSearch));
  });
  const selected = detailsData?.selected;
  const selectedHost = perspective === 'host' ? selected as BaselineComplianceHostObject | null : null;
  const selectedPatch = perspective === 'patch' ? selected as BaselineCompliancePatchObject | null : null;
  const detailRows: ComplianceDetailRow[] = (detailsData?.details.items || []).map((item) => ({
    ...item,
    evidence_display: formatComplianceEvidence(item.evidence, {
      required_kb: t('patchManager.baseline.complianceDetail.evidenceLabels.required_kb'),
      replacement_kbs: t('patchManager.baseline.complianceDetail.evidenceLabels.replacement_kbs'),
      installed_kbs: t('patchManager.baseline.complianceDetail.evidenceLabels.installed_kbs'),
      applicable_missing_kbs: t('patchManager.baseline.complianceDetail.evidenceLabels.applicable_missing_kbs'),
      not_applicable_kbs: t('patchManager.baseline.complianceDetail.evidenceLabels.not_applicable_kbs'),
      host_product: t('patchManager.baseline.complianceDetail.evidenceLabels.host_product'),
      host_version: t('patchManager.baseline.complianceDetail.evidenceLabels.host_version'),
      host_build: t('patchManager.baseline.complianceDetail.evidenceLabels.host_build'),
      host_architecture: t('patchManager.baseline.complianceDetail.evidenceLabels.host_architecture'),
      patch_products: t('patchManager.baseline.complianceDetail.evidenceLabels.patch_products'),
      patch_architectures: t('patchManager.baseline.complianceDetail.evidenceLabels.patch_architectures'),
      satisfied_by: t('patchManager.baseline.complianceDetail.evidenceLabels.satisfied_by'),
      superseded_by: t('patchManager.baseline.complianceDetail.evidenceLabels.superseded_by'),
    }),
    reason_display: item.reason || '--',
    evaluated_at_display: convertToLocalizedTime(item.evaluated_at) || '--',
  }));
  const detailRowKey = (row: ComplianceDetailRow) => perspective === 'host'
    ? String((row as BaselineComplianceHostDetail).requirement_id)
    : String((row as BaselineCompliancePatchDetail).target_id);

  useEffect(() => {
    if (!open) return;
    const pending = detailRows.find((row) => row.status === 'pending_confirm');
    const openKey = `${baseline?.id || ''}:${perspective}:${selectedId || ''}:${pending ? detailRowKey(pending) : ''}`;
    if (!pending || autoOpenedConfirmRef.current === openKey) return;
    autoOpenedConfirmRef.current = openKey;
    setConfirmRows([pending]);
    setConfirmRow(pending);
  }, [open, baseline?.id, detailRows, perspective, selectedId]);

  return (
    <OperateDrawer
      title={t('patchManager.baseline.complianceDetail.title')}
      subTitle={baseline?.name}
      open={open}
      onClose={onClose}
      width={960}
      extra={(
        <Tooltip title={t('patchManager.refresh')}>
          <Button
            type="text"
            icon={<ReloadOutlined />}
            aria-label={t('patchManager.refresh')}
            onClick={() => void refreshAll()}
          />
        </Tooltip>
      )}
      bodyStyle={{ padding: 0, overflow: 'hidden' }}
    >
      <div className={styles.drawerLayout}>
        <div className={styles.tabsBar}>
          <Tabs
            activeKey={perspective}
            onChange={handlePerspectiveChange}
            tabBarExtraContent={(
              <PermissionWrapper requiredPermissions={['Add']} permissionPath="/patch-manager/risk-execution">
                <Popconfirm
                  title={t('patchManager.baseline.assessTitle')}
                  description={t('patchManager.baseline.assessConfirm', undefined, {
                    name: baseline?.name || '',
                    count: baseline?.bound_host_count || objectsData?.count || 0,
                  })}
                  okText={t('patchManager.baseline.confirmAssess')}
                  cancelText={t('patchManager.cancel')}
                  disabled={!baseline?.can_assess || assessing}
                  onConfirm={assessNow}
                >
                  <Tooltip title={!baseline?.can_assess ? baseline?.assess_disabled_reason : ''}>
                    <span>
                      <Button
                        type="link"
                        size="small"
                        loading={assessing}
                        disabled={!baseline?.can_assess}
                      >
                        {t('patchManager.dashboard.assessNow')}
                      </Button>
                    </span>
                  </Tooltip>
                </Popconfirm>
              </PermissionWrapper>
            )}
            items={[
              { key: 'host', label: t('patchManager.baseline.complianceDetail.hostPerspective') },
              { key: 'patch', label: t('patchManager.baseline.complianceDetail.patchPerspective') },
            ]}
          />
        </div>
        <div className={styles.drawerBody}>
          <aside className={styles.objectPane}>
            <KeywordSearch
              live
              size="small"
              className="w-full"
              aria-label={perspective === 'host'
                ? t('patchManager.baseline.complianceDetail.searchHost')
                : t('patchManager.baseline.complianceDetail.objectSearch')}
              placeholder={perspective === 'host'
                ? t('patchManager.baseline.complianceDetail.searchHost')
                : t('patchManager.baseline.complianceDetail.objectSearch')}
              value={objectSearch}
              allowClear
              onChange={(event) => setObjectSearch(event.target.value)}
            />
            <div className={styles.objectList}>
              <Spin spinning={objectsLoading}>
                {objectItems.length ? objectItems.map((item) => {
                  const isHost = perspective === 'host';
                  const host = item as BaselineComplianceHostObject;
                  const patch = item as BaselineCompliancePatchObject;
                  const isSelected = selectedId === item.id;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      className={`${styles.objectItem} ${isSelected ? styles.objectItemSelected : ''}`}
                      style={{
                        '--status-border-color': getComplianceObjectBorderColor({
                          perspective,
                          complianceStatus: isHost ? host.compliance_status : undefined,
                          distribution: item.distribution,
                        }),
                      } as React.CSSProperties}
                      onClick={() => selectObject(item.id)}
                      aria-pressed={isSelected}
                    >
                      <EllipsisWithTooltip
                        className={styles.objectTitle}
                        text={isHost ? host.name : patch.identifier}
                      />
                      <div className={styles.objectMeta}>
                        {isHost ? (
                          <Space size={6}>
                            <ComplianceTag status={host.compliance_status} missing={host.missing_count} />
                            <span>{host.ip}</span>
                          </Space>
                        ) : (
                          <Space size={6}>
                            <SeverityTag severity={patch.severity} />
                            <EllipsisWithTooltip
                              className={styles.objectMetaText}
                              text={patch.title}
                            />
                          </Space>
                        )}
                      </div>
                    </button>
                  );
                }) : (
                  <CompactEmptyState
                    description={objectsLoading
                      ? t('patchManager.baseline.complianceDetail.loading')
                      : normalizedObjectSearch
                        ? t('patchManager.baseline.complianceDetail.noObjects')
                        : perspective === 'host'
                          ? t('patchManager.baseline.complianceDetail.noBoundHosts')
                          : t('patchManager.baseline.complianceDetail.noRequirements')}
                  />
                )}
              </Spin>
            </div>
          </aside>

          <section className={styles.detailPane}>
            {selected ? (
            <>
              <div className={styles.summarySection}>
                <div className={styles.detailHeader}>
                  <div className={styles.detailTitle}>
                    {perspective === 'host' ? selectedHost?.name : selectedPatch?.identifier}
                    <div className={styles.detailSubtitle}>
                      <span>
                        {perspective === 'host'
                          ? selectedHost?.ip || '--'
                          : selectedPatch?.title || '--'}
                      </span>
                      <DistributionTags items={selected.distribution} />
                    </div>
                  </div>
                  {perspective === 'host' && selectedHost && (
                    <ComplianceTag status={selectedHost.compliance_status} missing={selectedHost.missing_count} />
                  )}
                  {perspective === 'patch' && selectedPatch && <SeverityTag severity={selectedPatch.severity} />}
                </div>
                <FilterToolbar
                  align="start"
                  spacing="flush"
                  className={styles.toolbar}
                  contentClassName="flex w-full flex-wrap items-center gap-2"
                >
                  <KeywordSearch
                    aria-label={perspective === 'host'
                      ? t('patchManager.baseline.complianceDetail.detailSearch')
                      : t('patchManager.baseline.complianceDetail.searchHostIp')}
                    placeholder={perspective === 'host'
                      ? t('patchManager.baseline.complianceDetail.detailSearch')
                      : t('patchManager.baseline.complianceDetail.searchHostIp')}
                    value={detailSearch}
                    allowClear
                    className="w-60"
                    onChange={(event) => setDetailSearch(event.target.value)}
                    onSearch={(value) => {
                      setAppliedDetailSearch(value);
                      setDetailPage(1);
                    }}
                  />
                  <Select
                    allowClear
                    placeholder={t('patchManager.baseline.complianceDetail.filterStatus')}
                    value={detailStatus}
                    options={statusOptions}
                    className={styles.statusSelect}
                    onChange={(value) => {
                      setDetailStatus(value);
                      setDetailPage(1);
                    }}
                  />
                  <PermissionWrapper requiredPermissions={['Add']} permissionPath="/patch-manager/risk-pending">
                    <Button
                      size="small"
                      disabled={!detailRows.some((row) => row.can_confirm && selectedDetailKeys.includes(detailRowKey(row)))}
                      onClick={openBatchConfirm}
                    >
                      {t('patchManager.baseline.complianceDetail.batchConfirm')}
                    </Button>
                  </PermissionWrapper>
                </FilterToolbar>
              </div>
              <div className={styles.tableRegion}>
                <CustomTable<ComplianceDetailRow>
                  rowKey={detailRowKey}
                  size="small"
                  loading={detailsLoading}
                  dataSource={detailRows}
                  columns={perspective === 'host' ? hostColumns : patchColumns}
                  rowSelection={{
                    fixed: true,
                    selectedRowKeys: selectedDetailKeys,
                    onChange: setSelectedDetailKeys,
                  }}
                  scroll={{ x: perspective === 'host' ? 1408 : 1065, y: 'calc(100vh - 430px)' }}
                  pagination={false}
                  locale={{ emptyText: <CompactEmptyState description={t('patchManager.baseline.complianceDetail.noDetails')} /> }}
                />
              </div>
              <div className={styles.detailPagination}>
                <Pagination
                  current={detailPage}
                  pageSize={detailPageSize}
                  total={detailsData?.details.count || 0}
                  showSizeChanger
                  showTotal={(total) => t('patchManager.common.totalItems', undefined, { count: total })}
                  onChange={(page, pageSize) => {
                    setDetailPage(page);
                    setDetailPageSize(pageSize);
                  }}
                />
              </div>
            </>
            ) : (
              <Spin spinning={objectsLoading || detailsLoading} style={{ margin: 'auto' }}>
                <CompactEmptyState description={t('patchManager.baseline.complianceDetail.noSelection')} />
              </Spin>
            )}
          </section>
        </div>
      </div>
      <Modal
        title={confirmRows.length > 1
          ? t('patchManager.baseline.complianceDetail.confirmBatchTitle')
          : t('patchManager.baseline.complianceDetail.confirmTitle')}
        open={open && Boolean(confirmRow)}
        onCancel={closeConfirm}
        width={560}
        styles={{ body: { maxHeight: 'calc(100vh - 240px)', overflowY: 'auto' } }}
        footer={(
          <div className="flex justify-end gap-2">
            <PermissionWrapper requiredPermissions={['Add']} permissionPath="/patch-manager/risk-pending">
              <Button loading={confirming} onClick={() => void submitConfirm('skip')}>
                {t('patchManager.baseline.complianceDetail.confirmInstallNo')}
              </Button>
            </PermissionWrapper>
            <PermissionWrapper requiredPermissions={['Add']} permissionPath="/patch-manager/risk-pending">
              <Button
                type="primary"
                loading={confirming}
                disabled={confirmRows.some((row) => !row.has_manual_package)}
                onClick={() => void submitConfirm('install')}
              >
                {t('patchManager.baseline.complianceDetail.confirmInstallYes')}
              </Button>
            </PermissionWrapper>
          </div>
        )}
      >
        {confirmRow && (
          <div className="flex flex-col gap-4">
            {confirmRows.length > 1 && (
              <div className="flex flex-col gap-2">
                <div className="text-[12px] leading-5 text-[var(--color-text-3)]">
                  {t('patchManager.baseline.complianceDetail.confirmBatchCount', undefined, { count: confirmRows.length })}
                </div>
                {confirmRows.map((row) => (
                  <div key={detailRowKey(row)} className="rounded bg-[var(--color-fill-1)] px-3 py-2">
                    <div className="text-[14px] leading-[22px] text-[var(--color-text-1)]">
                      {perspective === 'host'
                        ? `${selectedHost?.name || '--'} · ${(row as BaselineComplianceHostDetail).identifier || '--'}`
                        : `${(row as BaselineCompliancePatchDetail).target_name || '--'} · ${selectedPatch?.identifier || '--'}`}
                    </div>
                    <div className="text-[12px] leading-5 text-[var(--color-text-3)]">
                      {row.reason || '--'}
                    </div>
                    {row.catalog_url ? (
                      <a
                        className="text-[12px] leading-5 text-[var(--color-link)] hover:underline"
                        href={row.catalog_url}
                        target="_blank"
                        rel="noreferrer"
                      >
                        {row.catalog_url}
                      </a>
                    ) : null}
                  </div>
                ))}
              </div>
            )}
            {confirmErrors.length > 0 && (
              <Alert
                type="warning"
                showIcon
                message={t('patchManager.baseline.complianceDetail.confirmBatchPartial', undefined, {
                  succeeded: Math.max(confirmRows.length - confirmErrors.length, 0),
                  failed: confirmErrors.length,
                })}
                description={(
                  <div className="flex flex-col gap-1">
                    {confirmErrors.map((detail) => (
                      <div key={detail}>{detail}</div>
                    ))}
                  </div>
                )}
              />
            )}
            <div className="text-[12px] leading-5 text-[var(--color-text-3)]">
              {t('patchManager.baseline.complianceDetail.confirmLead')}
            </div>
            <div className="flex flex-col gap-3 rounded bg-[var(--color-fill-1)] px-3 py-3">
              <div>
                <div className="text-[16px] font-semibold leading-6 text-[var(--color-text-1)]">
                  {t('patchManager.baseline.complianceDetail.confirmHost')}
                </div>
                <div className="mt-1 truncate text-[18px] leading-7 text-[var(--color-text-3)]">
                  {perspective === 'host'
                    ? (selectedHost?.name || '--')
                    : ((confirmRow as BaselineCompliancePatchDetail).target_name || '--')}
                </div>
                <div className="text-[14px] leading-[22px] text-[var(--color-text-3)]">
                  {perspective === 'host'
                    ? (selectedHost?.ip || '--')
                    : ((confirmRow as BaselineCompliancePatchDetail).target_ip || '--')}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-4">
                  <div className="min-w-0">
                    <div className="text-[14px] font-semibold leading-[22px] text-[var(--color-text-1)]">
                      {t('patchManager.baseline.complianceDetail.confirmHostScope')}
                    </div>
                    <div className="mt-1 text-[14px] leading-[22px] text-[var(--color-text-3)]">
                      {confirmRow.host_product || '--'}
                    </div>
                    <div className="text-[12px] leading-5 text-[var(--color-text-3)]">
                      {[confirmRow.host_build, confirmRow.host_architecture].filter(Boolean).join(' · ') || '--'}
                    </div>
                  </div>
                  <div className="min-w-0">
                    <div className="text-[14px] font-semibold leading-[22px] text-[var(--color-text-1)]">
                      {t('patchManager.baseline.complianceDetail.confirmInstalledKbs')}
                    </div>
                    <div className="mt-1 text-[14px] leading-[22px] text-[var(--color-text-3)]">
                      {(confirmRow.installed_kbs || []).length
                        ? (confirmRow.installed_kbs || []).join('、')
                        : t('patchManager.baseline.complianceDetail.confirmInstalledNone')}
                    </div>
                  </div>
                </div>
            </div>
            <div className="flex flex-col gap-3 rounded bg-[var(--color-fill-1)] px-3 py-3">
              <div>
                <div className="text-[16px] font-semibold leading-6 text-[var(--color-text-1)]">
                  {t('patchManager.baseline.complianceDetail.confirmKb')}
                </div>
                <div className="mt-1 truncate text-[18px] leading-7 text-[var(--color-text-3)]">
                  {perspective === 'host'
                    ? ((confirmRow as BaselineComplianceHostDetail).identifier || '--')
                    : (selectedPatch?.identifier || '--')}
                </div>
              </div>
              <div className="grid grid-cols-2 gap-4">
                  <div className="min-w-0">
                    <div className="text-[14px] font-semibold leading-[22px] text-[var(--color-text-1)]">
                      {t('patchManager.baseline.complianceDetail.confirmPatchScope')}
                    </div>
                    <div className="mt-1 text-[14px] leading-[22px] text-[var(--color-text-3)]">
                      {(confirmRow.patch_products || []).join('、') || '--'}
                    </div>
                    <div className="text-[12px] leading-5 text-[var(--color-text-3)]">
                      {(confirmRow.patch_architectures || []).join('、') || '--'}
                    </div>
                  </div>
                  <div className="min-w-0">
                    <div className="text-[14px] font-semibold leading-[22px] text-[var(--color-text-1)]">
                      {t('patchManager.baseline.complianceDetail.confirmReplacement')}
                    </div>
                    <div className="mt-1">
                      {(confirmRow.replacement_kbs || []).length ? (
                        <Tag>{(confirmRow.replacement_kbs || []).join('、')}</Tag>
                      ) : (
                        <Tag color="warning">{t('patchManager.baseline.complianceDetail.confirmReplacementUnknown')}</Tag>
                      )}
                    </div>
                    {(confirmRow.replacement_kbs || []).length > 0 && (
                      <div className="mt-1 text-[12px] leading-5 text-[var(--color-text-3)]">
                        {(confirmRow.replacement_installed_kbs || []).length
                          ? (confirmRow.replacement_installed_kbs || []).join('、')
                          : t('patchManager.baseline.complianceDetail.confirmReplacementNotInstalled')}
                      </div>
                    )}
                  </div>
              </div>
              <div className="flex flex-wrap items-center gap-2 border-t border-[var(--color-border)] pt-3">
                  {confirmRow.catalog_url ? (
                    <a
                      className="inline-flex items-center gap-1 text-[14px] font-medium leading-[22px] text-[var(--color-link)] hover:underline"
                      href={confirmRow.catalog_url}
                      target="_blank"
                      rel="noreferrer"
                    >
                      {t('patchManager.baseline.complianceDetail.confirmCatalogAction')}
                      <ExportOutlined aria-hidden="true" />
                    </a>
                  ) : <span>--</span>}
                  <Popover
                    trigger={['hover', 'click']}
                    placement="topLeft"
                    title={t('patchManager.baseline.complianceDetail.confirmCheckTitle')}
                    content={(
                      <div className="flex max-w-[320px] flex-col gap-1 text-[var(--color-text-2)]">
                        <div>1. {t('patchManager.baseline.complianceDetail.confirmCheckStep1')}</div>
                        <div>2. {t('patchManager.baseline.complianceDetail.confirmCheckStep2')}</div>
                        <div>3. {t('patchManager.baseline.complianceDetail.confirmCheckStep3')}</div>
                        <div>
                          4. {t('patchManager.baseline.complianceDetail.confirmCheckStep4')}
                          {confirmRow.support_url ? (
                            <>
                              {' '}
                              <a className="text-[var(--color-link)] hover:underline" href={confirmRow.support_url} target="_blank" rel="noreferrer">
                                {t('patchManager.baseline.complianceDetail.confirmSupportAction')}
                              </a>
                            </>
                          ) : null}
                        </div>
                      </div>
                    )}
                  >
                    <button
                      type="button"
                      aria-label={t('patchManager.baseline.complianceDetail.confirmHowToCheck')}
                      className="inline-flex cursor-pointer items-center border-0 bg-transparent p-0 text-[var(--color-text-3)] hover:text-[var(--color-link)]"
                    >
                      <QuestionCircleOutlined aria-hidden="true" />
                    </button>
                  </Popover>
              </div>
            </div>
            {(!confirmRow.host_product || !confirmRow.host_build || !confirmRow.host_architecture) && (
              <Alert type="warning" showIcon message={t('patchManager.baseline.complianceDetail.confirmHostFactsMissing')} />
            )}
            {(!(confirmRow.patch_products || []).length || !(confirmRow.patch_architectures || []).length) && (
              <Alert type="warning" showIcon message={t('patchManager.baseline.complianceDetail.confirmPatchFactsMissing')} />
            )}
            {!(confirmRow.installed_kbs || []).length && (
              <Alert type="warning" showIcon message={t('patchManager.baseline.complianceDetail.confirmInstalledNone')} />
            )}
            {confirmRows.some((row) => !row.has_manual_package) && (
              <Alert
                type="warning"
                showIcon
                message={t('patchManager.baseline.complianceDetail.confirmPackageHint')}
                action={(
                  <Button size="small" onClick={() => router.push('/patch-manager/library/windows')}>
                    {t('patchManager.baseline.complianceDetail.confirmPackageLink')}
                  </Button>
                )}
              />
            )}
          </div>
        )}
      </Modal>
    </OperateDrawer>
  );
}
