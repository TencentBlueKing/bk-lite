import { createPagination } from '@/utils/pagination';
import { confirmDelete } from '@/utils/confirmCentered';
import { tableColumn } from '@/components/custom-table/tableColumn';
import React, { useEffect, useEffectEvent, useRef, useState } from 'react';
import { Alert, Button, Form, Modal, Select, Switch, message } from 'antd';
import type { TableColumnsType } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useSearchParams } from 'next/navigation';
import CustomTable from '@/components/custom-table';
import SearchActionBar from '@/components/search-action-bar';
import SourceOriginBadge from '@/components/source-origin-badge';
import PermissionWrapper from '@/components/permission';
import type { PortFingerprintItem, ProcessFingerprintItem } from '@/app/cmdb/api';
import { useTranslation } from '@/utils/i18n';
import { getTargetTypeLabel } from './fingerprintTargets';
import FingerprintBindingFields from './FingerprintBindingFields';
import { isBuiltinFingerprintModel, useFingerprintModelOptions } from './fingerprintModels';
import { useFingerprintBindingApi } from '@/app/cmdb/api/fingerprintBinding';

const FEATURE_LIBRARY_PERMISSION_PATH = '/cmdb/assetManage/autoDiscovery/featureLibrary/soid';

type FingerprintItem = PortFingerprintItem | ProcessFingerprintItem;

interface FingerprintForm {
  target_type: string;
  port?: number;
  protocol?: string;
  linux_process?: string;
  windows_image?: string;
  attr_host?: string;
  attr_port?: string;
  attr_process?: string;
  inst_name_template?: string;
}

interface FingerprintPageProps {
  kind: 'port' | 'process';
  list: (params: Record<string, unknown>) => Promise<{ items?: FingerprintItem[]; count?: number }>;
  create: (values: FingerprintForm) => Promise<unknown>;
  update: (id: FingerprintItem['id'], data: { enabled: boolean }) => Promise<unknown>;
  remove: (id: FingerprintItem['id']) => Promise<unknown>;
  columns: TableColumnsType<FingerprintItem>;
  children: (targetFields: React.ReactNode) => React.ReactNode;
}

