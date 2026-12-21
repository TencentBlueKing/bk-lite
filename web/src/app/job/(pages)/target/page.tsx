'use client';

import React, { useEffect, useState, useCallback, useMemo, useRef } from 'react';
import {
  Button,
  Dropdown,
  Input,
  Select,
  Tag,
  Popconfirm,
  message,
  Form,
  Radio,
  Alert,
  Upload,
  InputNumber,
  Modal,
  Typography,
} from 'antd';
import { PlusOutlined, InboxOutlined, CloseOutlined, DownOutlined, CloudUploadOutlined, DownloadOutlined } from '@ant-design/icons';
import CustomTable from '@/components/custom-table';
import useBatchSelection from '@/app/job/components/use-batch-selection';
import OperateModal from '@/components/operate-modal';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import useJobApi from '@/app/job/api';
import useCloudRegionApi from '@/app/node-manager/api/useCloudRegionApi';
import type { TablePaginationConfig, UploadFile } from 'antd';
import { useUserInfoContext } from '@/context/userInfo';
import usePermissions from '@/hooks/usePermissions';
import AdjustOrganizationsModal from '@/app/job/components/adjust-organizations-modal';
import type { Target, TargetFormData, WinRMScheme } from '@/app/job/types';
import CredentialPicker from '@/components/credential-picker';
import { ColumnItem } from '@/types';
import GroupTreeSelect from '@/components/group-tree-select';
import SearchActionBar from '@/components/search-action-bar';
import TopSection from '@/components/top-section';
import Password from '@/components/password';
import OrganizationTags, { getOrganizationColumnWidth } from '@/app/job/components/organization-tags';
import Permission from '@/components/permission';
import ImportFileModalShell from '@/components/import-file-modal-shell';

const { Dragger } = Upload;
const TARGET_DATA_COLUMN_COUNT = 8;
const TARGET_IMPORT_HEADERS = [
  '目标编号',
  '目标名称',
  '操作系统',
  '云区域',
  'IP',
  '所属组织',
  '执行驱动',
  '凭据来源',
  '凭据名称',
  '协议',
  '端口',
  '用户名',
  'SSH 凭据类型',
];
const MIN_TARGET_DATA_COLUMN_WIDTH = 120;
const TARGET_ACTION_COLUMN_WIDTH = 120;
const SAVED_SECRET = '********';
const MANUAL = 'manual';

type TargetEditor = Omit<TargetFormData, 'credential_source' | 'credential_id' | 'ssh_key_file' | 'cloud_region_id'> & {
  credentialChoice: string;
  ssh_key_file?: UploadFile[];
  cloud_region_id: number;
};

const TargetPage = () => {
  const { userId, selectedGroup } = useUserInfoContext();
  return <TargetWorkspace key={JSON.stringify([userId, selectedGroup?.id])} />;
};

