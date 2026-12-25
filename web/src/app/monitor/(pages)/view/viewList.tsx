'use client';
import React, { useEffect, useState, useRef, useMemo } from 'react';
import { Alert, Button, Dropdown, Form, Modal, Select, message } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import { DownOutlined } from '@ant-design/icons';
import CatalogScopeSegmented from '@/components/catalog-scope-segmented';
import useApiClient from '@/utils/request';
import useMonitorApi from '@/app/monitor/api';
import useIntegrationApi from '@/app/monitor/api/integration';
import useViewApi from '@/app/monitor/api/view';
import Permission from '@/components/permission';
import { useTranslation } from '@/utils/i18n';
import { useUnitTransform } from '@/app/monitor/hooks/useUnitTransform';
import { useSearchParams } from 'next/navigation';
import { useScreenAwareRouter } from '@/console-layout';
import ViewModal from './viewModal';
import EditInstance from '../integration/asset/editInstance';
import {
  ColumnItem,
  ModalRef,
  Pagination,
  TableDataItem,
  ObjectItem,
  MetricItem
} from '@/app/monitor/types';
import { ViewListProps, ViewPluginOption } from '@/app/monitor/types/view';
import { formatMonitorViewPluginTabs } from '@/app/monitor/utils/monitorViewPlugins';
import CustomTable from '@/components/custom-table';
import OperateModal from '@/components/operate-modal';
import TimeSelector from '@/components/time-selector';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { ListItem } from '@/types';
import { OBJECT_DEFAULT_ICON } from '@/app/monitor/constants';
import { resolveEntryDashboardUrl } from '@/app/monitor/dashboards/registry';
import { findProfessionalDashboardMeta, getProfessionalDashboardUrl } from '@/app/monitor/dashboards/metadata';
import { withDashboardReturnContext } from '@/app/monitor/dashboards/shared/utils';
import { encodeInstanceIdValuesParam } from '@/app/monitor/dashboards/shared/utils/instance';
import {
  getBaseObject,
  getDerivativeObjectNames
} from '@/app/monitor/utils/monitorObject';
import { findByMonitorId, sameMonitorId } from '@/app/monitor/utils/monitorIds';
import { wirelessApModelKind } from '@/app/monitor/utils/wirelessAp';
import { shouldSkipPeriodicRefresh } from '@/app/monitor/utils/metricRequestSlot';
import { fillInstanceListDisplayMetrics } from '@/app/monitor/utils/fillListDisplayMetrics';
import { getAssetSearchPlaceholderKey } from '@/app/monitor/utils/assetSearchPlaceholder';
import {
  DEFAULT_VIEW_FIXED_FIELD_KEYS,
  resolveViewColumns
} from './viewColumnPreference';
import {
  INSTANCE_VIEW_ACTION_KEY,
  buildInstanceViewColumns,
  buildReportTimeColumn,
  displayFieldKey,
  displayFieldParamKey,
  instanceListIncludesSpark
} from './instanceViewColumns';
import {
  readUrlColonyIds,
  readUrlTableSort,
  resolveColonyAfterEnumLoad
} from './viewListUrlPrefill';
import {
  GoToIntegrationButton,
  hasActiveInstanceQuery
} from './integrationOnboard';
const { Option } = Select;

