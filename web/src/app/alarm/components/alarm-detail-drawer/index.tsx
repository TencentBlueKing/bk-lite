'use client';

import ItsmTicket from '@/app/alarm/components/itsm-ticket';

import React, {
  forwardRef,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  Spin,
  Tabs,
  Tag,
  Timeline,
  Tooltip,
} from 'antd';
import { ClockCircleOutlined, CopyOutlined } from '@ant-design/icons';
import AlarmBaseInfo from '@/app/alarm/components/alarm-base-info';
import ContentFormDrawer from '@/components/content-form-drawer';
import AlarmEventTable, {
  type AlarmEventTableItem,
  type AlarmEventLevelOption,
} from '@/app/alarm/components/alarm-event-table';
import AlarmAction from '@/app/alarm/components/alarm-action';
import CompactEmptyState from '@/components/compact-empty-state';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import EventLevelTag from '@/app/alarm/components/event-level-tag';
import Icon from '@/components/icon';
import { useCopy } from '@/hooks/useCopy';
import { useTranslation } from '@/utils/i18n';
import { monitorInstanceDetailHref } from '@/utils/embeddedModuleHref';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import type {
  AlarmActionContextProps,
  AlarmActionRowData,
} from '@/app/alarm/components/alarm-action/types';
import type { MonitorObjectSnapshot } from '@/app/alarm/types/alarms';
import {
  AlarmObjectSwitcher,
  PublicWidgetPane,
  useAlarmPublicWidgets,
} from '@/app/alarm/components/public-widget-pane';
import {
  readAlarmLogAlertId,
  readAlarmServiceId,
} from '@/app/alarm/utils/alarmSnapshotObjects';
import { buildAlarmApmReplayWindow } from '@/app/alarm/utils/alarmApmReplayWindow';

export interface AlarmDetailLevelOption {
  color?: string;
  icon?: string;
  label: string;
  value: string;
}

const toEventLevelOptions = (
  options: AlarmDetailLevelOption[]
): AlarmEventLevelOption[] =>
  options.map((option) => ({
    value: option.value,
    label: option.label,
    color: option.color,
    icon: option.icon,
  }));

export type AlarmDetailEventItem = AlarmEventTableItem;

export interface AlarmDetailLogItem {
  created_at?: string;
  operator?: string;
  operator_object?: string;
  overview?: string;
  [key: string]: unknown;
}

export interface AlarmDetailDrawerData extends AlarmActionRowData {
  push_source_ids?: string[];
  source_names?: string[];
  alert_id?: string | number;
  content?: string;
  duration?: string;
  enrichment?: Record<string, unknown>;
  created_at?: string | null;
  first_event_time?: string | null;
  last_event_time?: string | null;
  closed_at?: string | null;
  incident_name?: string;
  level?: string;
  notification_status?: string;
  notify_status?: string;
  operator_user?: string;
  resource_id?: string;
  resource_name?: string;
  resource_type?: string;
  monitor_objects?: MonitorObjectSnapshot[];
  title?: string;
}

export interface AlarmDetailDrawerRef {
  showModal: (config: {
    title: string;
    form: AlarmDetailDrawerData;
    type?: string;
    defaultTab?: string;
  }) => void;
}

interface AlarmDetailPagination {
  current: number;
  total: number;
  pageSize: number;
}

interface AlarmDetailDrawerSharedProps {
  handleAction?: () => void;
  levelOptions: AlarmDetailLevelOption[];
  fetchEventList: (
    params: Record<string, unknown>
  ) => Promise<{ items?: AlarmDetailEventItem[]; count?: number }>;
  fetchLogList: (
    params: Record<string, unknown>
  ) => Promise<{ items?: AlarmDetailLogItem[] }>;
  renderDeclareIncident?: (
    alert: AlarmDetailDrawerData,
    context: {
      onSuccess: () => void;
      buttonSize: 'small';
    }
  ) => React.ReactNode;
  renderRelatedAlerts?: (
    alert: AlarmDetailDrawerData,
    context: {
      onRefresh?: () => void;
    }
  ) => React.ReactNode;
}

type AlarmDetailDrawerProps = AlarmDetailDrawerSharedProps &
  (
    | {
        readonly?: false;
        alarmActionProps: AlarmActionContextProps;
      }
    | {
        readonly: true;
        alarmActionProps?: AlarmActionContextProps;
      }
  );

