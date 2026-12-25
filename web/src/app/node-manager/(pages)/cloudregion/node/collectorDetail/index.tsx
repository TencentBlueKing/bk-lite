'use client';

import React, {
  useState,
  forwardRef,
  useImperativeHandle,
  useRef,
  useMemo,
  useEffect
} from 'react';
import {
  Tag,
  Button,
  Spin,
  Badge,
  Popconfirm,
  message,
  Space,
  Tabs
} from 'antd';
import {
  RightOutlined,
  GlobalOutlined,
  EditOutlined,
  ExclamationCircleOutlined,
  MenuFoldOutlined,
  MenuUnfoldOutlined
} from '@ant-design/icons';
import Icon from '@/components/icon';
import CompactEmptyState from '@/components/compact-empty-state';
import OperateDrawer from '@/components/operate-drawer';
import { useTranslation } from '@/utils/i18n';
import { useTelegrafMap } from '@/app/node-manager/hooks/node';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { STATUS_CODE_PRIORITY } from '@/app/node-manager/constants/cloudregion';
import {
  ModalSuccess,
  TableDataItem,
  ModalRef
} from '@/app/node-manager/types';
import {
  ConfigData,
  ConfigListProps
} from '@/app/node-manager/types/cloudregion';
import { Pagination } from '@/app/node-manager/types';
import useNodeManagerApi from '@/app/node-manager/api';
import useCloudId from '@/app/node-manager/hooks/useCloudRegionId';
import CustomTable from '@/components/custom-table';
import KeywordSearch from '@/components/keyword-search';
import ConfigModal from './configModal';
import ProbeLogPanel from '@/app/node-manager/components/probe-error-log/ProbeLogPanel';
import PermissionWrapper from '@/components/permission';
import { useUserInfoContext } from '@/context/userInfo';
import { useClientData } from '@/context/client';
import {
  getSoldModulePushTargets,
  hasSuccessfulModuleLink,
  type ModulePushStatusMap,
  type ModulePushTarget
} from '@/app/node-manager/utils/modulePush';
import {
  buildHostedCollectorCards,
  hostedCollectorRosterKey,
  resolveMainConfig
} from '@/app/node-manager/utils/collectorConfig';

interface CollectorDetailDrawerProps extends ModalSuccess {
  nodeStateEnum?: any;
  nodes?: TableDataItem[];
}

