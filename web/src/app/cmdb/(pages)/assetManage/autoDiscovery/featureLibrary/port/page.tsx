'use client';

import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Alert,
  Button,
  Form,
  Input,
  InputNumber,
  Modal,
  Select,
  Switch,
  Tag,
  message,
} from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useSearchParams } from 'next/navigation';
import CustomTable from '@/components/custom-table';
import SearchActionBar from '@/components/search-action-bar';
import SourceOriginBadge from '@/components/source-origin-badge';
import PermissionWrapper from '@/components/permission';
import { usePortFingerprintApi, type PortFingerprintItem } from '@/app/cmdb/api';
import { useTranslation } from '@/utils/i18n';
import { getTargetTypeLabel } from '../fingerprintTargets';
import FingerprintBindingFields from '../FingerprintBindingFields';
import { isBuiltinFingerprintModel, useFingerprintModelOptions } from '../fingerprintModels';
import { useFingerprintBindingApi } from '@/app/cmdb/api/fingerprintBinding';

const FEATURE_LIBRARY_PERMISSION_PATH = '/cmdb/assetManage/autoDiscovery/featureLibrary/soid';

export { getTargetTypeLabel };

const PortFingerprintPage: React.FC = () => {
  const { t } = useTranslation();
  const searchParams = useSearchParams();
  const typeFromUrl = (searchParams.get('type') || searchParams.get('target_type') || '').trim();

  const {
    getPortFingerprintList,
    createPortFingerprint,
    updatePortFingerprint,
    deletePortFingerprint,
  } = usePortFingerprintApi();
  const { saveFingerprintBinding } = useFingerprintBindingApi();
  const modelOptions = useFingerprintModelOptions();

  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [loadError, setLoadError] = useState(false);
  const [dataList, setDataList] = useState<PortFingerprintItem[]>([]);
  const [selectedType, setSelectedType] = useState<string>(typeFromUrl);
  const [searchPort, setSearchPort] = useState<string>('');
  const [appliedPort, setAppliedPort] = useState<string>('');
  const [pagination, setPagination] = useState({
    current: 1,
    total: 0,
    pageSize: 20,
  });

  const [modalOpen, setModalOpen] = useState<boolean>(false);
  const [modalLoading, setModalLoading] = useState<boolean>(false);
  const [form] = Form.useForm();
  const watchedType = Form.useWatch('target_type', form);

  const paginationRef = useRef(pagination);
  useEffect(() => {
    paginationRef.current = pagination;
  }, [pagination]);

  const fetchData = useCallback(
    async (params: { current?: number; pageSize?: number; type?: string; port?: string } = {}) => {
      try {
        setTableLoading(true);
        setLoadError(false);
        const curPage = params.current ?? paginationRef.current.current;
        const curPageSize = params.pageSize ?? paginationRef.current.pageSize;
        const curType = params.type !== undefined ? params.type : selectedType;
        const curPort = params.port !== undefined ? params.port : appliedPort;

        const queryParams: Record<string, unknown> = {
          page: curPage,
          page_size: curPageSize,
        };
        if (curType) {
          queryParams.target_type = curType;
        }
        if (curPort) {
          queryParams.port = curPort;
        }

        const data = await getPortFingerprintList(queryParams);
        setDataList(data.items || []);
        setPagination((prev) => ({
          ...prev,
          total: data.count || 0,
          current: curPage,
          pageSize: curPageSize,
        }));
      } catch (error) {
        console.error(error);
        setLoadError(true);
        message.error(t('common.loadListFailed'));
      } finally {
        setTableLoading(false);
      }
    },
    [getPortFingerprintList, selectedType, appliedPort, t]
  );

  useEffect(() => {
    setSelectedType(typeFromUrl);
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchData({ current: 1, type: typeFromUrl });
  }, [typeFromUrl]);

  const handleFilterChange = (value = searchPort) => {
    setSearchPort(value);
    setAppliedPort(value);
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchData({ current: 1, type: selectedType, port: value });
  };

  const handleResetFilter = () => {
    setSelectedType('');
    setSearchPort('');
    setAppliedPort('');
    setPagination((prev) => ({ ...prev, current: 1 }));
    fetchData({ current: 1, type: '', port: '' });
  };

  const handleToggleEnabled = useCallback(
    async (record: PortFingerprintItem, enabled: boolean) => {
      try {
        await updatePortFingerprint(record.id, { enabled });
        message.success(t('OidLibrary.operateSuccess'));
        fetchData();
      } catch (err: any) {
        message.error(err?.message || t('OidLibrary.operateFailed'));
      }
    },
    [updatePortFingerprint, fetchData, t]
  );

  const handleDelete = (record: PortFingerprintItem) => {
    Modal.confirm({
      title: t('common.delConfirm'),
      content: t('common.delConfirmCxt'),
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk: async () => {
        try {
          await deletePortFingerprint(record.id);
          message.success(t('successfullyDeleted'));
          fetchData();
        } catch (err: any) {
          message.error(err?.message || t('OidLibrary.operateFailed'));
        }
      },
    });
  };

  const handleOpenAddModal = () => {
    form.resetFields();
    form.setFieldsValue({
      protocol: 'tcp',
      target_type: selectedType || undefined,
    });
    setModalOpen(true);
  };

  const handleAddSubmit = async () => {
    try {
      const values = await form.validateFields();
      setModalLoading(true);
      await createPortFingerprint({
        port: Number(values.port),
        target_type: values.target_type,
        protocol: 'tcp',
      });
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
      form.resetFields();
      fetchData({ current: 1 });
    } catch (err: any) {
      if (err?.errorFields) return;
      message.error(err?.message || t('OidLibrary.operateFailed'));
    } finally {
      setModalLoading(false);
    }
  };

  const columns = useMemo(
    () => [
      {
        title: t('OidLibrary.port'),
        dataIndex: 'port',
        key: 'port',
        width: 140,
        render: (port: number) => (
          <span className="font-mono font-medium text-[var(--color-text-1)]">{port}</span>
        ),
      },
      {
        title: t('OidLibrary.protocol'),
        dataIndex: 'protocol',
        key: 'protocol',
        width: 120,
        render: (proto: string) => (
          <Tag className="!m-0 !rounded !border-0 !bg-[var(--color-fill-2)] !px-1.5 !text-xs font-mono !text-[var(--color-text-2)] uppercase">
            {proto || 'tcp'}
          </Tag>
        ),
      },
      {
        title: t('OidLibrary.targetType'),
        dataIndex: 'target_type',
        key: 'target_type',
        render: (type: string) => (
          <div className="flex items-center gap-2">
            <span className="font-medium text-[var(--color-text-1)]">{getTargetTypeLabel(type)}</span>
            <span className="font-mono text-xs text-[var(--color-text-3)]">({type})</span>
          </div>
        ),
      },
      {
        title: t('OidLibrary.builtIn'),
        dataIndex: 'built_in',
        key: 'built_in',
        width: 140,
        render: (builtIn: boolean) => (
          <SourceOriginBadge kind={builtIn ? 'builtin' : 'custom'} />
        ),
      },
      {
        title: t('OidLibrary.enabled'),
        dataIndex: 'enabled',
        key: 'enabled',
        width: 100,
        render: (_: boolean, record: PortFingerprintItem) => (
          <PermissionWrapper
            requiredPermissions={['Add']}
            permissionPath={FEATURE_LIBRARY_PERMISSION_PATH}
            instPermissions={record.permission}
          >
            <Switch
              size="small"
              checked={record.enabled}
              onChange={(checked) => handleToggleEnabled(record, checked)}
            />
          </PermissionWrapper>
        ),
      },
      {
        title: t('common.actions'),
        key: 'operation',
        width: 120,
        render: (_: unknown, record: PortFingerprintItem) => (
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
    ],
    [t, handleToggleEnabled]
  );

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col overflow-hidden">
      <div className="shrink-0 px-4 pb-3 pt-4">
        <h2 className="m-0 text-[14.5px] font-semibold text-[var(--color-text-1)]">
          {t('OidLibrary.portIntroTitle')}
        </h2>
        <p className="mb-0 mt-1 text-xs text-[var(--color-text-3)]">
          {t('OidLibrary.portIntroMessage')}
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
            {(selectedType || searchPort) && (
              <Button onClick={handleResetFilter}>{t('common.reset')}</Button>
            )}
          </>
        )}
        searchProps={{
          allowClear: true,
          placeholder: t('common.searchKeywordPlaceholder'),
          'aria-label': t('common.searchKeywordPlaceholder'),
          value: searchPort,
          onChange: (e) => setSearchPort(e.target.value),
          onSearch: handleFilterChange,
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
          columns={columns}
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
        title={t('OidLibrary.addPortFingerprint')}
        open={modalOpen}
        confirmLoading={modalLoading}
        onCancel={() => setModalOpen(false)}
        onOk={handleAddSubmit}
        destroyOnClose
      >
        <Form form={form} layout="vertical" className="pt-2">
          <Form.Item
            label={t('OidLibrary.port')}
            name="port"
            rules={[
              { required: true, message: t('OidLibrary.portPlaceholder') },
              {
                validator: async (_, value) => {
                  if (value === undefined || value === null || value === '') return;
                  const num = Number(value);
                  if (!Number.isInteger(num) || num < 1 || num > 65535) {
                    throw new Error(t('OidLibrary.portPlaceholder'));
                  }
                },
              },
            ]}
          >
            <InputNumber
              min={1}
              max={65535}
              precision={0}
              placeholder="1-65535"
              className="w-full font-mono"
            />
          </Form.Item>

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

          <Form.Item label={t('OidLibrary.protocol')} name="protocol" initialValue="tcp">
            <Input disabled value="TCP" className="uppercase font-mono" />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
};

export default PortFingerprintPage;