export default function FingerprintPage({
  kind, list, create, update, remove, columns, children,
}: FingerprintPageProps) {
  const isPort = kind === 'port';
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const typeFromUrl = (searchParams.get('type') || searchParams.get('target_type') || '').trim();

  const { saveFingerprintBinding } = useFingerprintBindingApi();
  const modelOptions = useFingerprintModelOptions();

  const [tableLoading, setTableLoading] = useState(false);
  const [loadError, setLoadError] = useState(false);
  const [dataList, setDataList] = useState<FingerprintItem[]>([]);
  const [selectedType, setSelectedType] = useState(typeFromUrl);
  const [searchKeyword, setSearchKeyword] = useState('');
  const [appliedSearch, setAppliedSearch] = useState('');
  const [pagination, setPagination] = useState(createPagination(20));

  const [modalOpen, setModalOpen] = useState(false);
  const [modalLoading, setModalLoading] = useState(false);
  const [form] = Form.useForm<FingerprintForm>();
  const watchedType = Form.useWatch('target_type', form);

  const paginationRef = useRef(pagination);
  useEffect(() => {
    paginationRef.current = pagination;
  }, [pagination]);

  const fetchData = async ({
    current = paginationRef.current.current,
    pageSize = paginationRef.current.pageSize,
    type = selectedType,
    search = appliedSearch,
  } = {}) => {
    try {
      setTableLoading(true);
      setLoadError(false);
      const query: Record<string, unknown> = { page: current, page_size: pageSize };
      if (type) query.target_type = type;
      if (search) query[isPort ? 'port' : 'search'] = search;
      const data = await list(query);
      setDataList(data.items || []);
      setPagination({ current, pageSize, total: data.count || 0 });
    } catch (error) {
      console.error(error);
      setLoadError(true);
      message.error(t('common.loadListFailed'));
    } finally {
      setTableLoading(false);
    }
  };

  const applyFilter = (type: string, search: string) => {
    setSelectedType(type);
    setSearchKeyword(search);
    setAppliedSearch(search);
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchData({ current: 1, type, search });
  };

  // 输入时不刷新表格，只有路由参数变化或提交筛选时才重新加载。
  const applyUrlType = useEffectEvent((type: string) => applyFilter(type, appliedSearch));
  useEffect(() => {
    applyUrlType(typeFromUrl);
  }, [typeFromUrl]);

  const applyChange = async (change: () => Promise<unknown>, successKey: string) => {
    try {
      await change();
      message.success(t(successKey));
      fetchData();
    } catch (err: any) {
      message.error(err?.message || t('OidLibrary.operateFailed'));
    }
  };

  const handleDelete = (record: FingerprintItem) => {
    confirmDelete(t, {
      onOk: () => applyChange(() => remove(record.id), 'successfullyDeleted'),
    });
  };

  const handleOpenAddModal = () => {
    form.resetFields();
    form.setFieldsValue({
      target_type: selectedType || undefined,
      ...(isPort ? { protocol: 'tcp' } : { linux_process: '', windows_image: '' }),
    });
    setModalOpen(true);
  };

  const handleAddSubmit = async () => {
    try {
      const values = await form.validateFields();
      setModalLoading(true);
      await create(values);
      if (!isBuiltinFingerprintModel(values.target_type)) {
        const attrMap: Record<string, string> = {};
        if (values.attr_host) attrMap.host = values.attr_host;
        if (values.attr_port) attrMap.port = values.attr_port;
        if (values.attr_process) attrMap.process = values.attr_process;
        await saveFingerprintBinding({
          model_id: values.target_type,
          attr_map: attrMap,
          inst_name_template: values.inst_name_template || '',
        });
      }
      message.success(t('successfullyAdded'));
      setModalOpen(false);
      if (isPort) form.resetFields();
      fetchData({ current: 1 });
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || t('OidLibrary.operateFailed'));
    } finally {
      setModalLoading(false);
    }
  };

  const targetColumn = tableColumn('target_type', t('OidLibrary.targetType'), {
    render: (type: string) => (
      <div className="flex items-center gap-2">
        <span className="font-medium text-[var(--color-text-1)]">{getTargetTypeLabel(type)}</span>
        <span className="font-mono text-xs text-[var(--color-text-3)]">({type})</span>
      </div>
    ),
  });
  const tableColumns: TableColumnsType<FingerprintItem> = [
    ...(isPort ? [...columns, targetColumn] : [targetColumn, ...columns]),
    tableColumn('built_in', t('OidLibrary.builtIn'), {
      width: 140,
      render: (builtIn: boolean) => (
        <SourceOriginBadge kind={builtIn ? 'builtin' : 'custom'} />
      ),
    }),
    tableColumn('enabled', t('OidLibrary.enabled'), {
      width: 100,
      render: (_: boolean, record: FingerprintItem) => (
        <PermissionWrapper
          requiredPermissions={['Add']}
          permissionPath={FEATURE_LIBRARY_PERMISSION_PATH}
          instPermissions={record.permission}
        >
          <Switch
            size="small"
            checked={record.enabled}
            onChange={(enabled) =>
              applyChange(() => update(record.id, { enabled }), 'OidLibrary.operateSuccess')
            }
          />
        </PermissionWrapper>
      ),
    }),
    {
      title: t('common.actions'),
      key: 'operation',
      width: 120,
      render: (_: unknown, record: FingerprintItem) => (
        <PermissionWrapper
          requiredPermissions={['Delete']}
          permissionPath={FEATURE_LIBRARY_PERMISSION_PATH}
          instPermissions={record.permission}
        >
          <Button
            type="link"
            size="small"
            danger
            disabled={record.built_in}
            onClick={() => handleDelete(record)}
          >
            {t('common.delete')}
          </Button>
        </PermissionWrapper>
      ),
    },
  ];

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      <div className="shrink-0 px-4 pb-3 pt-4">
        <h2 className="m-0 text-base font-semibold text-[var(--color-text-1)]">
          {t(isPort ? 'OidLibrary.portIntroTitle' : 'OidLibrary.processIntroTitle')}
        </h2>
        <p className="mb-0 mt-1 text-xs text-[var(--color-text-3)]">
          {t(isPort ? 'OidLibrary.portIntroMessage' : 'OidLibrary.processIntroMessage')}
        </p>
      </div>

      <SearchActionBar
        layout="split"
        filters={(
          <>
            <Select
              allowClear
              placeholder={t('OidLibrary.typePlaceholder')}
              value={selectedType || undefined}
              onChange={(val) => {
                setSelectedType(val || '');
              }}
              style={{ width: 200 }}
              options={modelOptions}
            />
            {(selectedType || searchKeyword) && (
              <Button onClick={() => applyFilter('', '')}>{t('common.reset')}</Button>
            )}
          </>
        )}
        searchProps={{
          allowClear: true,
          placeholder: t(isPort ? 'common.searchKeywordPlaceholder' : 'OidLibrary.processPlaceholder'),
          value: searchKeyword,
          onChange: (e) => setSearchKeyword(e.target.value),
          onSearch: (value) => applyFilter(selectedType, value),
        }}
        actions={(
          <PermissionWrapper
            requiredPermissions={['Add']}
            permissionPath={FEATURE_LIBRARY_PERMISSION_PATH}
          >
            <Button type="primary" icon={<PlusOutlined />} onClick={handleOpenAddModal}>
              {t('common.new')}
            </Button>
          </PermissionWrapper>
        )}
      />

      <div className="min-h-0 h-full flex-1 overflow-hidden">
        {loadError ? (
          <Alert
            className="mb-3"
            type="error"
            showIcon
            message={t('common.loadListFailed')}
            action={(
              <Button size="small" onClick={() => fetchData()}>
                {t('common.retry')}
              </Button>
            )}
          />
        ) : null}
        {loadError && !dataList.length ? null : (
          <CustomTable
            size="middle"
            rowKey="id"
            loading={tableLoading}
            columns={tableColumns}
            dataSource={dataList}
            pagination={pagination}
            onChange={(newPag) => {
              setPagination((prev) => ({
                ...prev,
                current: newPag.current || 1,
                pageSize: newPag.pageSize || 20,
              }));
              fetchData({
                current: newPag.current,
                pageSize: newPag.pageSize,
              });
            }}
          />
        )}
      </div>

      <Modal
        title={t(isPort ? 'OidLibrary.addPortFingerprint' : 'OidLibrary.addProcessFingerprint')}
        open={modalOpen}
        confirmLoading={modalLoading}
        onCancel={() => setModalOpen(false)}
        onOk={handleAddSubmit}
        destroyOnHidden
      >
        <Form form={form} layout="vertical" className="pt-2">
          {children(
            <>
              <Form.Item
                label={t('OidLibrary.targetType')}
                name="target_type"
                rules={[{ required: true, message: t('OidLibrary.typePlaceholder') }]}
              >
                <Select
                  showSearch
                  placeholder={t('OidLibrary.typePlaceholder')}
                  options={modelOptions}
                  filterOption={(input, option) =>
                    (option?.label as string)?.toLowerCase().includes(input.toLowerCase()) ||
                    (option?.value as string)?.toLowerCase().includes(input.toLowerCase())
                  }
                />
              </Form.Item>

              <FingerprintBindingFields modelId={watchedType} />
            </>
          )}
        </Form>
      </Modal>
    </div>
  );
}