const TargetWorkspace = () => {
  const { t } = useTranslation();
  const { isLoading: isApiLoading } = useApiClient();
  const {
    getTargetList,
    getTargetSelectionIds,
    createTarget,
    updateTarget,
    deleteTarget,
    batchDeleteTargets,
    testTargetConnection,
    testSavedTargetConnection,
    downloadTargetImportTemplate,
    importTargets,
  } = useJobApi();
  const { getCloudList } = useCloudRegionApi();

  const [form] = Form.useForm<TargetEditor>();
  const [data, setData] = useState<Target[]>([]);
  const [loading, setLoading] = useState(true);
  const [searchKey, setSearchKey] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [batchAction, setBatchAction] = useState<{ kind: 'adjust' | 'confirmDelete' | 'deleting'; ids: number[] } | null>(null);
  const listVersion = useRef(0);
  const { hasPermission } = usePermissions();
  const canAdd = hasPermission(['Add']);
  const canEdit = hasPermission(['Edit']);
  const canDelete = hasPermission(['Delete']);
  const canImport = canAdd || canEdit;
  const canSelect = canEdit || canDelete;
  const [pagination, setPagination] = useState({
    current: 1,
    total: 0,
    pageSize: 20,
  });

  const { selectedIds, selectingAll, selectionVersion, clearSelection, removeFromSelection, rowSelection } = useBatchSelection({
    resource: 'target',
    total: pagination.total,
    pageSize: pagination.pageSize,
    loading,
    loadIds: () => getTargetSelectionIds(appliedSearch ? { name: appliedSearch } : {}),
  });
  const selectionWidth = rowSelection.columnWidth;
  const batchDisabled = !canSelect || !selectedIds.length || loading || selectingAll;

  const [modalOpen, setModalOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);
  const [importFile, setImportFile] = useState<File | null>(null);
  const [importLoading, setImportLoading] = useState(false);
  const [importResult, setImportResult] = useState<{
    created: Array<{ row: number; id: number; name: string }>;
    updated: Array<{ row: number; id: number; name: string }>;
    failed: Array<{ row: number; reason: string; values?: string[] }>;
  } | null>(null);
  const [modalType, setModalType] = useState<'add' | 'edit'>('add');
  const [editingTarget, setEditingTarget] = useState<Target | null>(null);
  const [confirmLoading, setConfirmLoading] = useState(false);
  const [testLoading, setTestLoading] = useState(false);
  const tableContainerRef = useRef<HTMLDivElement>(null);
  const [targetDataColumnWidth, setTargetDataColumnWidth] = useState(MIN_TARGET_DATA_COLUMN_WIDTH);

  const [cloudRegions, setCloudRegions] = useState<{ id: number; name: string }[]>([]);

  // Form field watchers
  const [sshCredentialType, setSshCredentialType] = useState<'key' | 'password'>('password');
  const [keepExistingKey, setKeepExistingKey] = useState(false);
  const [sshPasswordVersion, setSshPasswordVersion] = useState(0);
  const [winrmPasswordVersion, setWinrmPasswordVersion] = useState(0);
  const osType = Form.useWatch('os_type', form) || 'linux';
  const credentialChoice = Form.useWatch('credentialChoice', form);
  const manual = credentialChoice === MANUAL;
  const boundTarget = editingTarget?.credential_source === 'credential' && editingTarget.os_type === osType
    ? editingTarget : null;
  const unusableBound = Boolean(boundTarget && boundTarget.credential_available === false
    && boundTarget.credential_id === credentialChoice);

  const winrmSchemeOptions = useMemo(
    () => ([
      { label: 'HTTP', value: 'http' as WinRMScheme },
      { label: 'HTTPS', value: 'https' as WinRMScheme },
    ]),
    []
  );

  useEffect(() => {
    if (!modalOpen) {
      return;
    }

    if (osType === 'windows') {
      const nextValues: Record<string, unknown> = {};

      if (form.getFieldValue('winrm_port') === undefined) {
        nextValues.winrm_port = 5985;
      }
      if (!form.getFieldValue('winrm_scheme')) {
        nextValues.winrm_scheme = 'http';
      }

      if (Object.keys(nextValues).length > 0) {
        form.setFieldsValue(nextValues);
      }
      return;
    }

    const nextValues: Record<string, unknown> = {};

    if (form.getFieldValue('ssh_port') === undefined) {
      nextValues.ssh_port = 22;
    }
    if (!form.getFieldValue('ssh_user')) {
      nextValues.ssh_user = 'root';
    }
    if (!form.getFieldValue('ssh_credential_type')) {
      nextValues.ssh_credential_type = 'password';
      setSshCredentialType('password');
    }

    if (Object.keys(nextValues).length > 0) {
      form.setFieldsValue(nextValues);
    }
  }, [form, modalOpen, osType]);

  const fetchCloudRegions = useCallback(async () => {
    try {
      const res = await getCloudList();
      setCloudRegions(Array.isArray(res) ? res : []);
    } catch {
      // error handled by interceptor
    }
  }, []);

  const fetchData = useCallback(async () => {
    const version = ++listVersion.current;
    setLoading(true);
    try {
      const res = await getTargetList({
        page: pagination.current,
        page_size: pagination.pageSize,
        ...(appliedSearch && { name: appliedSearch }),
      });
      if (version !== listVersion.current) return;
      setData(res.items);
      setPagination(prev => ({ ...prev, total: res.count }));
    } catch {
      if (version === listVersion.current) {
        setData([]);
        setPagination(prev => ({ ...prev, total: 0 }));
      }
    } finally {
      if (version === listVersion.current) setLoading(false);
    }
  }, [getTargetList, appliedSearch, pagination.current, pagination.pageSize]);

  useEffect(() => {
    if (!isApiLoading) void fetchCloudRegions();
  }, [isApiLoading, fetchCloudRegions]);

  useEffect(() => {
    if (!isApiLoading) void fetchData();
    return () => { listVersion.current += 1; };
  }, [isApiLoading, fetchData]);


  useEffect(() => {
    const container = tableContainerRef.current;
    if (!container) return;

    const updateTargetColumnWidth = () => {
      const tableBody = container.querySelector<HTMLElement>('.ant-table-body');
      const scrollbarWidth = tableBody ? tableBody.offsetWidth - tableBody.clientWidth : 0;
      const availableWidth = container.clientWidth - TARGET_ACTION_COLUMN_WIDTH - (canSelect ? selectionWidth : 0) - scrollbarWidth;
      const averageWidth = Math.floor(availableWidth / TARGET_DATA_COLUMN_COUNT);
      setTargetDataColumnWidth(Math.max(MIN_TARGET_DATA_COLUMN_WIDTH, averageWidth));
    };

    const frameId = window.requestAnimationFrame(updateTargetColumnWidth);
    const resizeObserver = new ResizeObserver(updateTargetColumnWidth);
    resizeObserver.observe(container);

    return () => {
      window.cancelAnimationFrame(frameId);
      resizeObserver.disconnect();
    };
  }, [canSelect, data.length, loading, selectionWidth]);

  const handleSearch = (value: string) => {
    const name = value.trim();
    setSearchKey(value);
    if (name === appliedSearch && pagination.current === 1) {
      void fetchData();
      return;
    }
    clearSelection();
    setData([]);
    setLoading(true);
    setAppliedSearch(name);
    setPagination(prev => ({ ...prev, current: 1 }));
  };

  const handleTableChange = (pag: TablePaginationConfig) => {
    setPagination(prev => ({ ...prev, current: pag.current ?? 1, pageSize: pag.pageSize ?? prev.pageSize }));
  };

  const saveBlob = (blob: Blob, filename: string) => {
    const url = window.URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = filename;
    document.body.appendChild(link);
    link.click();
    link.remove();
    window.URL.revokeObjectURL(url);
  };

  const handleDownloadTemplate = async () => {
    try {
      const blob = await downloadTargetImportTemplate();
      saveBlob(blob, '目标导入模板.xlsx');
    } catch {
      // error handled by interceptor
    }
  };

  const handleImportTargets = async () => {
    if (!importFile) return;
    setImportLoading(true);
    try {
      const result = await importTargets(importFile);
      setImportOpen(false);
      setImportFile(null);
      setImportResult(result);
      if (result.created.length || result.updated.length) {
        void fetchData();
      }
    } catch {
      // error handled by interceptor
    } finally {
      setImportLoading(false);
    }
  };

  const handleDownloadFailures = async () => {
    if (!importResult?.failed.length) return;
    const ExcelJS = await import('exceljs');
    const workbook = new ExcelJS.Workbook();
    const sheet = workbook.addWorksheet('目标');
    sheet.addRow([...TARGET_IMPORT_HEADERS, '失败原因']);
    importResult.failed.forEach((item) => {
      const values = [...(item.values || [])];
      while (values.length < TARGET_IMPORT_HEADERS.length) values.push('');
      sheet.addRow([...values.slice(0, TARGET_IMPORT_HEADERS.length), item.reason]);
    });
    const buffer = await workbook.xlsx.writeBuffer();
    saveBlob(
      new Blob([buffer], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' }),
      '目标导入失败明细.xlsx',
    );
  };

  const getDriverSelectOptions = () => {
    return [{ label: t('job.driverAnsible'), value: 'ansible' }];
  };

  const handleDelete = async (record: Target) => {
    await deleteTarget(record.id);
    removeFromSelection(record.id);
    message.success(t('job.deleteTarget'));
    fetchData();
  };

  const finishBatchAction = () => {
    setBatchAction(null);
    clearSelection();
    if (pagination.current === 1) {
      void fetchData();
    } else {
      setPagination(prev => ({ ...prev, current: 1 }));
    }
  };

  const confirmBatchDelete = async () => {
    if (!canDelete || batchAction?.kind !== 'confirmDelete') return;
    const version = selectionVersion.current;
    setBatchAction({ kind: 'deleting', ids: batchAction.ids });
    try {
      const { deleted_count } = await batchDeleteTargets(batchAction.ids);
      if (selectionVersion.current !== version) return;
      message.success(t('job.batchDeleteTargetsSuccess', '', { count: deleted_count }));
      finishBatchAction();
    } catch {
      // The request interceptor reports the error; retain the selection for retry.
      if (selectionVersion.current === version) setBatchAction(batchAction);
    }
  };

  const openAddModal = () => {
    setModalType('add');
    setEditingTarget(null);
    form.resetFields();
    form.setFieldsValue({
      os_type: 'linux',
      credentialChoice: MANUAL,
      driver: 'ansible',
      ssh_port: 22,
      ssh_user: 'root',
      ssh_credential_type: 'password',
      winrm_port: 5985,
      winrm_scheme: 'http',
      winrm_user: '',
    });
    setSshCredentialType('password');
    setKeepExistingKey(false);
    setSshPasswordVersion((version) => version + 1);
    setWinrmPasswordVersion((version) => version + 1);
    setModalOpen(true);
  };

  const openEditModal = (record: Target) => {
    setModalType('edit');
    setEditingTarget(record);
    form.resetFields();
    form.setFieldsValue({
      name: record.name,
      os_type: record.os_type,
      credentialChoice: record.credential_source === 'credential' ? record.credential_id : MANUAL,
      cloud_region_id: record.cloud_region_id,
      ip: record.ip,
      team: record.team || [],
      driver: record.driver,
      ssh_port: record.ssh_port || 22,
      ssh_user: record.ssh_user || 'root',
      ssh_credential_type: record.ssh_credential_type || 'password',
      ssh_password: record.credential_source === MANUAL && record.has_ssh_password ? SAVED_SECRET : undefined,
      winrm_port: record.winrm_port || 5985,
      winrm_scheme: (record.winrm_scheme as WinRMScheme) || 'http',
      winrm_user: record.winrm_user || '',
      winrm_password: record.credential_source === MANUAL && record.has_winrm_password ? SAVED_SECRET : undefined,
    });
    const credentialType = record.ssh_credential_type || 'password';
    setSshCredentialType(credentialType);
    setKeepExistingKey(record.credential_source === MANUAL && credentialType === 'key' && record.has_ssh_key);
    setSshPasswordVersion((version) => version + 1);
    setWinrmPasswordVersion((version) => version + 1);
    setModalOpen(true);
  };

  const connectionPayload = (values: TargetEditor) => {
    const body = new FormData();
    const useManual = values.credentialChoice === MANUAL;
    body.append('ip', values.ip);
    body.append('os_type', values.os_type);
    body.append('driver', values.driver);
    body.append('cloud_region_id', String(values.cloud_region_id));
    body.append('credential_source', useManual ? 'manual' : 'credential');
    body.append('credential_id', useManual ? '' : values.credentialChoice);
    if (values.os_type === 'windows') {
      body.append('winrm_port', String(values.winrm_port));
      body.append('winrm_scheme', values.winrm_scheme);
      body.append('winrm_cert_validation', String(editingTarget?.winrm_cert_validation ?? true));
      if (editingTarget?.winrm_transport) body.append('winrm_transport', editingTarget.winrm_transport);
      if (useManual) {
        body.append('winrm_user', values.winrm_user);
        if (values.winrm_password && values.winrm_password !== SAVED_SECRET) {
          body.append('winrm_password', values.winrm_password);
        }
      }
    } else {
      body.append('ssh_port', String(values.ssh_port ?? 22));
      if (useManual) {
        body.append('ssh_user', values.ssh_user);
        body.append('ssh_credential_type', values.ssh_credential_type);
        if (values.ssh_credential_type === 'password') {
          if (values.ssh_password && values.ssh_password !== SAVED_SECRET) body.append('ssh_password', values.ssh_password);
        } else {
          const keyFile = values.ssh_key_file?.[0]?.originFileObj;
          if (keyFile) body.append('ssh_key_file', keyFile);
        }
      }
    }
    return body;
  };

  const handleSubmit = async () => {
    try {
      const values = await form.validateFields();
      setConfirmLoading(true);
      const formData = connectionPayload(values);
      formData.append('name', values.name);
      if (Array.isArray(values.team) && values.team.length > 0) {
        formData.append('team', JSON.stringify(values.team));
      }

      if (modalType === 'add') {
        await createTarget(formData);
        message.success(t('job.addTarget'));
      } else if (editingTarget) {
        await updateTarget(editingTarget.id, formData);
        message.success(t('job.editTarget'));
      }
      setModalOpen(false);
      fetchData();
    } catch {
      // validation or API error
    } finally {
      setConfirmLoading(false);
    }
  };

  const handleTestConnection = async () => {
    try {
      const values = await form.validateFields();
      setTestLoading(true);
      const formData = connectionPayload(values);
      const res = editingTarget
        ? await testSavedTargetConnection(editingTarget.id, formData)
        : await testTargetConnection(formData);
      if (res.success) {
        message.success(res.message || t('job.testConnectionSuccess'));
      } else {
        message.error(res.message || t('job.testConnectionFailed'));
      }
    } catch {
      // error handled by interceptor
    } finally {
      setTestLoading(false);
    }
  };

  const handleWinrmSchemeChange = (value: WinRMScheme) => {
    const nextPort = value === 'https' ? 5986 : 5985;
    form.setFieldsValue({
      winrm_scheme: value,
      winrm_port: nextPort,
    });
  };

  const getDriverColor = (driver: string) => {
    switch (driver) {
      case 'sidecar':
        return '#1890ff';
      case 'ssh':
      case 'ansible':
        return '#fa8c16';
      default:
        return undefined;
    }
  };

  const organizationColumnWidth = getOrganizationColumnWidth(data, targetDataColumnWidth);

  const columns: ColumnItem[] = [
    {
      title: t('job.targetNumber'),
      dataIndex: 'id',
      key: 'id',
      width: targetDataColumnWidth,
      render: (value: number) => <Typography.Text copyable>{value}</Typography.Text>,
    },
    {
      title: t('job.targetName'),
      dataIndex: 'name',
      key: 'name',
      width: targetDataColumnWidth,
    },
    {
      title: t('job.ipAddress'),
      dataIndex: 'ip',
      key: 'ip',
      width: targetDataColumnWidth,
    },
    {
      title: t('job.cloudRegion'),
      dataIndex: 'cloud_region_name',
      key: 'cloud_region_name',
      width: targetDataColumnWidth,
    },
    {
      title: t('job.osType'),
      dataIndex: 'os_type_display',
      key: 'os_type_display',
      width: targetDataColumnWidth,
    },
    {
      title: t('job.currentDriver'),
      dataIndex: 'driver',
      key: 'driver',
      width: targetDataColumnWidth,
      render: (_: unknown, record: Target) => (
        <span style={{ color: getDriverColor(record.driver) }}>
          {record.driver_display || record.driver}
        </span>
      ),
    },
    {
      title: t('job.credential'),
      dataIndex: 'credential',
      key: 'credential',
      width: targetDataColumnWidth,
      render: (_: unknown, record: Target) => {
        if (record.credential_source === 'credential') {
          const unavailable = record.credential_available === false;
          const label = unavailable ? t('job.credentialUnavailable') : t('job.systemCredentials');
          return (
            <Tag color={unavailable ? 'error' : 'blue'} className="!m-0">
              {record.credential_name ? `${label} · ${record.credential_name}` : label}
            </Tag>
          );
        }
        const configured = record.os_type === 'windows'
          ? record.winrm_user && record.has_winrm_password
          : record.ssh_user && (record.ssh_credential_type === 'key' ? record.has_ssh_key : record.has_ssh_password);
        return (
          <Tag color={configured ? 'success' : 'default'} className="!m-0">
            {t(configured ? 'job.credentialManual' : 'job.credentialNotConfigured')}
          </Tag>
        );
      },
    },
    {
      title: t('job.organization'),
      dataIndex: 'team_name',
      key: 'team_name',
      width: organizationColumnWidth,
      render: (_: unknown, record: Target) => <OrganizationTags names={record.team_name} />,
    },
    {
      title: t('job.operation'),
      dataIndex: 'action',
      key: 'action',
      width: TARGET_ACTION_COLUMN_WIDTH,
      fixed: 'right',
      render: (_: unknown, record: Target) => (
        <div className="flex items-center gap-3">
          <Permission requiredPermissions={['Edit']}>
            <a
              className="text-(--color-primary) cursor-pointer"
              onClick={() => openEditModal(record)}
            >
              {t('job.editRule')}
            </a>
          </Permission>
          <Permission requiredPermissions={['Delete']}>
            <Popconfirm
              title={t('job.deleteTarget')}
              description={t('job.deleteTargetConfirm')}
              okText={t('job.confirm')}
              cancelText={t('job.cancel')}
              okButtonProps={{ danger: true }}
              onConfirm={() => handleDelete(record)}
            >
              <a className="text-(--color-primary) cursor-pointer">
                {t('job.deleteTarget')}
              </a>
            </Popconfirm>
          </Permission>
        </div>
      ),
    },
  ];

  return (
    <div className="w-full h-full flex flex-col">
      <TopSection
        title={t('job.targetManagement')}
        content={t('job.targetManagementDesc')}
        className="mb-4 shrink-0"
      />

      {/* Table Section */}
      <div className="flex min-h-0 flex-1 flex-col rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-6 py-6">
        <SearchActionBar
          searchProps={{
            placeholder: t('common.search'),
            allowClear: true,
            value: searchKey,
            onChange: (event) => setSearchKey(event.target.value),
            onSearch: handleSearch,
          }}
          actions={(
            <>
              <Dropdown
                trigger={['click']}
                disabled={batchDisabled}
                menu={{ items: [
                  {
                    key: 'adjust',
                    label: t('job.targetOrganizations.title'),
                    disabled: !canEdit,
                    onClick: () => setBatchAction({ kind: 'adjust', ids: selectedIds }),
                  },
                  {
                    key: 'delete',
                    label: t('common.batchDelete'),
                    disabled: !canDelete,
                    danger: true,
                    onClick: () => setBatchAction({ kind: 'confirmDelete', ids: selectedIds }),
                  },
                ] }}
              >
                <Button disabled={batchDisabled} aria-label={t('common.batchOperation')}>
                  {t('common.batchOperation')} <DownOutlined />
                </Button>
              </Dropdown>
              {canImport && (
                <Button onClick={() => { setImportFile(null); setImportOpen(true); }}>
                  {t('job.importTargets')}
                </Button>
              )}
              <Permission requiredPermissions={['Add']}>
                <Button type="primary" icon={<PlusOutlined />} onClick={openAddModal}>
                  {t('common.new')}
                </Button>
              </Permission>
            </>
          )}
        />

        {/* Table */}
        <div ref={tableContainerRef} className="flex-1 min-h-0">
          <CustomTable
            columns={columns}
            dataSource={data}
            loading={loading}
            rowKey="id"
            rowSelection={canSelect ? rowSelection : undefined}
            pagination={pagination}
            onChange={handleTableChange}
          />
        </div>
      </div>

      {canEdit && batchAction?.kind === 'adjust' && (
        <AdjustOrganizationsModal resource="target" ids={batchAction.ids} onCancel={() => setBatchAction(null)} onSuccess={finishBatchAction} />
      )}
      {canDelete && batchAction && batchAction.kind !== 'adjust' && (
        <OperateModal
          open
          title={t('common.batchDelete')}
          onOk={confirmBatchDelete}
          okText={t('common.delete')}
          okButtonProps={{ danger: true }}
          confirmLoading={batchAction.kind === 'deleting'}
          onCancel={() => setBatchAction(null)}
          cancelText={t('common.cancel')}
          cancelButtonProps={{ disabled: batchAction.kind === 'deleting' }}
          closable={batchAction.kind !== 'deleting'}
          keyboard={batchAction.kind !== 'deleting'}
        >
          {t('job.batchDeleteTargetsConfirm', '', { count: batchAction.ids.length })}
        </OperateModal>
      )}

      {/* Add/Edit Modal */}
      <OperateModal
        title={modalType === 'add' ? t('job.addTarget') : t('job.editTarget')}
        open={modalOpen}
        confirmLoading={confirmLoading}
        onCancel={() => setModalOpen(false)}
        footer={
          <div className="flex justify-end gap-2">
            <Button onClick={() => setModalOpen(false)}>{t('job.cancel')}</Button>
            <Button type="primary" loading={confirmLoading} onClick={handleSubmit}>
              {t('job.save')}
            </Button>
          </div>
        }
        width={680}
      >
        <Form form={form} layout="vertical" colon={false}>
          {/* Section: Basic Info */}
          <div className="flex items-center gap-2 mb-4">
            <span className="text-base">📋</span>
            <span className="text-sm font-medium text-[var(--color-text-1)]">
              {t('job.basicInfo')}
            </span>
          </div>

          <Form.Item
            name="name"
            label={t('job.targetName')}
            rules={[{ required: true, message: t('job.targetNamePlaceholder') }]}
          >
            <Input placeholder={t('job.targetNamePlaceholder')} />
          </Form.Item>

          <Form.Item
            name="os_type"
            label={t('job.operatingSystem')}
            rules={[{ required: true }]}
          >
            <Radio.Group onChange={() => form.setFieldValue('credentialChoice', MANUAL)}>
              <Radio value="linux">{t('job.linux')}</Radio>
              <Radio value="windows">{t('job.windows')}</Radio>
            </Radio.Group>
          </Form.Item>

          <Form.Item
            name="cloud_region_id"
            label={t('job.cloudRegion')}
            rules={[{ required: true, message: t('job.selectCloudRegion') }]}
          >
            <Select
              placeholder={t('job.selectCloudRegion')}
              options={cloudRegions.map((r) => ({
                label: r.name,
                value: r.id,
              }))}
            />
          </Form.Item>

          <Form.Item
            name="ip"
            label={t('job.ipAddress')}
            rules={[{ required: true, message: t('job.ipPlaceholder') }]}
          >
            <Input placeholder={t('job.ipPlaceholder')} />
          </Form.Item>

          <Form.Item
            name="team"
            label={t('job.organization')}
            rules={[{ required: true, message: t('job.organizationPlaceholder') }]}
          >
            <GroupTreeSelect multiple placeholder={t('job.organizationPlaceholder')} />
          </Form.Item>

          {/* Section: Driver Config */}
          <div className="flex items-center gap-2 mb-4 mt-6">
            <span className="text-base">⚙️</span>
            <span className="text-sm font-medium text-[var(--color-text-1)]">
              {t('job.driverConfig')}
            </span>
          </div>

          <Form.Item
            name="driver"
            label={t('job.executionDriver')}
            rules={[{ required: true }]}
          >
            <Select
              placeholder={t('job.selectDriver')}
              options={getDriverSelectOptions()}
            />
          </Form.Item>
          <div className="-mt-4 mb-4 text-xs text-[var(--color-text-3)]">
            {t('job.driverHelp')}
          </div>

          {modalOpen && (
            <Form.Item
              name="credentialChoice"
              label={t('job.credential')}
              rules={[
                { required: true, message: t('job.selectCredential') },
                {
                  validator: (_, choice) => boundTarget && boundTarget.credential_available === false && choice === boundTarget.credential_id
                    ? Promise.reject(new Error(t('job.chooseAvailableCredential')))
                    : Promise.resolve(),
                },
              ]}
              extra={unusableBound ? t('job.chooseAvailableCredential') : undefined}
            >
              <CredentialPicker
                key={osType}
                category="host"
                type={osType === 'windows' ? 'winrm' : 'ssh'}
                manualOption={{
                  value: MANUAL,
                  label: t('job.credentialManual'),
                  searchText: t('job.credentialManual'),
                  groupLabel: t('job.systemCredentials'),
                  emptyText: t('job.noCredentials'),
                }}
                boundOption={boundTarget?.credential_id ? {
                  credentialId: boundTarget.credential_id,
                  name: boundTarget.credential_name || t('job.credentialUnavailable'),
                  unavailable: boundTarget.credential_available === false,
                } : undefined}
              />
            </Form.Item>
          )}

          {osType === 'windows' ? (
            <>
              <Form.Item
                name="winrm_scheme"
                label={t('job.protocol')}
                rules={[{ required: true }]}
              >
                <Select options={winrmSchemeOptions} onChange={handleWinrmSchemeChange} />
              </Form.Item>

              <Form.Item
                name="winrm_port"
                label={t('job.port')}
                rules={[{ required: true }]}
              >
                <InputNumber min={1} max={65535} className="w-full" />
              </Form.Item>

              {manual && (
                <>
                  <Form.Item
                    name="winrm_user"
                    label={t('job.username')}
                    rules={[{ required: true }]}
                  >
                    <Input />
                  </Form.Item>

                  <Form.Item
                    name="winrm_password"
                    label={t('job.password')}
                    rules={[{ required: true, message: t('job.passwordPlaceholder') }]}
                  >
                    <Password
                      key={`winrm-password-${winrmPasswordVersion}`}
                      placeholder={t('job.passwordPlaceholder')}
                      clickToEdit={Boolean(editingTarget?.credential_source === MANUAL && editingTarget.has_winrm_password && editingTarget.os_type === 'windows')}
                    />
                  </Form.Item>
                </>
              )}

              <Alert
                type="warning"
                showIcon
                message={t('job.windowsTestConnectionNote')}
                className="mb-4"
              />

              <Button
                block
                type="dashed"
                loading={testLoading}
                onClick={handleTestConnection}
              >
                {t('job.testConnection')}
              </Button>
            </>
          ) : (
            <>
              <Form.Item
                name="ssh_port"
                label={t('job.sshPort')}
              >
                <InputNumber min={1} max={65535} className="w-full" />
              </Form.Item>

              {manual && (
                <>
                  <Form.Item
                    name="ssh_user"
                    label={t('job.sshUser')}
                    rules={[{ required: true }]}
                  >
                    <Input placeholder="root" />
                  </Form.Item>

                  <Form.Item
                    name="ssh_credential_type"
                    label={t('job.sshCredential')}
                    required
                  >
                    <Radio.Group
                      onChange={(e) => {
                        const nextType = e.target.value === 'key' ? 'key' : 'password';
                        setSshCredentialType(nextType);
                        setKeepExistingKey(nextType === 'key' && Boolean(editingTarget?.credential_source === MANUAL && editingTarget.has_ssh_key));
                      }}
                    >
                      <Radio value="key">{t('job.sshKey')}</Radio>
                      <Radio value="password">{t('job.sshPassword')}</Radio>
                    </Radio.Group>
                  </Form.Item>

                  {sshCredentialType === 'password' ? (
                    <Form.Item
                      name="ssh_password"
                      rules={[{ required: true, message: t('job.sshPasswordPlaceholder') }]}
                    >
                      <Password
                        key={`ssh-password-${sshPasswordVersion}`}
                        placeholder={t('job.sshPasswordPlaceholder')}
                        clickToEdit={Boolean(
                          editingTarget?.credential_source === MANUAL && editingTarget.has_ssh_password
                          && editingTarget.os_type === 'linux'
                          && editingTarget.ssh_credential_type === 'password'
                        )}
                      />
                    </Form.Item>
                  ) : (
                    keepExistingKey ? (
                      <div className="mb-4 flex items-center justify-between rounded-md border border-[var(--color-border-1)] px-3 py-2">
                        <span>{t('job.uploadedKey', undefined, { name: editingTarget?.ssh_key_file_name || t('job.privateKeyFile') })}</span>
                        <Button
                          type="text"
                          size="small"
                          aria-label={t('job.replaceKey')}
                          icon={<CloseOutlined />}
                          onClick={() => {
                            setKeepExistingKey(false);
                            form.setFieldValue('ssh_key_file', undefined);
                          }}
                        />
                      </div>
                    ) : (
                      <Form.Item
                        name="ssh_key_file"
                        valuePropName="fileList"
                        getValueFromEvent={(event) => event.fileList}
                        label={t('job.privateKeyFile')}
                        rules={[{ required: true, message: t('job.selectKeyFile') }]}
                      >
                        <Dragger
                          maxCount={1}
                          beforeUpload={() => false}
                          accept=".pem,.key,.pub"
                        >
                          <p className="ant-upload-drag-icon">
                            <InboxOutlined />
                          </p>
                          <p className="ant-upload-text text-sm">
                            {t('job.selectKeyFile')}
                          </p>
                        </Dragger>
                      </Form.Item>
                    )
                  )}
                </>
              )}

              <Alert
                type="warning"
                showIcon
                message={t('job.testConnectionNote')}
                className="mb-4"
              />

              <Button
                block
                type="dashed"
                loading={testLoading}
                onClick={handleTestConnection}
              >
                {t('job.testConnection')}
              </Button>
            </>
          )}
        </Form>
      </OperateModal>
      {importOpen && (
        <ImportFileModalShell
          title={t('job.importTargetsTitle')}
          open={importOpen}
          width={600}
          confirmLoading={importLoading}
          confirmText={t('common.confirm')}
          cancelText={t('job.cancel')}
          confirmDisabled={!importFile}
          onConfirm={handleImportTargets}
          onCancel={() => { setImportOpen(false); setImportFile(null); }}
          uploadProps={{
            accept: '.xlsx',
            maxCount: 1,
            fileList: importFile
              ? [{ uid: '-1', name: importFile.name, status: 'done' as const }]
              : [],
            beforeUpload: (file) => {
              if (!file.name.toLowerCase().endsWith('.xlsx')) {
                message.error(t('job.onlyXlsxAllowed'));
                return Upload.LIST_IGNORE;
              }
              setImportFile(file);
              return false;
            },
            onRemove: () => {
              setImportFile(null);
            },
            icon: <CloudUploadOutlined />,
            uploadText: (
              <span className="inline-flex items-center justify-center">
                {t('job.importTargetsUpload')}
                <Button type="link">{t('job.importTargetsClickUpload')}</Button>
              </span>
            ),
          }}
          afterUploadPanel={(
            <div className="mt-[16px]">
              <p className="text-[12px] text-[var(--color-text-3)]">
                {t('job.importTargetsLimitHint')}
              </p>
              <Button
                type="link"
                className="p-0"
                icon={<DownloadOutlined />}
                onClick={handleDownloadTemplate}
              >
                {t('job.downloadTargetTemplate')}
              </Button>
            </div>
          )}
        />
      )}
      <Modal
        title={t('job.importTargetsTitle')}
        open={importResult !== null}
        onCancel={() => setImportResult(null)}
        footer={[
          importResult?.failed.length ? (
            <Button key="download" onClick={handleDownloadFailures}>
              {t('job.downloadFailureDetails')}
            </Button>
          ) : null,
          <Button key="ok" type="primary" onClick={() => setImportResult(null)}>
            {t('job.confirm')}
          </Button>,
        ]}
      >
        {importResult && (
          <div className="space-y-2">
            <div>
              {t('job.importTargetsResult', undefined, {
                created: importResult.created.length,
                updated: importResult.updated.length,
                failed: importResult.failed.length,
              })}
            </div>
            {importResult.failed.map((item) => (
              <div key={item.row}>{t('job.importTargetsRow', undefined, { row: item.row, reason: item.reason })}</div>
            ))}
          </div>
        )}
      </Modal>
    </div>
  );
};

export default TargetPage;