const CollectorDetailDrawer = forwardRef<ModalRef, CollectorDetailDrawerProps>(
  ({ onSuccess, nodeStateEnum = {}, nodes = [] }, ref) => {
    const { t } = useTranslation();
    const { convertToLocalizedTime } = useLocalizedTime();
    const statusMap = useTelegrafMap();
    const cloudId = useCloudId();
    const { getConfiglist, getChildConfig, deleteSubConfig, modulePush, getNodeList } =
      useNodeManagerApi();
    const commonContext = useUserInfoContext();
    const { clientData } = useClientData();
    const soldPushTargets = useMemo(
      () => getSoldModulePushTargets(clientData),
      [clientData]
    );
    const adminRef = useRef(commonContext?.roles || []);
    const isAdmin =
      adminRef.current.includes('admin') ||
      adminRef.current.includes('node--admin');
    const configModalRef = useRef<ModalRef>(null);
    const configAbortControllerRef = useRef<AbortController | null>(null);
    const configRequestIdRef = useRef<number>(0);
    const subConfigAbortControllerRef = useRef<AbortController | null>(null);
    const subConfigRequestIdRef = useRef<number>(0);
    const selectedCollectorRef = useRef<TableDataItem | null>(null);
    const [visible, setVisible] = useState<boolean>(false);
    const [selectedCollector, setSelectedCollector] =
      useState<TableDataItem | null>(null);
    const [collectors, setCollectors] = useState<TableDataItem[]>([]);
    const [form, setForm] = useState<TableDataItem>({});
    const [allConfigs, setAllConfigs] = useState<ConfigData[]>([]);
    const [mainConfig, setMainConfig] = useState<ConfigData | null>(null);
    const [mainConfigLoading, setMainConfigLoading] = useState<boolean>(false);
    const [subConfigs, setSubConfigs] = useState<any[]>([]);
    const [subConfigLoading, setSubConfigLoading] = useState<boolean>(false);
    const [modulePushLoading, setModulePushLoading] = useState<
      ModulePushTarget | null
    >(null);
    const [subConfigPagination, setSubConfigPagination] = useState<Pagination>({
      current: 1,
      total: 0,
      pageSize: 10
    });
    const [searchKeyword, setSearchKeyword] = useState<string>('');
    const [inputValue, setInputValue] = useState<string>('');
    const [detailTab, setDetailTab] = useState<'config' | 'log'>('config');
    const [listCollapsed, setListCollapsed] = useState(false);
    const [statusCollapsed, setStatusCollapsed] = useState(false);
    const rosterKeyRef = useRef('');

    useImperativeHandle(ref, () => ({
      showModal: ({ row, focusCollectorName, detailTab }) => {
        setVisible(true);
        setDetailTab(detailTab === 'log' ? 'log' : 'config');
        setListCollapsed(false);
        setStatusCollapsed(false);
        const filteredCollectors = buildHostedCollectorCards(
          row
        ) as TableDataItem[];
        rosterKeyRef.current = hostedCollectorRosterKey(filteredCollectors);
        setCollectors(filteredCollectors);
        setForm(row);
        selectedCollectorRef.current = null;
        setSelectedCollector(null);
        setMainConfig(null);
        if (filteredCollectors.length > 0) {
          const sortedCollectors = [...filteredCollectors].sort((a, b) => {
            const priorityA = STATUS_CODE_PRIORITY[a.status] || 999;
            const priorityB = STATUS_CODE_PRIORITY[b.status] || 999;
            return priorityA - priorityB;
          });
          const focusedName = String(focusCollectorName || '').trim();
          const focusedCollector = focusedName
            ? sortedCollectors.find(
              (item) =>
                String(item.collector_name || item.name || '').trim() ===
                  focusedName
            )
            : null;
          const firstCollector = focusedCollector || sortedCollectors[0];
          // 处理message为对象的情况
          if (
            firstCollector.message &&
            typeof firstCollector.message === 'object'
          ) {
            firstCollector.message =
              firstCollector.message?.final_message || '';
          }
          selectedCollectorRef.current = firstCollector;
          setSelectedCollector(firstCollector);
          setMainConfig(null);
          if (row.id) {
            loadAllConfigs(row.id as string);
          }
        }
      }
    }));

    useEffect(() => {
      if (!visible || form?.id == null) {
        return;
      }
      const fresh = nodes.find((item) => String(item.id) === String(form.id));
      if (!fresh) {
        return;
      }
      const cards = buildHostedCollectorCards(fresh) as TableDataItem[];
      const key = hostedCollectorRosterKey(cards);
      if (key === rosterKeyRef.current) {
        return;
      }
      rosterKeyRef.current = key;
      setCollectors(cards);
      setForm(fresh);
      const current = selectedCollectorRef.current;
      if (!current) {
        return;
      }
      const matched = cards.find(
        (item) => String(item.collector_id) === String(current.collector_id)
      );
      if (!matched) {
        selectedCollectorRef.current = null;
        setSelectedCollector(null);
        setMainConfig(null);
        return;
      }
      const next = { ...current, ...matched };
      selectedCollectorRef.current = next;
      setSelectedCollector(next);
    }, [nodes, visible, form?.id]);

    const applyMainConfig = (
      configs: ConfigData[],
      collector: TableDataItem | null,
      options?: { page?: number; configType?: string }
    ) => {
      let targetConfig = null;
      if (collector) {
        targetConfig = resolveMainConfig(configs, {
          collector_id:
            typeof collector.collector_id === 'string'
              ? collector.collector_id
              : undefined,
          configuration_id: collector.configuration_id
        });
      }
      if (targetConfig) {
        setMainConfig(targetConfig);
        loadSubConfigs({
          configId: targetConfig.key,
          page: options?.page,
          configType: options?.configType
        });
        return;
      }
      setMainConfig(null);
      setSubConfigs([]);
      setSubConfigPagination({ current: 1, total: 0, pageSize: 10 });
    };

    // 加载所有配置数据（只调用一次 config_node_asso 接口）
    const loadAllConfigs = async (nodeId: string) => {
      configAbortControllerRef.current?.abort();
      const abortController = new AbortController();
      configAbortControllerRef.current = abortController;
      const currentRequestId = ++configRequestIdRef.current;
      setMainConfigLoading(true);
      try {
        const configList = await getConfiglist(
          {
            cloud_region_id: cloudId,
            node_id: nodeId
          },
          { signal: abortController.signal }
        );
        if (currentRequestId !== configRequestIdRef.current) return;
        const configData: ConfigData[] = configList.map(
          (config: ConfigListProps) => ({
            ...config,
            key: config.id,
            operatingSystem: config.operating_system,
            configInfo: config.config_template || '',
            nodeCount: config.nodes?.length || 0,
            collector_name: config.collector_name || ''
          })
        );
        setAllConfigs(configData);
        applyMainConfig(configData, selectedCollectorRef.current);
      } catch (error) {
        console.error('Failed to load configs:', error);
      } finally {
        if (currentRequestId === configRequestIdRef.current) {
          setMainConfigLoading(false);
        }
      }
    };

    // 加载子配置
    const loadSubConfigs = async ({
      configId,
      page,
      pageSize,
      configType
    }: {
      configId: string;
      page?: number;
      pageSize?: number;
      configType?: string;
    }) => {
      subConfigAbortControllerRef.current?.abort();
      const abortController = new AbortController();
      subConfigAbortControllerRef.current = abortController;
      const currentRequestId = ++subConfigRequestIdRef.current;
      setSubConfigLoading(true);
      try {
        const params = {
          collector_config_id: configId,
          page: page || subConfigPagination.current,
          page_size: pageSize || subConfigPagination.pageSize,
          config_type: configType === undefined ? searchKeyword : configType
        };
        const res = await getChildConfig(params, {
          signal: abortController.signal
        });
        if (currentRequestId !== subConfigRequestIdRef.current) return;
        const data = res.items.map((item: any) => ({
          ...item,
          key: item.id
        }));
        setSubConfigs(data);
        setSubConfigPagination((prev) => ({
          ...prev,
          current: params.page,
          pageSize: params.page_size,
          total: res?.count || 0
        }));
      } catch (error) {
        console.error('Failed to load sub configs:', error);
      } finally {
        if (currentRequestId === subConfigRequestIdRef.current) {
          setSubConfigLoading(false);
        }
      }
    };

    const getSortedGroupedCollectors = () => {
      const groupedCollectors = collectors.reduce(
        (groups, collector) => {
          const status = collector.status.toString();
          if (!groups[status]) {
            groups[status] = [];
          }
          groups[status].push(collector);
          return groups;
        },
        {} as Record<string, TableDataItem[]>
      );
      return Object.entries(groupedCollectors).sort(([statusA], [statusB]) => {
        const priorityA = STATUS_CODE_PRIORITY[Number(statusA)] || 999;
        const priorityB = STATUS_CODE_PRIORITY[Number(statusB)] || 999;
        return priorityA - priorityB;
      });
    };

    const handleCancel = () => {
      configAbortControllerRef.current?.abort();
      subConfigAbortControllerRef.current?.abort();
      selectedCollectorRef.current = null;
      setVisible(false);
      setDetailTab('config');
      setListCollapsed(false);
      setStatusCollapsed(false);
      setCollectors([]);
      setSelectedCollector(null);
      setForm({});
      setAllConfigs([]);
      setMainConfig(null);
      setSubConfigs([]);
      setSubConfigPagination({ current: 1, total: 0, pageSize: 10 });
      setMainConfigLoading(false);
      setSubConfigLoading(false);
      setSearchKeyword('');
      setInputValue('');
    };

    const handleCollectorClick = (collector: TableDataItem) => {
      subConfigAbortControllerRef.current?.abort();
      setSubConfigs([]);
      setSubConfigPagination((pre) => ({
        ...pre,
        count: 0,
        current: 1
      }));
      setSearchKeyword('');
      setInputValue('');
      if (collector.message && typeof collector.message === 'object') {
        collector.message = collector.message?.final_message || '';
      }
      selectedCollectorRef.current = collector;
      setSelectedCollector(collector);
      setStatusCollapsed(false);
      applyMainConfig(allConfigs, collector, { page: 1, configType: '' });
    };

    // 处理主配置编辑
    const handleMainConfigEdit = () => {
      if (mainConfig) {
        configModalRef.current?.showModal({
          type: 'edit',
          form: mainConfig
        });
      }
    };

    // 处理子配置编辑
    const handleSubConfigEdit = (record: any) => {
      configModalRef.current?.showModal({
        type: 'edit_child',
        form: record
      });
    };

    // 配置弹窗成功回调
    const handleConfigModalSuccess = async (operateType: string) => {
      if (['add_child', 'edit_child'].includes(operateType)) {
        if (mainConfig) {
          await loadSubConfigs({ configId: mainConfig.key });
        }
        return;
      }
      if (form.id) {
        await loadAllConfigs(form.id as string);
      }
      onSuccess?.();
    };

    // 子配置表格列定义
    const subConfigColumns = [
      {
        title: t('node-manager.cloudregion.Configuration.collectionType'),
        dataIndex: 'collect_type',
        key: 'collect_type',
        width: 150,
        render: (text: string) => <Tag color="green">{text}</Tag>
      },
      {
        title: t('node-manager.cloudregion.Configuration.configurationType'),
        dataIndex: 'config_type',
        key: 'config_type',
        width: 150
      },
      {
        title: t('common.action'),
        key: 'action',
        dataIndex: 'action',
        width: 100,
        fixed: 'right' as const,
        render: (_: any, record: any) => (
          <>
            <PermissionWrapper requiredPermissions={['EditSubConfiguration']}>
              <Button type="link" onClick={() => handleSubConfigEdit(record)}>
                {t('common.edit')}
              </Button>
            </PermissionWrapper>
            {isAdmin && (
              <Popconfirm
                title={t(`common.prompt`)}
                description={t(
                  'node-manager.cloudregion.Configuration.deleteSubConfigWarning'
                )}
                okText={t('common.confirm')}
                cancelText={t('common.cancel')}
                onConfirm={() => {
                  handleDelete(record.key);
                }}
              >
                <Button type="link" danger className="ml-[10px]">
                  {t('common.delete')}
                </Button>
              </Popconfirm>
            )}
          </>
        )
      }
    ];

    const handleDelete = (id: number) => {
      setSubConfigLoading(true);
      deleteSubConfig(id)
        .then(() => {
          message.success(t('common.delSuccess'));
          loadSubConfigs({ configId: mainConfig?.key as string });
        })
        .catch(() => {
          setSubConfigLoading(false);
        });
    };

    const handleSubConfigTableChange = (pagination: any) => {
      setSubConfigPagination(pagination);
      if (mainConfig) {
        loadSubConfigs({
          configId: mainConfig.key,
          page: pagination.current,
          pageSize: pagination.pageSize
        });
      }
    };

    const handleSearch = (value: string) => {
      setSearchKeyword(value);
      setSubConfigPagination((prev) => ({ ...prev, current: 1 }));
      if (mainConfig) {
        loadSubConfigs({
          configId: mainConfig.key,
          page: 1,
          pageSize: subConfigPagination.pageSize,
          configType: value
        });
      }
    };

    const handleClearSearch = () => {
      setInputValue('');
      setSearchKeyword('');
      setSubConfigPagination((prev) => ({ ...prev, current: 1 }));
      if (mainConfig) {
        loadSubConfigs({
          configId: mainConfig.key,
          page: 1,
          pageSize: subConfigPagination.pageSize,
          configType: ''
        });
      }
    };

    const getStatusInfo = (status: number) => {
      return (
        statusMap[status] || {
          tagColor: '',
          color: '#000000',
          text: t('node-manager.cloudregion.node.unknown'),
          engText: 'Unknown',
          icon: (
            <div
              className="flex h-6 w-6 items-center justify-center rounded-lg bg-black/10"
            >
              <ExclamationCircleOutlined className="text-xs font-bold text-black" />
            </div>
          )
        }
      );
    };

    const getOSIcon = () => {
      const osValue = form?.operating_system;
      return (
        <Icon
          className="mr-[8px] center-align inline-block scale-[1.3]"
          type={osValue === 'linux' ? 'Linux' : 'Window-Windows'}
        />
      );
    };

    const getOSLabel = () => {
      const osValue = form?.operating_system;
      return nodeStateEnum?.os?.[osValue] || osValue;
    };

    const pushStatus = (form.push_status || {}) as ModulePushStatusMap;

    const formatPushState = (target: ModulePushTarget) => {
      const state = pushStatus?.[target]?.state;
      if (!state) {
        return t('node-manager.cloudregion.node.pushStateNone');
      }
      const key = `node-manager.cloudregion.node.pushState.${state}`;
      const translated = t(key);
      return translated === key ? state : translated;
    };

    const refreshNodeLinkage = async () => {
      if (!form.id) return;
      try {
        const res = await getNodeList({
          cloud_region_id: cloudId,
          page: 1,
          page_size: 1,
          filters: {
            id: [{ lookup_expr: 'exact', value: String(form.id) }]
          }
        });
        const latest = res?.items?.[0];
        if (latest) {
          setForm((prev) => ({
            ...prev,
            cmdb_id: latest.cmdb_id,
            monitor_id: latest.monitor_id,
            push_status: latest.push_status
          }));
        }
      } catch {
        // 推送已成功时列表刷新失败不阻断；下次打开详情会拿到最新值
      }
      onSuccess();
    };

    const handleModulePush = async (target: ModulePushTarget) => {
      if (!form.id) return;
      setModulePushLoading(target);
      try {
        await modulePush(form.id as string, [target]);
        message.success(t('common.operationSuccessful'));
        await refreshNodeLinkage();
      } finally {
        setModulePushLoading(null);
      }
    };

    const hostedCollectors = getSortedGroupedCollectors().flatMap(
      ([, items]) => items
    );
    const statusBodyText = [
      typeof selectedCollector?.message === 'string'
        ? selectedCollector.message
        : '',
      selectedCollector?.verbose_message || ''
    ]
      .filter(Boolean)
      .join('\n');
    const statusCanCollapse =
      statusBodyText.length > 80 ||
      statusBodyText.split('\n').filter((line) => line.trim()).length > 2;
    const statusBodyHidden = statusCanCollapse && statusCollapsed;

    const renderHostedCollectorCards = () =>
      hostedCollectors.map((collector) => {
        const collectorStatusInfo = getStatusInfo(collector.status);
        const selected =
          selectedCollector?.collector_id === collector.collector_id;
        return (
          <div
            key={collector.collector_id}
            className={`flex cursor-pointer items-center justify-between rounded border border-[var(--color-border-1)] border-l-4 p-3 transition-colors ${
              selected
                ? 'bg-[var(--color-bg-hover)]'
                : 'bg-[var(--color-bg-1)] hover:bg-[var(--color-bg-hover)]'
            }`}
            style={{ borderLeftColor: collectorStatusInfo.color }}
            onClick={() => handleCollectorClick(collector)}
          >
            <div className="flex min-w-0 flex-1 items-center">
              <div className="mr-2">{collectorStatusInfo.icon}</div>
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">
                  {collector.collector_name}
                </div>
                {collector.dispatch_stopped ? (
                  <div className="mt-1 text-xs text-[var(--color-text-3)]">
                    {t('node-manager.cloudregion.node.dispatchStopped')}
                  </div>
                ) : null}
                {collector.pack_version ? (
                  <div className="mt-1 text-xs text-[var(--color-text-3)]">
                    {t('node-manager.cloudregion.node.collectorVersion')}:{' '}
                    {collector.pack_version}
                    {collector.upgradeable
                      ? ` · ${t(
                        'node-manager.cloudregion.node.collectorUpgradeable',
                        '',
                        { version: collector.latest_version || '--' }
                      )}`
                      : ''}
                  </div>
                ) : null}
                <div
                  className="mt-1 text-xs"
                  style={{ color: collectorStatusInfo.color }}
                >
                  {collectorStatusInfo.text}
                </div>
              </div>
            </div>
            <RightOutlined className="ml-2 text-xs" />
          </div>
        );
      });

    const renderHostedListHeader = () => (
      <div className="mb-2 flex items-center">
        <b className="mr-2">
          {t('node-manager.cloudregion.node.hostedProgramList')}
        </b>
        <Badge
          size="small"
          count={collectors.length}
          showZero
          color="var(--color-fill-1)"
          className="bg-[var(--color-fill-2)] text-[var(--color-text-2)] shadow-none"
        />
        <Button
          type="text"
          size="small"
          className="ml-auto"
          icon={<MenuFoldOutlined />}
          onClick={() => setListCollapsed(true)}
        >
          {t('common.collapse')}
        </Button>
      </div>
    );

    return (
      <div>
        <OperateDrawer
          title={form?.name || '--'}
          subTitle={
            <>
              <Tag
                icon={<GlobalOutlined />}
                color="blue"
                className="text-[14px]"
              >
                {form?.ip || '--'}
              </Tag>
              {form?.operating_system && (
                <Tag color="green" icon={getOSIcon()} className="text-[14px]">
                  {getOSLabel()}
                </Tag>
              )}
            </>
          }
          headerExtra={
            <div className="text-xs text-[var(--color-text-3)]">
              {t('node-manager.cloudregion.node.lastReportTime')}：
              {form.updated_at ? convertToLocalizedTime(form.updated_at) : '--'}
            </div>
          }
          open={visible}
          width={800}
          destroyOnHidden
          styles={{
            body: {
              overflowX: 'hidden',
              overflowY: 'auto',
              scrollbarGutter: 'stable'
            }
          }}
          onClose={handleCancel}
        >
          {soldPushTargets.length > 0 && (
            <div className="mb-4 rounded border border-[var(--color-border-1)] bg-[var(--color-bg-1)] p-3">
              <div className="mb-2 font-medium text-[14px]">
                {t('node-manager.cloudregion.node.moduleLinkage')}
              </div>
              <div className="space-y-2 text-[12px] text-[var(--color-text-2)]">
                {soldPushTargets.includes('cmdb') && (
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Space size="middle" wrap>
                      <span>
                        {t('node-manager.cloudregion.node.cmdbId')}：
                        {form.cmdb_id || '--'}
                      </span>
                      <span>
                        {t('node-manager.cloudregion.node.pushStatus')}：
                        {formatPushState('cmdb')}
                      </span>
                    </Space>
                    <PermissionWrapper requiredPermissions={['Edit']}>
                      <Button
                        type="link"
                        size="small"
                        loading={modulePushLoading === 'cmdb'}
                        disabled={!!modulePushLoading}
                        onClick={() => void handleModulePush('cmdb')}
                      >
                        {hasSuccessfulModuleLink(
                          form.cmdb_id,
                          pushStatus,
                          'cmdb'
                        )
                          ? t('node-manager.cloudregion.node.resyncModule')
                          : t('node-manager.cloudregion.node.pushModule')}
                      </Button>
                    </PermissionWrapper>
                  </div>
                )}
                {soldPushTargets.includes('monitor') && (
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <Space size="middle" wrap>
                      <span>
                        {t('node-manager.cloudregion.node.monitorId')}：
                        {form.monitor_id || '--'}
                      </span>
                      <span>
                        {t('node-manager.cloudregion.node.pushStatus')}：
                        {formatPushState('monitor')}
                      </span>
                    </Space>
                    <PermissionWrapper requiredPermissions={['Edit']}>
                      <Button
                        type="link"
                        size="small"
                        loading={modulePushLoading === 'monitor'}
                        disabled={!!modulePushLoading}
                        onClick={() => void handleModulePush('monitor')}
                      >
                        {hasSuccessfulModuleLink(
                          form.monitor_id,
                          pushStatus,
                          'monitor'
                        )
                          ? t('node-manager.cloudregion.node.resyncModule')
                          : t('node-manager.cloudregion.node.pushModule')}
                      </Button>
                    </PermissionWrapper>
                  </div>
                )}
              </div>
              <div className="mt-2 text-[12px] text-[var(--color-text-3)]">
                {t('node-manager.cloudregion.node.modulePushNoCascade')}
              </div>
            </div>
          )}
          <div className="flex">
            {listCollapsed ? (
              <div className="flex w-[9.25rem] shrink-0 flex-col gap-1 border-r border-gray-200 pr-2">
                <Button
                  type="text"
                  size="small"
                  className="self-start px-1"
                  icon={<MenuUnfoldOutlined />}
                  onClick={() => setListCollapsed(false)}
                >
                  {t('common.expand')}
                </Button>
                {hostedCollectors.map((collector) => {
                  const collectorStatusInfo = getStatusInfo(collector.status);
                  const selected =
                    selectedCollector?.collector_id === collector.collector_id;
                  return (
                    <button
                      key={collector.collector_id}
                      type="button"
                      title={collector.collector_name}
                      className={`flex w-full items-center gap-1 rounded px-1 py-1 text-left ${
                        selected
                          ? 'bg-[var(--color-bg-hover)]'
                          : 'hover:bg-[var(--color-bg-hover)]'
                      }`}
                      style={
                        selected
                          ? {
                            boxShadow: `inset 2px 0 0 ${collectorStatusInfo.color}`
                          }
                          : undefined
                      }
                      onClick={() => handleCollectorClick(collector)}
                    >
                      <span className="shrink-0">{collectorStatusInfo.icon}</span>
                      <span className="line-clamp-2 min-w-0 flex-1 break-words text-xs font-medium leading-4">
                        {collector.collector_name}
                      </span>
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="w-1/3 shrink-0 border-r border-gray-200 pr-4">
                {renderHostedListHeader()}
                <div className="space-y-2">{renderHostedCollectorCards()}</div>
              </div>
            )}
            <div className="min-w-0 flex-1 pl-4">
              {selectedCollector ? (
                <div className="flex flex-col space-y-4">
                  <div className="flex min-w-0 items-center gap-2">
                    <span className="truncate text-sm font-medium">
                      {selectedCollector.collector_name}
                    </span>
                    {selectedCollector.pack_version ? (
                      <Tag className="mr-0">
                        {selectedCollector.pack_version}
                        {selectedCollector.upgradeable
                          ? ` → ${selectedCollector.latest_version || '--'}`
                          : ''}
                      </Tag>
                    ) : null}
                  </div>
                  <div className="rounded bg-[var(--color-fill-1)] px-4 py-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-sm font-semibold">
                        {t('node-manager.cloudregion.node.runningStatus')}
                      </span>
                      <div className="flex items-center gap-1">
                        {statusCanCollapse ? (
                          <Button
                            type="link"
                            size="small"
                            className="px-1"
                            onClick={() =>
                              setStatusCollapsed((collapsed) => !collapsed)
                            }
                          >
                            {statusCollapsed
                              ? t('common.expand')
                              : t('common.collapse')}
                          </Button>
                        ) : null}
                        <Tag
                          color={
                            getStatusInfo(selectedCollector.status).tagColor
                          }
                        >
                          {getStatusInfo(selectedCollector.status).text}
                        </Tag>
                      </div>
                    </div>
                    {statusBodyHidden ? null : (
                      <div
                        className="mt-2 text-xs"
                        style={{
                          color: getStatusInfo(selectedCollector.status).color
                        }}
                      >
                        <span className="flex items-center text-xs">
                          <span
                            className="mr-1 text-base"
                            style={{
                              color: getStatusInfo(selectedCollector.status)
                                .color
                            }}
                          >
                            {React.cloneElement(
                              getStatusInfo(selectedCollector.status).icon.props
                                .children,
                              {
                                style: {
                                  ...getStatusInfo(selectedCollector.status)
                                    .icon.props.children.props.style,
                                  fontSize: '14px'
                                }
                              }
                            )}
                          </span>
                          <span className="whitespace-pre-line">
                            {selectedCollector.message || '--'}
                          </span>
                        </span>
                        <p className="mt-[4px] whitespace-pre-line">
                          {selectedCollector.verbose_message || ''}
                        </p>
                      </div>
                    )}
                  </div>
                  <div className="flex items-center justify-between rounded bg-[var(--color-fill-1)] px-4 py-3">
                    <span className="text-sm font-semibold">
                      {t(
                        'node-manager.cloudregion.Configuration.mainConfiguration'
                      )}
                    </span>
                    <PermissionWrapper
                      requiredPermissions={['EditMainConfiguration']}
                    >
                      <Button
                        type="primary"
                        size="small"
                        icon={<EditOutlined />}
                        loading={mainConfigLoading}
                        disabled={!mainConfig?.key}
                        onClick={handleMainConfigEdit}
                      >
                        {t('common.edit')}
                      </Button>
                    </PermissionWrapper>
                  </div>
                  <Tabs
                    size="small"
                    className="[&_.ant-tabs-nav]:mb-4"
                    activeKey={detailTab}
                    onChange={(key) => setDetailTab(key as 'config' | 'log')}
                    items={[
                      {
                        key: 'config',
                        label: t('node-manager.cloudregion.node.config'),
                        children: (
                          <Spin spinning={mainConfigLoading}>
                              {mainConfig && (
                                <div className="flex flex-1 flex-col">
                                  <div className="flex flex-shrink-0 items-center justify-between rounded-t bg-[var(--color-fill-2)] p-[10px]">
                                    <span className="text-sm font-bold">
                                      {t(
                                        'node-manager.cloudregion.Configuration.subconfiguration'
                                      )}
                                    </span>
                                    <KeywordSearch
                                      placeholder={t(
                                        'node-manager.cloudregion.Configuration.searchPlaceholder'
                                      )}
                                      value={inputValue}
                                      onChange={(e) => setInputValue(e.target.value)}
                                      onSearch={handleSearch}
                                      onClear={handleClearSearch}
                                      allowClear
                                      className="w-60"
                                    />
                                  </div>
                                  <div className="flex-1">
                                    <CustomTable
                                      scroll={{
                                        y: !subConfigs?.length
                                          ? 'auto'
                                          : 'calc(100vh - 463px)',
                                        x: 'max-content'
                                      }}
                                      columns={subConfigColumns}
                                      dataSource={subConfigs}
                                      loading={subConfigLoading}
                                      rowKey="id"
                                      pagination={subConfigPagination}
                                      size="small"
                                      onChange={handleSubConfigTableChange}
                                    />
                                  </div>
                                </div>
                              )}
                          </Spin>
                        )
                      },
                      {
                        key: 'log',
                        label: t('node-manager.cloudregion.node.probeLogTab'),
                        children: (
                          <ProbeLogPanel
                            nodeId={String(form.id || '')}
                            collectorId={String(selectedCollector.collector_id || '')}
                            collectorName={String(selectedCollector.collector_name || '')}
                            active={visible && detailTab === 'log'}
                          />
                        )
                      }
                    ]}
                  />
                </div>
              ) : (
                <CompactEmptyState description={t('common.noData')} />
              )}
            </div>
          </div>
        </OperateDrawer>
        {/* 配置编辑弹窗 */}
        <ConfigModal
          ref={configModalRef}
          config={{ collectors: [] }}
          onSuccess={handleConfigModalSuccess}
        />
      </div>
    );
  }
);

CollectorDetailDrawer.displayName = 'CollectorDetailDrawer';
export default CollectorDetailDrawer;