const ViewList: React.FC<ViewListProps> = ({
  objects,
  objectId,
  showTab,
  updateTree
}) => {
  const { isLoading } = useApiClient();
  const { getMonitorMetrics, getInstanceList, getEffectivePlugins } =
    useMonitorApi();
  const { getPolicyGroups, joinPolicyGroup, leavePolicyGroup } = useIntegrationApi();
  const {
    getInstanceSearch,
    getInstanceDisplayMetrics,
    getInstanceQueryParams,
    getViewColumnPreference,
    saveViewColumnPreference
  } = useViewApi();
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const searchParams = useSearchParams();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { getEnumValueUnit } = useUnitTransform();
  const viewRef = useRef<ModalRef>(null);
  const instanceRef = useRef<ModalRef>(null);
  const timerRef = useRef<NodeJS.Timeout | null>(null);
  const abortControllerRef = useRef<AbortController | null>(null);
  const listInFlightRef = useRef(false);
  const requestIdRef = useRef<number>(0);
  const columnAbortControllerRef = useRef<AbortController | null>(null);
  const columnRequestIdRef = useRef<number>(0);
  const currentObjectIdRef = useRef<React.Key>(objectId);
  const colonyRef = useRef<string[]>([]);
  const nodeRef = useRef<string | null>(null);
  const columnFiltersRef = useRef<Record<string, string[]>>({});
  const searchTextRef = useRef('');
  const unassignedOnlyRef = useRef(false);
  const paginationRef = useRef<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20
  });
  const tableSortRef = useRef<{
    key: string;
    order: 'ascend' | 'descend';
  } | null>(null);
  const [searchText, setSearchText] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [unassignedOnly, setUnassignedOnly] = useState(false);
  const openedChainRef = useRef('');
  const [tableLoading, setTableLoading] = useState<boolean>(false);
  const [instancesLoaded, setInstancesLoaded] = useState(false);
  const [listLoadError, setListLoadError] = useState(false);
  const [tableData, setTableData] = useState<TableDataItem[]>([]);
  const [selectedInstanceIds, setSelectedInstanceIds] = useState<React.Key[]>([]);
  const [groupChoices, setGroupChoices] = useState<Array<{ id: number; name: string; is_default?: boolean }>>([]);
  const [batchGroupId, setBatchGroupId] = useState<number>();
  const [joinOpen, setJoinOpen] = useState(false);
  const [joinSubmitting, setJoinSubmitting] = useState(false);
  const [pagination, setPagination] = useState<Pagination>({
    current: 1,
    total: 0,
    pageSize: 20
  });
  const [tableSort, setTableSort] = useState<{
    key: string;
    order: 'ascend' | 'descend';
  } | null>(null);
  const [frequence, setFrequence] = useState<number>(0);
  const [plugins, setPlugins] = useState<ViewPluginOption[]>([]);
  const currentMonitorObject = findByMonitorId(objects, objectId);
  const actionHasExtraLink = (() => {
    const meta = findProfessionalDashboardMeta(
      currentMonitorObject?.name,
      currentMonitorObject?.display_name
    );
    const hasInterfaceView = Boolean(
      meta && ['switch', 'router', 'firewall', 'loadbalance'].includes(meta.key)
    );
    const hasApList =
      currentMonitorObject?.name === 'Wireless' &&
      objects.some((item) => item.name === 'Wireless AP');
    return hasInterfaceView || hasApList;
  })();
  const columns: ColumnItem[] = [
    buildReportTimeColumn({ t, convertToLocalizedTime }),
    {
      title: t('common.action'),
      key: INSTANCE_VIEW_ACTION_KEY,
      dataIndex: INSTANCE_VIEW_ACTION_KEY,
      width: actionHasExtraLink ? 280 : 184,
      fixed: 'right',
      render: (_, record) => {
        const apObject = objects.find((item) => item.name === 'Wireless AP');
        const parentLabel = record.instance_id_values?.[0];
        const showApList =
          currentObjectName === 'Wireless' &&
          Boolean(apObject && parentLabel) &&
          wirelessApModelKind(String(record.instance_id || '')) !== 'other';
        return (
          <span className="inline-flex items-center gap-4">
            <Button
              className="h-auto px-0"
              type="link"
              onClick={() => openViewModal(record)}
            >
              {t('common.detail')}
            </Button>
            <Button
              className="h-auto px-0"
              type="link"
              onClick={() => linkToDetial(record)}
            >
              {t('monitor.views.dashboard')}
            </Button>
            {interfaceViewUrl(record) ? (
              <Button
                className="h-auto px-0"
                type="link"
                onClick={() => router.push(interfaceViewUrl(record))}
              >
                {t('monitor.views.interfaceView', '接口视图')}
              </Button>
            ) : null}
            {showApList && apObject ? (
              <Button
                className="h-auto px-0"
                type="link"
                onClick={() => {
                  const params = new URLSearchParams({
                    objId: String(apObject.id),
                    'vm_params.instance_id': String(parentLabel),
                  });
                  router.push(`/monitor/view?${params.toString()}`);
                }}
              >
                {t('monitor.views.wirelessApList', 'AP 列表')}
              </Button>
            ) : null}
          </span>
        );
      }
    }
  ];
  const [tableColumn, setTableColumn] = useState<ColumnItem[]>(columns);
  const [columnPreference, setColumnPreference] = useState<string[] | null>(
    null
  );
  const [fixedColumnPreference, setFixedColumnPreference] = useState<
    string[] | null
  >(null);
  const [metrics, setMetrics] = useState<MetricItem[]>([]);
  const [node, setNode] = useState<string | null>(null);
  const [colony, setColony] = useState<string[]>([]);
  const [columnFilters, setColumnFilters] = useState<Record<string, string[]>>(
    {}
  );
  const [ipFilterOptions, setIpFilterOptions] = useState<string[]>([]);
  // 字段展示列（云平台子对象 IP）的候选取值，来源与 asset.ip 的候选值互相独立。
  const [fieldFilterOptions, setFieldFilterOptions] = useState<
    Record<string, string[]>
  >({});
  const [queryData, setQueryData] = useState<any[]>([]);
  const [nodeList, setNodeList] = useState<ListItem[]>([]);

  // 异步列加载收尾可能晚于 colony 更新；请求参数一律读 ref，避免跳转过滤被空闭包冲掉。
  useEffect(() => {
    colonyRef.current = colony;
  }, [colony]);
  useEffect(() => {
    nodeRef.current = node;
  }, [node]);
  useEffect(() => {
    columnFiltersRef.current = columnFilters;
  }, [columnFilters]);
  useEffect(() => {
    searchTextRef.current = appliedSearch;
  }, [appliedSearch]);
  useEffect(() => {
    unassignedOnlyRef.current = unassignedOnly;
  }, [unassignedOnly]);

  useEffect(() => {
    setSelectedInstanceIds([]);
    setJoinOpen(false);
    if (isLoading || !objectId) {
      setGroupChoices([]);
      return;
    }
    let cancelled = false;
    getPolicyGroups({ monitor_object_id: objectId, create_default: false })
      .then((data) => {
        if (cancelled) return;
        const list = Array.isArray(data) ? data : [];
        setGroupChoices(list);
        const preferred = list.find((item) => item.is_default) || list[0];
        setBatchGroupId(preferred?.id);
      })
      .catch(() => {
        if (!cancelled) setGroupChoices([]);
      });
    return () => {
      cancelled = true;
    };
  }, [getPolicyGroups, isLoading, objectId]);

  const policyGroupOptions = groupChoices.map((item) => ({
    value: item.id,
    label: item.is_default
      ? t('monitor.views.policyGroupDefaultName', '{name}（默认）', { name: item.name })
      : item.name
  }));

  const openJoinModal = () => {
    if (!batchGroupId) {
      const preferred = groupChoices.find((item) => item.is_default) || groupChoices[0];
      setBatchGroupId(preferred?.id);
    }
    setJoinOpen(true);
  };

  const submitJoinPolicyGroup = async () => {
    if (!batchGroupId) return;
    setJoinSubmitting(true);
    try {
      await joinPolicyGroup(batchGroupId, selectedInstanceIds.map(String));
      message.success(t('monitor.views.joinPolicyGroupSuccess'));
      setSelectedInstanceIds([]);
      setJoinOpen(false);
    } finally {
      setJoinSubmitting(false);
    }
  };

  const confirmLeavePolicyGroup = () => {
    Modal.confirm({
      title: t('monitor.views.leavePolicyGroup'),
      content: t('monitor.views.leavePolicyGroupHint'),
      centered: true,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      onOk: async () => {
        await leavePolicyGroup(selectedInstanceIds.map(String));
        message.success(t('monitor.views.leavePolicyGroupSuccess'));
        setSelectedInstanceIds([]);
      }
    });
  };
  useEffect(() => {
    paginationRef.current = pagination;
  }, [pagination]);
  useEffect(() => {
    tableSortRef.current = tableSort;
  }, [tableSort]);

  const sameStringArray = (left: string[], right: string[]) =>
    left.length === right.length && left.every((item) => right.includes(item));

  const resolveProcessHostFilterIds = (
    rawIds: string[],
    hostOptions: Array<{ id?: string; name?: string }>
  ) => {
    if (!rawIds.length) return rawIds;
    if (!hostOptions.length) return rawIds;
    const byId = new Map(
      hostOptions
        .filter((item) => item?.id != null && item.id !== '')
        .map((item) => [String(item.id), String(item.id)])
    );
    const byName = new Map(
      hostOptions
        .filter((item) => item?.name != null && item.name !== '' && item?.id != null)
        .map((item) => [String(item.name), String(item.id)])
    );
    return rawIds.map((raw) => byId.get(raw) || byName.get(raw) || raw);
  };

  const currentObjectName = useMemo(() => {
    return findByMonitorId(objects, objectId)?.name || '';
  }, [objects, objectId]);

  const instNamePlaceholder = useMemo(() => {
    const current = findByMonitorId(objects, objectId);
    const baseTarget = current ? getBaseObject(current, objects) : undefined;
    const title: string = baseTarget?.display_name || t('monitor.source');
    return title;
  }, [objects, objectId, t]);

  const isPod = useMemo(() => {
    return currentObjectName === 'Pod';
  }, [currentObjectName]);

  const isNode = useMemo(() => {
    return currentObjectName === 'Node';
  }, [currentObjectName]);

  const isProcess = useMemo(() => {
    return currentObjectName === 'Process';
  }, [currentObjectName]);

  const needsAssetIpFilter = useMemo(() => {
    const summaryColumns =
      findByMonitorId(objects, objectId)?.instance_summary_columns ||
      [];
    return summaryColumns.some((column) => column.fact === 'asset.ip');
  }, [objects, objectId]);

  // 带 role 的字段展示列（云平台子对象 IP、K8s Pod Namespace）：候选值需要后端下发。
  const roleFieldColumns = useMemo(() => {
    return (findByMonitorId(objects, objectId)?.display_fields || []).filter(
      (column) => column.type === 'field' && Boolean(column.role)
    );
  }, [objects, objectId]);

  const showMultipleConditions = useMemo(() => {
    const derivativeNames = getDerivativeObjectNames(objects).filter(
      (name) => !['Pod', 'Node'].includes(name)
    );
    return (
      derivativeNames.includes(currentObjectName) || showTab || isProcess
    );
  }, [objects, currentObjectName, showTab, isProcess]);

  // 顶栏只放「列头没有」的维度：Pod 节点；Process 主机已迁到列头；其它非 K8S 衍生对象仍用顶栏集群。
  const showTopFilterBar = useMemo(() => {
    if (isProcess) return false;
    if (showTab && isPod) return true;
    if (showTab && isNode) return false;
    return showMultipleConditions && !showTab;
  }, [isProcess, showTab, isPod, isNode, showMultipleConditions]);

  const resolvedColumns = useMemo(() => {
    return resolveViewColumns(
      tableColumn,
      columnPreference,
      ['action'],
      fixedColumnPreference,
      DEFAULT_VIEW_FIXED_FIELD_KEYS
    );
  }, [tableColumn, columnPreference, fixedColumnPreference]);

  // 动态处理进度条列宽度；列头过滤的 filteredValue 与状态同步（服务端过滤）。
  const displayColumns = useMemo(() => {
    const mergedIpOptions = Array.from(
      new Set(
        [
          ...ipFilterOptions,
          ...(columnFilters['asset.ip'] || []),
          ...tableData.flatMap((row) => {
            const facts = row?.summary_facts as
              | Record<string, unknown>
              | undefined;
            const factIp = facts?.['asset.ip'];
            const fallbackIp = row?.ip;
            return [factIp, fallbackIp]
              .filter((item) => item != null && item !== '')
              .map((item) => String(item).trim());
          })
        ].filter(Boolean)
      )
    ).sort();
    const assetIpFilters = mergedIpOptions.map((ip) => ({
      text: ip,
      value: ip
    }));

    // 字段展示列候选值：后端下发 + 当前页取值 + 已选值，与 asset.ip 的合并方式一致。
    const fieldFilters: Record<string, { text: string; value: string }[]> = {};
    roleFieldColumns.forEach((column) => {
      const binding = column.metrics?.[0];
      const paramKey = displayFieldParamKey(binding?.field);
      const dataKey = displayFieldKey(
        binding?.plugin,
        binding?.metric,
        binding?.field
      );
      const pageValues = tableData
        .map((row) => row?.[dataKey])
        .filter((value) => value != null && value !== '')
        .map((value) => String(value).trim());
      fieldFilters[paramKey] = Array.from(
        new Set(
          [
            ...(fieldFilterOptions[paramKey] || []),
            ...(columnFilters[paramKey] || []),
            ...pageValues
          ].filter(Boolean)
        )
      )
        .sort()
        .map((value) => ({ text: value, value }));
    });

    return resolvedColumns.columns.map((col: ColumnItem) => {
      let next: ColumnItem = col;
      if (col.type === 'progress') {
        next = {
          ...next,
          width: tableData.length > 0 ? 300 : undefined
        };
      }
      if (col.sorter) {
        next = {
          ...next,
          sortOrder:
            tableSort?.key === String(col.key) ? tableSort.order : null
        };
      }
      if (col.key === 'base_instance_name') {
        next = {
          ...next,
          filterMultiple: true,
          filterSearch: true,
          filteredValue: colony.length ? colony : null
        };
      }
      if (String(col.key) === 'summary_fact:asset.ip') {
        next = {
          ...next,
          filterMultiple: true,
          filterSearch: true,
          filterParam: 'asset.ip',
          filters: assetIpFilters.length ? assetIpFilters : undefined
        };
      }
      if (
        col.filterParam &&
        String(col.filterParam).startsWith('field:')
      ) {
        const options = fieldFilters[String(col.filterParam)] || [];
        next = {
          ...next,
          filters: options.length ? options : undefined
        };
      }
      const filterParam = next.filterParam as string | undefined;
      if (filterParam) {
        const selected = columnFilters[filterParam] || [];
        next = {
          ...next,
          filteredValue: selected.length ? selected : null
        };
      }
      if (String(col.key) === INSTANCE_VIEW_ACTION_KEY && unassignedOnly) {
        next = {
          ...next,
          width: 120,
          render: (_, record) => (
            <Button type="link" onClick={() => openAssignOrganization(record)}>
              {t('common.adjustOrganization')}
            </Button>
          )
        };
      }
      return next;
    });
  }, [
    resolvedColumns.columns,
    tableData,
    colony,
    columnFilters,
    ipFilterOptions,
    fieldFilterOptions,
    roleFieldColumns,
    tableSort,
    unassignedOnly,
    t
  ]);

  const fieldGroups = useMemo(() => {
    const metricKeys = new Set(
      (findByMonitorId(objects, objectId)?.display_fields || []).map(
        (field) => field.column_key
      )
    );
    const choosableFields = tableColumn.filter((column) => column.key !== 'action');
    return {
      choosableFields,
      groups: [
        {
          title: t('monitor.events.basicInformation'),
          key: 'baseInfo',
          child: choosableFields.filter((column) => !metricKeys.has(column.key))
        },
        {
          title: t('monitor.events.metricInformation'),
          key: 'metricInfo',
          child: choosableFields.filter((column) => metricKeys.has(column.key))
        }
      ].filter((group) => group.child.length > 0)
    };
  }, [objectId, objects, tableColumn, t]);

  useEffect(() => {
    if (isLoading) return;
    if (objectId && objects?.length) {
      currentObjectIdRef.current = objectId;
      cancelAllRequests();
      setColumnPreference(null);
      setFixedColumnPreference(null);
      setTableColumn(columns);
      setTableData([]);
      setInstancesLoaded(false);
      setListLoadError(false);
      setPagination((prev: Pagination) => ({
        ...prev,
        current: 1
      }));
      const targetObject = findByMonitorId(objects, objectId);
      const nextColony = readUrlColonyIds(searchParams, targetObject?.name);
      const nextSort =
        isPod || isNode
          ? readUrlTableSort(searchParams, targetObject?.display_fields)
          : null;
      setNode(null);
      nodeRef.current = null;
      setColony(nextColony);
      colonyRef.current = nextColony;
      setColumnFilters({});
      columnFiltersRef.current = {};
      setTableSort(nextSort);
      tableSortRef.current = nextSort;
      setIpFilterOptions([]);
      setFieldFilterOptions({});
      getColoumnAndData();
    }
    // searchParams 过滤/排序变更时也要重载（同对象再次跳转）
  }, [
    objectId,
    objects,
    isLoading,
    searchParams.get('vm_params.instance_id'),
    searchParams.get('ordering'),
    searchParams.get('order')
  ]);

  useEffect(() => {
    if (objectId && objects?.length && !isLoading) {
      onRefresh();
    }
  }, [pagination.current, pagination.pageSize]);

  useEffect(() => {
    if (!frequence) {
      clearTimer();
      return;
    }
    timerRef.current = setInterval(() => {
      if (shouldSkipPeriodicRefresh(listInFlightRef.current)) {
        return;
      }
      getAssetInsts(objectId, 'timer');
    }, frequence);
    return () => {
      clearTimer();
    };
  }, [
    frequence,
    objectId,
    pagination.current,
    pagination.pageSize,
    appliedSearch,
    unassignedOnly
  ]);

  // 条件过滤请求
  useEffect(() => {
    if (objectId && objects?.length && !isLoading) {
      onRefresh();
    }
  }, [colony, node, columnFilters, unassignedOnly]);

  // 组件卸载时取消未完成的请求
  useEffect(() => {
    return () => {
      cancelAllRequests();
    };
  }, []);

  const cancelAllRequests = () => {
    abortControllerRef.current?.abort();
    columnAbortControllerRef.current?.abort();
  };

  const updatePage = () => {
    onRefresh();
    updateTree?.();
  };

  const getParams = () => {
    // field:* 可能含逗号拼接的多 IP，必须传数组，不能 join(',')，否则后端拆开后无法精确匹配。
    const vm_params: Record<string, string | string[]> = {
      instance_id: colonyRef.current.join(','),
      node: nodeRef.current || ''
    };
    Object.entries(columnFiltersRef.current).forEach(([key, values]) => {
      if (!values?.length) {
        return;
      }
      vm_params[key] = key.startsWith('field:') ? [...values] : values.join(',');
    });
    const params = {
      page: paginationRef.current.current,
      page_size: paginationRef.current.pageSize,
      // 展示指标由限流异步批回填，主列表只返回实例行。
      add_metrics: false,
      name: searchTextRef.current,
      vm_params,
      ...(unassignedOnlyRef.current ? { unassigned: true } : {})
    };
    if (tableSortRef.current) {
      return {
        ...params,
        ordering: tableSortRef.current.key,
        order:
          tableSortRef.current.order === 'descend' ? ('desc' as const) : ('asc' as const)
      };
    }
    return params;
  };

  const getColoumnAndData = async () => {
    // 取消上一次未完成的列相关请求
    columnAbortControllerRef.current?.abort();
    const abortController = new AbortController();
    columnAbortControllerRef.current = abortController;
    const currentRequestId = ++columnRequestIdRef.current;
    const objParams = {
      monitor_object_id: String(objectId)
    };
    const targetObject = findByMonitorId(objects, objectId);
    const objName = targetObject?.name;
    const config = { signal: abortController.signal };
    const displayMetricNames = (targetObject?.display_fields || [])
      .flatMap((column) => column.metrics || [])
      .map((binding) => binding.metric)
      .filter(Boolean);
    const getMetrics = getMonitorMetrics(
      {
        ...objParams,
        ...(displayMetricNames.length
          ? { name_in: [...new Set(displayMetricNames)].join(',') }
          : {})
      },
      config
    );
    const shouldFetchQueryParams =
      showMultipleConditions || needsAssetIpFilter || roleFieldColumns.length > 0;
    setTableLoading(true);
    try {
      const res = await Promise.all([
        getMetrics,
        shouldFetchQueryParams &&
          getInstanceQueryParams(objName as string, objParams, config),
        getViewColumnPreference(objectId, config).catch(() => null)
      ]);
      // 检查是否是最新的请求
      if (currentRequestId !== columnRequestIdRef.current) {
        return;
      }
      const k8sQuery = res[1];
      setColumnPreference(res[2]?.field_keys || null);
      setFixedColumnPreference(
        res[2] == null
          ? null
          : Array.isArray(res[2].fixed_field_keys)
            ? res[2].fixed_field_keys
            : null
      );
      let queryForm: any[] = [];
      if (k8sQuery?.cluster) {
        queryForm = k8sQuery?.cluster || [];
        setNodeList(k8sQuery?.node || []);
      } else if (Array.isArray(k8sQuery) || Array.isArray(k8sQuery?.items)) {
        const parentEnum = Array.isArray(k8sQuery)
          ? k8sQuery
          : k8sQuery.items;
        queryForm = parentEnum.map((item: any) => {
          if (typeof item === 'string') {
            return { id: item, child: [] };
          }
          return {
            id: item?.id,
            name: item?.name || '',
            child: []
          };
        });
      } else {
        queryForm = [];
      }
      const nextIpOptions = Array.isArray(k8sQuery?.asset_ips)
        ? k8sQuery.asset_ips
          .map((ip: unknown) => String(ip || '').trim())
          .filter(Boolean)
        : [];
      setIpFilterOptions(nextIpOptions);
      const rawFieldOptions = k8sQuery?.field_options;
      const nextFieldOptions: Record<string, string[]> = {};
      if (rawFieldOptions && typeof rawFieldOptions === 'object') {
        Object.entries(rawFieldOptions).forEach(([key, values]) => {
          nextFieldOptions[key] = Array.isArray(values)
            ? values.map((value) => String(value || '').trim()).filter(Boolean)
            : [];
        });
      }
      setFieldFilterOptions(nextFieldOptions);
      setQueryData(queryForm);
      if (objName === 'Process' && colonyRef.current.length) {
        const resolved = resolveProcessHostFilterIds(
          colonyRef.current,
          queryForm
        );
        if (!sameStringArray(resolved, colonyRef.current)) {
          colonyRef.current = resolved;
          setColony(resolved);
        }
      }
      const nextColony = resolveColonyAfterEnumLoad(objName, colonyRef.current);
      if (!sameStringArray(nextColony, colonyRef.current)) {
        colonyRef.current = nextColony;
        setColony(nextColony);
      }
      setMetrics(res[0].items);
      if (objName) {
        const actionColumn = columns.find(
          (column) => column.key === INSTANCE_VIEW_ACTION_KEY
        );
        setTableColumn([
          ...buildInstanceViewColumns({
            objects,
            targetObject,
            t,
            convertToLocalizedTime,
            metrics: res[0].items,
            getEnumValueUnit,
            objectId,
            queryData: queryForm,
            ipFilterOptions: nextIpOptions,
            fieldFilterOptions: nextFieldOptions,
            includeDimensionTooltip: true,
            includeSpark: instanceListIncludesSpark(objName)
          }),
          ...(actionColumn ? [actionColumn] : [])
        ]);
        if (currentRequestId !== columnRequestIdRef.current) {
          return;
        }
        onRefresh();
      }
    } finally {
      if (currentRequestId !== columnRequestIdRef.current) {
        return;
      }
      // 无效 objectId 或未触发实例列表刷新时，避免 loading 永久遮罩主内容区。
      if (!objName) {
        setTableLoading(false);
      }
    }
  };

  const clearTimer = () => {
    if (timerRef.current) clearInterval(timerRef.current);
    timerRef.current = null;
  };

  const handleTableChange = (
    pagination: any,
    filters?: Record<string, (React.Key | boolean)[] | null>,
    sorter?: any
  ) => {
    let filterChanged = false;
    if (filters) {
      if ('base_instance_name' in filters) {
        const raw = filters.base_instance_name;
        const next = Array.isArray(raw)
          ? raw.map((item) => String(item))
          : [];
        if (!sameStringArray(next, colony)) {
          setColony(next);
          colonyRef.current = next;
          setNode(null);
          nodeRef.current = null;
          filterChanged = true;
        }
      }
      const nextColumnFilters = { ...columnFilters };
      let columnFilterChanged = false;
      tableColumn.forEach((col) => {
        const filterParam = col.filterParam as string | undefined;
        if (!filterParam || !(String(col.key) in filters)) {
          return;
        }
        const raw = filters[String(col.key)];
        const next = Array.isArray(raw)
          ? raw.map((item) => String(item))
          : [];
        const prev = nextColumnFilters[filterParam] || [];
        if (!sameStringArray(next, prev)) {
          if (next.length) {
            nextColumnFilters[filterParam] = next;
          } else {
            delete nextColumnFilters[filterParam];
          }
          columnFilterChanged = true;
        }
      });
      if (columnFilterChanged) {
        setColumnFilters(nextColumnFilters);
        columnFiltersRef.current = nextColumnFilters;
        filterChanged = true;
      }
    }
    if (filterChanged) {
      setTableData([]);
      setPagination((prev: Pagination) => ({
        ...prev,
        current: 1
      }));
      return;
    }

    const sorterResult = Array.isArray(sorter) ? sorter[0] : sorter;
    const nextKey =
      sorterResult?.order &&
      (sorterResult.columnKey != null || sorterResult.field != null)
        ? String(sorterResult.columnKey ?? sorterResult.field)
        : '';
    const nextOrder =
      sorterResult?.order === 'ascend' || sorterResult?.order === 'descend'
        ? sorterResult.order
        : null;
    const nextSort =
      nextKey && nextOrder ? { key: nextKey, order: nextOrder } : null;
    const sortChanged =
      (tableSortRef.current?.key || '') !== (nextSort?.key || '') ||
      (tableSortRef.current?.order || null) !== (nextSort?.order || null);
    if (sortChanged) {
      setTableSort(nextSort);
      tableSortRef.current = nextSort;
      if (paginationRef.current.current !== 1) {
        setPagination((prev: Pagination) => ({
          ...prev,
          current: 1
        }));
      } else {
        onRefresh();
      }
      return;
    }

    setPagination(pagination);
  };

  const getAssetInsts = async (objectId: React.Key, type?: string) => {
    // 检查 objectId 是否还是当前活跃的，取消现有请求，再获取新的
    if (objectId !== currentObjectIdRef.current) {
      return;
    }
    if (type === 'timer' && shouldSkipPeriodicRefresh(listInFlightRef.current)) {
      return;
    }
    if (type !== 'timer') {
      abortControllerRef.current?.abort();
    } else if (listInFlightRef.current) {
      return;
    }
    const abortController = new AbortController();
    abortControllerRef.current = abortController;
    const currentRequestId = ++requestIdRef.current;
    const params = getParams();
    if (type === 'clear') {
      params.name = '';
    }
    try {
      listInFlightRef.current = true;
      setTableLoading(type !== 'timer');
      const request = showMultipleConditions
        ? getInstanceSearch
        : getInstanceList;
      const data = await request(objectId, params, {
        signal: abortController.signal
      });
      const results = data.results || [];
      const applied =
        currentRequestId === requestIdRef.current &&
        objectId === currentObjectIdRef.current;
      // 检查是否是最新的请求且 objectId 仍然匹配
      if (applied) {
        setTableData(results);
        setListLoadError(false);
        setPagination((prev: Pagination) => ({
          ...prev,
          total: data.count || 0
        }));
        setTableLoading(false);
        const filled = await fillInstanceListDisplayMetrics({
          rows: results,
          signal: abortController.signal,
          isCurrent: () =>
            currentRequestId === requestIdRef.current &&
            objectId === currentObjectIdRef.current,
          fetchBatch: async (instanceIds, signal) => {
            const includeSpark = instanceListIncludesSpark(
              findByMonitorId(objects, objectId)?.name
            );
            const payload = await getInstanceDisplayMetrics(
              objectId,
              {
                instance_ids: instanceIds,
                ...(includeSpark ? { include_spark: true } : {}),
                ...(unassignedOnlyRef.current ? { unassigned: true } : {})
              },
              { signal }
            );
            return payload?.results || [];
          }
        });
        const stillCurrent = () =>
          currentRequestId === requestIdRef.current &&
          objectId === currentObjectIdRef.current &&
          !abortController.signal.aborted;
        if (stillCurrent()) {
          setTableData(filled);
        }
      }
    } catch (error: any) {
      if (error?.name === 'CanceledError' || error?.code === 'ERR_CANCELED' || abortController.signal.aborted) {
        return;
      }
      if (
        currentRequestId === requestIdRef.current &&
        objectId === currentObjectIdRef.current
      ) {
        setListLoadError(true);
      }
    } finally {
      if (abortControllerRef.current === abortController) {
        listInFlightRef.current = false;
      }
      // 只有当前请求且 objectId 匹配才更新 loading 状态
      if (
        currentRequestId === requestIdRef.current &&
        objectId === currentObjectIdRef.current
      ) {
        setTableLoading(false);
        setInstancesLoaded(true);
      }
    }
  };

  const interfaceViewUrl = (app: TableDataItem) => {
    const monitorItem = objects.find(
      (item: ObjectItem) => sameMonitorId(item.id, objectId)
    );
    const meta = findProfessionalDashboardMeta(
      monitorItem?.name,
      monitorItem?.display_name
    );
    if (!meta || !['switch', 'router', 'firewall', 'loadbalance'].includes(meta.key)) {
      return '';
    }
    const encodedIdValues = encodeInstanceIdValuesParam(
      app.instance_id_values
    );
    const row: Record<string, string> = {
      monitorObjId: String(objectId || ''),
      name: monitorItem?.name || '',
      monitorObjDisplayName: monitorItem?.display_name || '',
      icon: monitorItem?.icon || OBJECT_DEFAULT_ICON,
      instance_id: String(app.instance_id || ''),
      instance_name: String(app.instance_name || ''),
      instance_id_values: encodedIdValues,
      instance_id_keys: Array.isArray(monitorItem?.instance_id_keys)
        ? monitorItem.instance_id_keys.join(',')
        : 'instance_id'
    };
    const params = withDashboardReturnContext(new URLSearchParams(row), {
      objectId: String(objectId || ''),
      objectName: String(monitorItem?.display_name || monitorItem?.name || '')
    });
    params.set('view', 'interfaces');
    return getProfessionalDashboardUrl(
      monitorItem?.name,
      monitorItem?.display_name,
      params.toString()
    );
  };

  const linkToDetial = (app: TableDataItem) => {
    const monitorItem = objects.find(
      (item: ObjectItem) => sameMonitorId(item.id, objectId)
    );
    const encodedIdValues = encodeInstanceIdValuesParam(
      app.instance_id_values
    );
    const row: Record<string, string> = {
      monitorObjId: String(objectId || ''),
      name: monitorItem?.name || '',
      monitorObjDisplayName: monitorItem?.display_name || '',
      icon: monitorItem?.icon || OBJECT_DEFAULT_ICON,
      instance_id: String(app.instance_id || ''),
      instance_name: String(app.instance_name || ''),
      instance_id_values: encodedIdValues,
      instance_id_keys: Array.isArray(monitorItem?.instance_id_keys)
        ? monitorItem.instance_id_keys.join(',')
        : 'instance_id'
    };
    const params = withDashboardReturnContext(new URLSearchParams(row), {
      objectId: String(objectId || ''),
      objectName: String(monitorItem?.display_name || monitorItem?.name || '')
    });
    const professionalDashboardUrl = resolveEntryDashboardUrl({
      monitorObjectName: monitorItem?.name,
      monitorObjectDisplayName: monitorItem?.display_name,
      instancePlugins: Array.isArray(app.plugins) ? app.plugins : undefined,
      queryString: params.toString(),
    });
    const targetUrl =
      professionalDashboardUrl || `/monitor/view/detail?${params.toString()}`;
    router.push(targetUrl);
  };

  const onFrequenceChange = (val: number) => {
    setFrequence(val);
  };

  const onRefresh = () => {
    getAssetInsts(objectId);
  };

  const handleSelectFields = async (
    fieldKeys: string[],
    fixedFieldKeys: string[] = []
  ) => {
    const targetObjectId = objectId;
    await saveViewColumnPreference(
      targetObjectId,
      fieldKeys,
      fixedFieldKeys
    );
    if (currentObjectIdRef.current === targetObjectId) {
      setColumnPreference(fieldKeys);
      setFixedColumnPreference(fixedFieldKeys);
      message.success(t('common.saveSuccess'));
    }
  };

  const submitSearch = (value: string) => {
    setSearchText(value);
    setAppliedSearch(value);
    searchTextRef.current = value;
    if (pagination.current !== 1) {
      setPagination((prev: Pagination) => ({
        ...prev,
        current: 1
      }));
      return;
    }
    getAssetInsts(objectId, value ? undefined : 'clear');
  };

  const openViewModal = async (row: TableDataItem, chainHop = '') => {
    const effectivePlugins = await getEffectivePlugins(objectId, {
      instance_id: row.instance_id
    });
    const monitorItem = findByMonitorId(objects, objectId);
    setPlugins(
      formatMonitorViewPluginTabs(effectivePlugins || [], {
        objectDisplayName:
          monitorItem?.display_name || monitorItem?.name || ''
      })
    );
    viewRef.current?.showModal({
      title: t('monitor.views.indexView'),
      type: 'add',
      form: {
        ...row,
        chainHop,
        chainPolicyId: searchParams.get('policy_id') || '',
        chainAlertId: searchParams.get('alert_id') || ''
      }
    });
  };

  useEffect(() => {
    const instanceId = searchParams.get('chain_instance');
    const hop = searchParams.get('chain_hop') || '';
    if (!instanceId || !objectId) return;
    const token = `${String(objectId)}:${instanceId}:${hop}`;
    if (openedChainRef.current === token || tableLoading) return;
    openedChainRef.current = token;
    const row = tableData.find((item) => String(item.instance_id || '') === instanceId);
    if (row) {
      openViewModal(row, hop || 'data');
      return;
    }
    getInstanceList(objectId, { page: 1, page_size: 1, instance_id: instanceId })
      .then((data: { results?: TableDataItem[] }) => {
        const target = data?.results?.[0];
        if (target) openViewModal(target, hop || 'data');
      })
      .catch(() => undefined);
  }, [objectId, searchParams, tableData, tableLoading]);

  const openAssignOrganization = (row: TableDataItem) => {
    instanceRef.current?.showModal({
      title: t('common.adjustOrganization'),
      type: 'edit',
      form: row
    });
  };

  const handleColonyChange = (id: string) => {
    const next = id ? [id] : [];
    colonyRef.current = next;
    setColony(next);
    setNode(null);
    nodeRef.current = null;
    setTableData([]);
    setPagination((prev: Pagination) => ({
      ...prev,
      current: 1
    }));
  };

  const instanceQueryActive = hasActiveInstanceQuery({
    searchText: appliedSearch,
    unassignedOnly,
    colony,
    node,
    columnFilters
  });
  const showEmptyInstanceGuide =
    instancesLoaded &&
    !tableLoading &&
    !listLoadError &&
    tableData.length === 0 &&
    pagination.total === 0 &&
    !instanceQueryActive;
  const showToolbarGoToIntegration = instancesLoaded && !listLoadError && !showEmptyInstanceGuide;

  const handleNodeChange = (id: string) => {
    setNode(id);
    nodeRef.current = id;
    setTableData([]);
    setPagination((prev: Pagination) => ({
      ...prev,
      current: 1
    }));
  };

  return (
    <div className="flex h-full min-h-0 w-full min-w-0 flex-col">
      <div className="mb-4 flex shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-3">
        <div className="flex min-w-0 flex-wrap items-center gap-2">
          <KeywordSearch
            allowClear
            className="w-60"
            placeholder={t(
              getAssetSearchPlaceholderKey(findByMonitorId(objects, objectId))
            )}
            aria-label={t(
              getAssetSearchPlaceholderKey(findByMonitorId(objects, objectId))
            )}
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            onSearch={submitSearch}
          />
          {showTopFilterBar ? (
            <div className="flex flex-wrap items-center gap-y-2">
              <span className="mr-2.5 text-sm">
                {t('monitor.views.filterOptions')}
              </span>
              {showTab && isPod && (
                <Select
                  value={node}
                  allowClear
                  showSearch
                  style={{ width: 240 }}
                  placeholder={t('monitor.views.node')}
                  onChange={handleNodeChange}
                >
                  {nodeList.map((item: ListItem, index: number) => (
                    <Option key={index} value={item.id}>
                      {item.name}
                    </Option>
                  ))}
                </Select>
              )}
              {!showTab && (
                <Select
                  value={colony[0] || null}
                  allowClear
                  showSearch
                  style={{ width: 240 }}
                  placeholder={instNamePlaceholder}
                  onChange={handleColonyChange}
                >
                  {queryData.map((item) => (
                    <Option key={item.id} value={item.id}>
                      {item.name || item.id}
                    </Option>
                  ))}
                </Select>
              )}
            </div>
          ) : null}
          <CatalogScopeSegmented
            appearance="checkbox"
            unassignedOnly={unassignedOnly}
            onChange={(checked) => {
              setUnassignedOnly(checked);
              setPagination((prev) => ({
                ...prev,
                current: 1
              }));
            }}
          />
        </div>
        <div className="flex flex-wrap items-center gap-4">
          {showToolbarGoToIntegration ? (
            <GoToIntegrationButton objectId={objectId} variant="link" />
          ) : null}
          <Permission requiredPermissions={['Edit']} permissionPath="/monitor/event/strategy">
            <Dropdown
              disabled={!selectedInstanceIds.length}
              menu={{
                items: [
                  {
                    key: 'join',
                    label: t('monitor.views.joinOrReplacePolicyGroup'),
                    onClick: openJoinModal
                  },
                  {
                    key: 'leave',
                    label: t('monitor.views.leavePolicyGroup'),
                    onClick: confirmLeavePolicyGroup
                  }
                ]
              }}
            >
              <Button
                aria-label={
                  selectedInstanceIds.length
                    ? t('monitor.views.batchActionsWithCount', '批量操作 ({count})', {
                      count: selectedInstanceIds.length
                    })
                    : t('monitor.views.batchActions')
                }
                disabled={!selectedInstanceIds.length}
              >
                {selectedInstanceIds.length
                  ? t('monitor.views.batchActionsWithCount', '批量操作 ({count})', {
                    count: selectedInstanceIds.length
                  })
                  : t('monitor.views.batchActions')}
                <DownOutlined aria-hidden="true" />
              </Button>
            </Dropdown>
          </Permission>
          <TimeSelector
            onlyRefresh
            className="[&>div]:!ml-0"
            onFrequenceChange={onFrequenceChange}
            onRefresh={updatePage}
          />
        </div>
      </div>
      <OperateModal
        width={480}
        title={t('monitor.views.joinOrReplacePolicyGroup')}
        open={joinOpen}
        onCancel={() => {
          if (!joinSubmitting) setJoinOpen(false);
        }}
        footer={
          <div className="flex justify-end gap-2">
            <Button disabled={joinSubmitting} onClick={() => setJoinOpen(false)}>
              {t('common.cancel')}
            </Button>
            <Button
              type="primary"
              loading={joinSubmitting}
              disabled={!batchGroupId}
              onClick={() => void submitJoinPolicyGroup()}
            >
              {t('common.confirm')}
            </Button>
          </div>
        }
      >
        <Alert
          className="mb-4"
          type="info"
          showIcon
          message={t('monitor.views.selectedHostCount', '已选 {count} 台', {
            count: selectedInstanceIds.length
          })}
          description={t('monitor.views.joinPolicyGroupHint')}
        />
        <Form layout="vertical">
          <Form.Item label={t('monitor.integrations.policyGroup')} required>
            <Select
              placeholder={t('monitor.views.selectPolicyGroup')}
              value={batchGroupId}
              options={policyGroupOptions}
              onChange={setBatchGroupId}
            />
          </Form.Item>
        </Form>
      </OperateModal>
      <div className="min-h-0 flex-1 overflow-hidden">
      {listLoadError ? (
        <Alert
          className="mb-3"
          type="error"
          showIcon
          message={t('common.loadListFailed')}
          action={(
            <Button size="small" onClick={() => getAssetInsts(objectId)}>
              {t('common.retry')}
            </Button>
          )}
        />
      ) : null}
      {currentObjectName === 'Wireless AP' && !tableLoading && !listLoadError && tableData.length === 0
        ? renderWirelessApEmpty(colony[0] || '', t)
        : null}
      {listLoadError && !tableData.length ? null : (
      <CustomTable
        scroll={{
          x: 'max-content'
        }}
        columns={displayColumns}
        dataSource={tableData}
        pagination={pagination}
        loading={tableLoading}
        rowKey="instance_id"
        rowSelection={{
          selectedRowKeys: selectedInstanceIds,
          onChange: (keys) => setSelectedInstanceIds(keys)
        }}
        fieldSetting={{
          showSetting: true,
          displayFieldKeys: resolvedColumns.fieldKeys,
          choosableFields: fieldGroups.choosableFields,
          groupFields: fieldGroups.groups,
          searchable: true,
          modalWidth: 900,
          enableFixedFields: true,
          fixedFieldKeys:
            fixedColumnPreference == null ? undefined : fixedColumnPreference,
          defaultFixedFieldKeys: DEFAULT_VIEW_FIXED_FIELD_KEYS
        }}
        onSelectFields={handleSelectFields}
        onChange={handleTableChange}
        locale={
          showEmptyInstanceGuide
            ? {
              emptyText: (
                <div className="flex flex-col items-center gap-2 py-6">
                  <span className="text-xs leading-4 text-[var(--color-text-3)]">
                    {t('monitor.views.emptyInstanceGuide')}
                  </span>
                  <GoToIntegrationButton objectId={objectId} variant="primary" />
                </div>
              )
            }
            : undefined
        }
      ></CustomTable>
      )}
      </div>
      <ViewModal
        ref={viewRef}
        plugins={plugins}
        monitorObject={objectId}
        metrics={metrics}
        objects={objects}
        monitorName={findByMonitorId(objects, objectId)?.name || ''}
      />
      <EditInstance
        ref={instanceRef}
        organizationList={[]}
        onSuccess={onRefresh}
      />
    </div>
  );
};
function renderWirelessApEmpty(
  parentId: string,
  t: (key: string, fallback?: string) => string
) {
  const kind = wirelessApModelKind(parentId);
  if (!parentId || kind === 'other') return null;
  const message =
    kind === 'unsupported'
      ? t('monitor.views.wirelessApUnsupported', '该型号未采集逐 AP 数据')
      : t(
        'monitor.views.wirelessApEmpty',
        '尚未发现 AP。升级前接入的 AC 需要重新下发采集配置'
      );
  return <Alert className="mb-2" type="info" showIcon message={message} />;
}

export default ViewList;