const AlarmDetailDrawer = forwardRef<
  AlarmDetailDrawerRef,
  AlarmDetailDrawerProps
>(
  (
    {
      handleAction,
      levelOptions,
      readonly = false,
      alarmActionProps,
      fetchEventList,
      fetchLogList,
      renderDeclareIncident,
      renderRelatedAlerts,
    },
    ref
  ) => {
    const { t } = useTranslation();
    const { copy } = useCopy();
    const { convertToLocalizedTime, timeZone } = useLocalizedTime();
    const eventListFetcher = fetchEventList;
    const logListFetcher = fetchLogList;
    const [groupVisible, setGroupVisible] = useState<boolean>(false);
    const [formData, setFormData] = useState<AlarmDetailDrawerData>({});
    const [title, setTitle] = useState<string>('');
    const [activeTab, setActiveTab] = useState<string>('baseInfo');
    const [recordLoading, setRecordLoading] = useState<boolean>(false);
    const [eventLoading, setEventLoading] = useState<boolean>(false);
    const [eventList, setEventList] = useState<AlarmEventTableItem[]>([]);
    const [timeLineData, setTimeLineData] = useState<Array<{ color: string; children: React.ReactNode }>>([]);
    const timelineRef = useRef<HTMLDivElement>(null);
    const isFetchingRef = useRef<boolean>(false);
    const [pagination, setPagination] = useState<AlarmDetailPagination>({
      current: 1,
      total: 0,
      pageSize: 100,
    });
    const isBaseInfo = activeTab === 'baseInfo';
    const isEventTab = activeTab === 'event';
    const publicWidgets = useAlarmPublicWidgets({
      monitorObjects: groupVisible ? formData.monitor_objects : undefined,
      includeActionRecords: false,
      activeTab,
      logAlertId: groupVisible ? readAlarmLogAlertId(formData) : '',
      serviceId: groupVisible ? readAlarmServiceId(formData) : '',
    });
    const [objectKey, setObjectKey] = useState('0');
    const currentObject =
      publicWidgets.objects.find((item) => item.key === objectKey) ||
      publicWidgets.objects[0];
    const apmReplayWindow = useMemo(
      () =>
        buildAlarmApmReplayWindow(
          groupVisible
            ? {
              first_event_time: formData.first_event_time,
              last_event_time: formData.last_event_time,
              created_at: formData.created_at,
            }
            : undefined,
          new Date(),
          timeZone,
        ),
      [
        groupVisible,
        formData.first_event_time,
        formData.last_event_time,
        formData.created_at,
        timeZone,
      ],
    );
    const tabList = publicWidgets.tabs;
    const renderObjectSwitcher = () =>
      publicWidgets.showObjectSwitcher ? (
        <AlarmObjectSwitcher
          objects={publicWidgets.objects}
          value={currentObject?.key || '0'}
          onChange={setObjectKey}
        />
      ) : null;

    useEffect(() => {
      if (!publicWidgets.objects.some((item) => item.key === objectKey)) {
        setObjectKey(publicWidgets.objects[0]?.key || '0');
      }
    }, [objectKey, publicWidgets.objects]);

    const getEventListData = async (params: Record<string, unknown>) => {
      setEventLoading(true);
      try {
        const { items, count } = await eventListFetcher({
          ...params,
          page: pagination.current,
          page_size: pagination.pageSize,
        });
        setEventList(items || []);
        setPagination((prev) => ({ ...prev, total: count || 0 }));
      } finally {
        setEventLoading(false);
      }
    };

    useEffect(() => {
      if (activeTab !== 'event' || !groupVisible || !formData.id) {
        return;
      }
      void getEventListData({ alert_id: formData.id });
    }, [
      pagination.current,
      pagination.pageSize,
      activeTab,
      groupVisible,
      formData.id,
    ]);

    useImperativeHandle(ref, () => ({
      showModal: ({
        title,
        form,
        defaultTab = 'baseInfo',
      }) => {
        setEventList([]);
        // formData 先于 visible：避免并发撕裂下先开窗却无锚点时间。
        setFormData(form);
        setTitle(title);
        setActiveTab(defaultTab);
        setPagination((prev) => ({ ...prev, current: 1, total: 0 }));
        setGroupVisible(true);
      },
    }));

    useEffect(() => {
      if (groupVisible) {
        void getLogTableData();
      }
    }, [formData, groupVisible, activeTab]);

    useEffect(() => {
      if (formData?.id) {
        void getLogTableData();
      }
    }, [pagination.current, pagination.pageSize]);

    useEffect(() => {
      if (!recordLoading) {
        isFetchingRef.current = false;
      }
    }, [recordLoading]);

    const getLogTableData = async () => {
      setRecordLoading(true);
      try {
        const data: any = await logListFetcher({
          target_id: formData.alert_id,
          page_size: 10000,
          page: 1,
        });
        const nextTimelineData = (data.items || []).map((item: any) => ({
          color: 'blue',
          children: (
            <div className="flex px-4 text-sm">
              <span className="w-[160px]">
                {item.created_at
                  ? convertToLocalizedTime(item.created_at)
                  : '--'}
              </span>
              <span className="w-[160px]">{item.operator_object || '--'}</span>
              <span className="w-[120px]">{item.operator || '--'}</span>
              <EllipsisWithTooltip
                className="mr-[6px] flex-1 overflow-hidden whitespace-nowrap text-ellipsis"
                text={item.overview || '--'}
              />
            </div>
          ),
        }));
        const headerItem = {
          color: 'blue',
          children: (
            <div className="flex px-4 text-sm font-semibold">
              <span className="w-[160px]">{t('alarmCommon.time')}</span>
              <span className="w-[160px]">{t('alarmCommon.action')}</span>
              <span className="w-[120px]">{t('alarmCommon.operator')}</span>
              <span className="flex-1">
                {t('settings.operationLog.summary')}
              </span>
            </div>
          ),
        };
        setTimeLineData([headerItem, ...nextTimelineData]);
      } finally {
        setRecordLoading(false);
      }
    };

    const loadMore = () => {
      if (pagination.current * pagination.pageSize < pagination.total) {
        isFetchingRef.current = true;
        setPagination((prev) => ({
          ...prev,
          current: prev.current + 1,
        }));
      }
    };

    const handleScroll = () => {
      if (!timelineRef.current) return;
      const { scrollTop, scrollHeight, clientHeight } = timelineRef.current;
      if (
        scrollTop + clientHeight >= scrollHeight - 10 &&
        !recordLoading &&
        !isFetchingRef.current
      ) {
        loadMore();
      }
    };

    const handleCancel = () => {
      setGroupVisible(false);
      setActiveTab('baseInfo');
      setTimeLineData([]);
    };

    const changeTab = (val: string) => {
      setActiveTab(val);
      setTimeLineData([]);
      setPagination({
        current: 1,
        total: 0,
        pageSize: 20,
      });
      setRecordLoading(false);
    };

    const levelMeta = formData.level
      ? levelOptions.find((item) => item.value === String(formData.level))
      : undefined;
    const stateLabelMap = {
      new: t('alarms.new'),
      closed: t('alarms.closed'),
      pending: t('alarms.pending'),
      processing: t('alarms.processing'),
      unassigned: t('alarms.unassigned'),
      auto_close: t('alarms.auto_close'),
      resolved: t('alarms.resolved'),
      shield: t('alarms.shield'),
      received: t('alarms.received'),
      auto_recovery: t('alarms.auto_recovery'),
    };

    return (
      <ContentFormDrawer
        title={
          <div className="flex min-w-0 items-center">
            <span className="shrink-0">{t('alarms.alertDetail')} </span>
            <EllipsisWithTooltip
              className="min-w-0 truncate text-sm text-[var(--color-text-2)]"
              text={`-${title}`}
            />
          </div>
        }
        open={groupVisible}
        destroyOnClose
        width={820}
        onClose={handleCancel}
        maskClosable={false}
        cancelText={t('common.close')}
        onCancel={handleCancel}
        classNames={{
          body: 'flex min-h-0 flex-col overflow-hidden',
        }}
      >
        <div className="shrink-0">
          <div className="flex min-w-0 items-center gap-3">
            <div className="flex min-w-0 flex-1 items-center gap-2">
              <EventLevelTag
                color={levelMeta?.color}
                label={levelMeta?.label || '--'}
                icon={
                  <Icon
                    type={levelMeta?.icon || ''}
                    className="text-sm"
                  />
                }
              />
              <EllipsisWithTooltip
                className="min-w-0 flex-1 overflow-hidden text-ellipsis whitespace-nowrap font-semibold"
                text={formData.content || '--'}
              />
            </div>
            {!readonly && (
              <div className="flex shrink-0 items-center gap-2">
                <>
                  {!formData.incident_name &&
                    renderDeclareIncident?.(formData, {
                      onSuccess: () => {
                        handleAction?.();
                        setGroupVisible(false);
                      },
                      buttonSize: 'small',
                    })}
                </>
                <AlarmAction
                  rowData={[formData]}
                  displayMode="dropdown"
                  {...alarmActionProps}
                  btnSize="small"
                  onAction={() => {
                    handleAction?.();
                    handleCancel();
                  }}
                />
              </div>
            )}
          </div>
          <ul className="mt-[10px] mb-[14px] flex space-x-2">
            <li>
              <Tag>
                {stateLabelMap[formData.status as keyof typeof stateLabelMap] || '--'}
              </Tag>
            </li>
            <li className="flex items-center space-x-1">
              <Tag>
                <Tooltip
                  title={formData.alert_id}
                  styles={{
                    body: {
                      minWidth: 'fit-content',
                      whiteSpace: 'nowrap',
                    },
                  }}
                >
                  <span className="mr-2">ID</span>
                  {String(formData.alert_id || '').slice(-6) || '--'}
                </Tooltip>
                <CopyOutlined
                  className="ml-2 cursor-pointer"
                  onClick={() => copy(String(formData.alert_id || ''))}
                />
              </Tag>
            </li>
            <li>
              <Tag>
                <ClockCircleOutlined className="mr-[4px]" />
                {formData.duration}
              </Tag>
            </li>
            <li>
              <Tag>
                {formData.first_event_time && formData.last_event_time && (
                  <span>
                    {formData.first_event_time
                      ? convertToLocalizedTime(formData.first_event_time)
                      : ''}
                    <span className="ml-[2px] mr-[2px]">-</span>
                    {formData.last_event_time
                      ? convertToLocalizedTime(formData.last_event_time)
                      : ''}
                  </span>
                )}
              </Tag>
            </li>
          </ul>
        </div>
        <Tabs
          className="shrink-0"
          activeKey={activeTab}
          items={tabList}
          onChange={changeTab}
        />
        <div className="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden">
          {isBaseInfo && (
            <div className="min-h-0 flex-1 overflow-auto">
              <div className="flex flex-col gap-4">
                <AlarmBaseInfo detail={formData} />
                {formData.alert_id && <ItsmTicket alertId={String(formData.alert_id)} alertStatus={formData.status} readonly={readonly} />}
                {renderRelatedAlerts?.(formData, { onRefresh: handleAction })}
              </div>
            </div>
          )}
          {isEventTab && (
            <div className="min-h-0 flex-1 overflow-auto pt-[10px]">
              <AlarmEventTable
                dataSource={eventList}
                levelOptions={toEventLevelOptions(levelOptions)}
                loading={eventLoading}
                pagination={pagination}
                tableScrollY="calc(100vh - 410px)"
                onChange={(pag) =>
                  setPagination((prev) => ({
                    ...prev,
                    current: pag.current ?? prev.current,
                    pageSize: pag.pageSize ?? prev.pageSize,
                  }))
                }
              />
            </div>
          )}

          {publicWidgets.alertRawLog.visible && (
            <div
              className={
                activeTab === 'alertRawLog'
                  ? 'flex min-h-0 flex-1 flex-col overflow-hidden'
                  : 'hidden'
              }
            >
              <PublicWidgetPane
                active={publicWidgets.alertRawLog.active}
                loadWidget={publicWidgets.alertRawLog.loadWidget}
                identifier={readAlarmLogAlertId(formData)}
                identifierProp="logAlertId"
              />
            </div>
          )}
          {publicWidgets.monitorView.visible && (
            <div
              className={
                activeTab === 'monitorView'
                  ? 'flex min-h-0 flex-1 flex-col overflow-hidden'
                  : 'hidden'
              }
            >
              <PublicWidgetPane
                active={publicWidgets.monitorView.active}
                loadWidget={publicWidgets.monitorView.loadWidget}
                identifier={currentObject?.monitorId || ''}
                identifierProp="monitorId"
                toolbarStart={renderObjectSwitcher()}
                fallbackOpenHref={monitorInstanceDetailHref(currentObject?.monitorId || '')}
                fallbackOpenLabel={t('monitor.views.openInMonitor')}
              />
            </div>
          )}
          {publicWidgets.relatedTopology.visible && (
            <div
              className={
                activeTab === 'relatedTopology'
                  ? 'flex min-h-0 flex-1 flex-col overflow-hidden'
                  : 'hidden'
              }
            >
              <PublicWidgetPane
                active={publicWidgets.relatedTopology.active}
                loadWidget={publicWidgets.relatedTopology.loadWidget}
                identifier={currentObject?.instUuid || ''}
                identifierProp="instUuid"
                toolbarStart={renderObjectSwitcher()}
              />
            </div>
          )}
          {publicWidgets.assetInfo.visible && (
            <div
              className={
                activeTab === 'assetInfo'
                  ? 'flex min-h-0 flex-1 flex-col overflow-hidden'
                  : 'hidden'
              }
            >
              <PublicWidgetPane
                active={publicWidgets.assetInfo.active}
                loadWidget={publicWidgets.assetInfo.loadWidget}
                identifier={currentObject?.instUuid || ''}
                identifierProp="instUuid"
                toolbarStart={renderObjectSwitcher()}
              />
            </div>
          )}
          {publicWidgets.assetChange.visible && (
            <div
              className={
                activeTab === 'assetChange'
                  ? 'flex min-h-0 flex-1 flex-col overflow-hidden'
                  : 'hidden'
              }
            >
              <PublicWidgetPane
                active={publicWidgets.assetChange.active}
                loadWidget={publicWidgets.assetChange.loadWidget}
                identifier={currentObject?.instUuid || ''}
                identifierProp="instUuid"
                toolbarStart={renderObjectSwitcher()}
              />
            </div>
          )}
          {publicWidgets.nodeStatus.visible && (
            <div
              className={
                activeTab === 'nodeStatus'
                  ? 'flex min-h-0 flex-1 flex-col overflow-hidden'
                  : 'hidden'
              }
            >
              <PublicWidgetPane
                active={publicWidgets.nodeStatus.active}
                loadWidget={publicWidgets.nodeStatus.loadWidget}
                identifier={currentObject?.nodeId || ''}
                identifierProp="nodeId"
                toolbarStart={renderObjectSwitcher()}
              />
            </div>
          )}
          {publicWidgets.serviceOverview.visible && (
            <div
              className={
                activeTab === 'serviceOverview'
                  ? 'flex min-h-0 flex-1 flex-col overflow-hidden'
                  : 'hidden'
              }
            >
              <PublicWidgetPane
                key={`svc-overview-${formData.id}-${apmReplayWindow?.startedAt || ''}-${apmReplayWindow?.endedAt || ''}`}
                active={publicWidgets.serviceOverview.active}
                loadWidget={publicWidgets.serviceOverview.loadWidget}
                identifier={readAlarmServiceId(formData)}
                identifierProp="serviceId"
                startedAt={apmReplayWindow?.startedAt}
                endedAt={apmReplayWindow?.endedAt}
              />
            </div>
          )}
          {publicWidgets.callChain.visible && (
            <div
              className={
                activeTab === 'callChain'
                  ? 'flex min-h-0 flex-1 flex-col overflow-hidden'
                  : 'hidden'
              }
            >
              <PublicWidgetPane
                key={`call-chain-${formData.id}-${apmReplayWindow?.startedAt || ''}-${apmReplayWindow?.endedAt || ''}`}
                active={publicWidgets.callChain.active}
                loadWidget={publicWidgets.callChain.loadWidget}
                identifier={readAlarmServiceId(formData)}
                identifierProp="serviceId"
                startedAt={apmReplayWindow?.startedAt}
                endedAt={apmReplayWindow?.endedAt}
              />
            </div>
          )}

          {activeTab === 'timeline' && (
            <div className="min-h-0 flex-1 overflow-auto">
              <Spin spinning={recordLoading}>
                {timeLineData.length > 1 ? (
                  <div
                    className="pt-[10px]"
                    style={{ height: 'calc(100vh - 330px)', overflowY: 'auto' }}
                    ref={timelineRef}
                    onScroll={handleScroll}
                  >
                    <Timeline items={timeLineData} />
                  </div>
                ) : (
                  <CompactEmptyState description={t('common.noData')} className="py-6" />
                )}
              </Spin>
            </div>
          )}
        </div>
      </ContentFormDrawer>
    );
  }
);

AlarmDetailDrawer.displayName = 'alarmDetailDrawer';

export default AlarmDetailDrawer;
