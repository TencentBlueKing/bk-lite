'use client';

import React, { useState, useEffect, useRef, useMemo, useCallback } from 'react';
import AlarmStatusText from '@/app/alarm/components/alarm-status-text';
import EventLevelTag from '@/app/alarm/components/event-level-tag';
import Icon from '@/components/icon';
import CustomBreadcrumb from '@/app/alarm/components/customBreadcrumb';
import styles from './page.module.scss';
import AlarmTable from '@/app/alarm/(pages)/alarms/components/alarmTable';
import GanttChart from '../components/ganttChart';
import LinkModal from '../components/linkModal';
import CollaborationTab from '../components/collaboration';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import AlarmAction from '@/app/alarm/(pages)/alarms/components/alarmAction';
import SearchFilter from '@/app/alarm/components/searchFilter';
import PermissionWrapper from '@/components/permission';
import { AlarmTableDataItem } from '@/app/alarm/types/alarms';
import { useAlarmApi } from '@/app/alarm/api/alarms';
import { UserItem } from '@/app/alarm/types/types';
import { useCommon } from '@/app/alarm/context/common';
import { useTranslation } from '@/utils/i18n';
import { useSearchParams } from 'next/navigation';
import { useIncidentsApi } from '@/app/alarm/api/incidents';
import { collectSelectedAlertIds } from '@/app/alarm/utils/incidentAlertRelations';
import { message, Spin, Modal, Timeline, Empty, Skeleton } from 'antd';
import ToolbarSplitShell from '@/components/toolbar-split-shell';
import { IncidentTableDataItem } from '@/app/alarm/types/incidents';
import { useStateMap } from '@/app/alarm/constants/alarm';
import {
  EditOutlined,
  CheckOutlined,
  CloseOutlined,
  AppstoreOutlined,
  ApartmentOutlined,
  ReloadOutlined,
} from '@ant-design/icons';
import ImpactTopologyView from './ImpactTopologyView';
import { collectSeedUuids } from './impactTopology';
import type { ImpactTopologyPayload } from './impactTopology';
import {
  Breadcrumb,
  Descriptions,
  Tabs,
  Input,
  Button,
  Segmented,
  Select,
} from 'antd';
import { useSettingApi } from '@/app/alarm/api/settings';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { TimeLineItem } from '@/app/alarm/types/types';
import { useUserInfoContext } from '@/context/userInfo';
import GroupTreeSelect from '@/components/group-tree-select';
import { useAiPageContext } from '@/components/ai-page-context';
import { buildIncidentDetailPageContext } from './incidentDetail.context';
import { PublicWidgetPane } from '@/app/alarm/components/public-widget-pane';
import { listIncidentAssetOptions } from '@/app/alarm/utils/alarmSnapshotObjects';
import { useAppWidget } from '@/context/appCapabilities';
import {
  canShowIncidentAssetChangeTab,
  resolveIncidentSelectedAssetUuid,
} from './incidentPublicAssetChange';

const { TabPane } = Tabs;

const IncidentDetail: React.FC = () => {
  const { t } = useTranslation();
  const assetChange = useAppWidget('cmdb.assetChange');
  const { getLogList } = useSettingApi();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { flatGroups } = useUserInfoContext();
  const abortControllerRef = useRef<AbortController | null>(null);
  const [timeLineData, setTimeLineData] = useState<TimeLineItem[]>([]);
  const [recordLoading, setRecordLoading] = useState<boolean>(false);
  const { levelListIncident, levelMapIncident, levelList, levelMap, userList } = useCommon();
  const { getAlarmList } = useAlarmApi();
  const {
    getIncidentDetail,
    modifyIncidentDetail,
    addAlertsToIncident,
    removeAlertsFromIncident,
    getImpactTopology,
    getImpactTopologyAlerts,
  } = useIncidentsApi();
  const STATE_MAP = useStateMap();
  const searchParams = useSearchParams();
  const rowDetailId = searchParams.get('id') || '';
  const incidentId = searchParams.get('incident_id') || '';
  const [tableData, setTableData] = useState<AlarmTableDataItem[]>([]);
  const [tabLoading, setTabLoading] = useState<boolean>(false);
  const [viewType, setViewType] = useState<'table' | 'gantt' | 'topology'>('table');
  const [topologyRefresh, setTopologyRefresh] = useState(0);
  const [impactPayload, setImpactPayload] = useState<ImpactTopologyPayload | null>(null);
  const [impactResultKey, setImpactResultKey] = useState('');
  const [impactLoading, setImpactLoading] = useState(false);
  const [selectedRowKeys, setSelectedRowKeys] = useState<React.Key[]>([]);
  const [operateVisible, setOperateVisible] = useState(false);
  const [editingAssignee, setEditingAssignee] = useState(false);
  const [selectedAssignees, setSelectedAssignees] = useState<string[]>([]);
  const [preAssignees, setPreAssignees] = useState<string[]>([]);
  const [assigneeDisplay, setAssigneeDisplay] = useState<string>('');
  const [incidentDetail, setIncidentDetail] = useState<IncidentTableDataItem>();
  const [loadingDetail, setLoadingDetail] = useState<boolean>(false);
  const [assigneeLoading, setAssigneeLoading] = useState(false);
  const [unlinkLoading, setUnlinkLoading] = useState(false);
  const [rowUnlinkKey, setRowUnlinkKey] = useState<React.Key | null>(null);
  const [linkingLoading, setLinkingLoading] = useState(false);
  const [editingNote, setEditingNote] = useState(false);
  const [noteValue, setNoteValue] = useState('');
  const [preNote, setPreNote] = useState('');
  const [noteLoading, setNoteLoading] = useState(false);
  const [editingTeam, setEditingTeam] = useState(false);
  const [selectedTeams, setSelectedTeams] = useState<number[]>([]);
  const [preTeams, setPreTeams] = useState<number[]>([]);
  const [teamLoading, setTeamLoading] = useState(false);
  const [activeTab, setActiveTab] = useState('alert');
  const [selectedAssetUuid, setSelectedAssetUuid] = useState('');

  const assetOptions = useMemo(
    () => listIncidentAssetOptions(tableData),
    [tableData],
  );
  const instUuids = useMemo(
    () => assetOptions.map((item) => item.instUuid),
    [assetOptions],
  );
  const showAssetChange = canShowIncidentAssetChangeTab({
    declared: assetChange.declared,
    instUuids,
  });
  const currentAssetUuid = resolveIncidentSelectedAssetUuid(
    instUuids,
    selectedAssetUuid,
  );

  useEffect(() => {
    if (activeTab === 'assetChange' && !showAssetChange) {
      setActiveTab('alert');
    }
  }, [activeTab, showAssetChange]);

  const alarmAttrList = useMemo(() => [
    {
      attr_id: 'alert_id',
      attr_name: t('alarms.alertId'),
      attr_type: 'str',
      option: [],
    },
    {
      attr_id: 'title',
      attr_name: t('alarms.alertName'),
      attr_type: 'str',
      option: [],
    },
    {
      attr_id: 'content',
      attr_name: t('alarms.alertContent'),
      attr_type: 'str',
      option: [],
    },
  ], [t]);

  useEffect(() => {
    fetchAlarmList();
    fetchIncidentDetail();
    fetchTimeline();
    return () => {
      abortControllerRef.current?.abort();
    };
  }, [rowDetailId]);

  const fetchIncidentDetail = async () => {
    setLoadingDetail(true);
    try {
      const res = await getIncidentDetail(rowDetailId);
      setIncidentDetail(res);
    } finally {
      setLoadingDetail(false);
    }
  };

  const fetchAlarmList = async (
    titleSearch?: string,
    condition?: { field: string; value: string }
  ) => {
    setTabLoading(true);
    try {
      const params: any = {
        page: 1,
        page_size: 10000,
        incident_id: rowDetailId,
        has_incident: '',
      };
      if (condition) {
        params[condition.field] = condition.value;
      } else {
        params.title = titleSearch === undefined ? '' : titleSearch;
      }
      const res = await getAlarmList(params);
      setTableData(res.items || []);
    } finally {
      setTabLoading(false);
    }
  };

  const impactSeedKey = useMemo(() => collectSeedUuids(tableData).join('\n'), [tableData]);
  const impactRequestKey = `${rowDetailId}|${tableData.length}|${impactSeedKey}|${topologyRefresh}`;
  const impactReady = viewType === 'topology' && impactResultKey === impactRequestKey;

  useEffect(() => {
    if (viewType !== 'topology' || !rowDetailId || tableData.length === 0) {
      setImpactLoading(false);
      return undefined;
    }
    let cancelled = false;
    const requestKey = impactRequestKey;
    setImpactLoading(true);
    getImpactTopology(rowDetailId, impactSeedKey ? impactSeedKey.split('\n') : [])
      .then((data: ImpactTopologyPayload) => {
        if (cancelled) return;
        setImpactPayload(data);
        setImpactResultKey(requestKey);
      })
      .catch(() => {
        if (cancelled) return;
        setImpactPayload({
          relation_status: 'unavailable',
          message: t('incidents.impactUnavailable', '配置关系暂时查不到'),
          truncated: false,
          nodes: [],
          links: [],
        });
        setImpactResultKey(requestKey);
      })
      .finally(() => {
        if (!cancelled) setImpactLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [viewType, impactRequestKey]);

  const userOptions = useMemo(() => userList.map((u: UserItem) => ({
    label: `${u.display_name} (${u.username})`,
    value: u.username,
  })), [userList]);

  useEffect(() => {
    if (incidentDetail?.operator_users) {
      const trimmedUsers = incidentDetail.operator_users
        .split(',')
        .map((user) => user.trim());
      setSelectedAssignees(trimmedUsers);
      setPreAssignees(trimmedUsers);
      setAssigneeDisplay(incidentDetail?.operator_users);
    }
  }, [incidentDetail?.operator_users]);

  useEffect(() => {
    if (incidentDetail) {
      setNoteValue(incidentDetail.note || '');
      setPreNote(incidentDetail.note || '');
    }
  }, [incidentDetail?.note]);

  useEffect(() => {
    if (incidentDetail?.team) {
      const teamIds = incidentDetail.team.map(Number);
      setSelectedTeams(teamIds);
      setPreTeams(teamIds);
    }
  }, [incidentDetail?.team]);

  const confirmAssignee = async () => {
    setAssigneeLoading(true);
    try {
      await modifyIncidentDetail(rowDetailId, { operator: selectedAssignees });
      message.success(t('common.saveSuccess'));
      setPreAssignees(selectedAssignees);
      setAssigneeDisplay(selectedAssignees.join(','));
      setEditingAssignee(false);
      fetchTimeline();
    } catch {
      message.error(t('common.saveFailed'));
    } finally {
      setAssigneeLoading(false);
    }
  };
  const cancelAssignee = useCallback(() => {
    setSelectedAssignees(preAssignees);
    setEditingAssignee(false);
  }, [preAssignees]);

  const confirmNote = async () => {
    setNoteLoading(true);
    try {
      await modifyIncidentDetail(rowDetailId, { note: noteValue });
      message.success(t('common.saveSuccess'));
      setPreNote(noteValue);
      setEditingNote(false);
      fetchTimeline();
    } catch {
      message.error(t('common.saveFailed'));
    } finally {
      setNoteLoading(false);
    }
  };
  const cancelNote = useCallback(() => {
    setNoteValue(preNote);
    setEditingNote(false);
  }, [preNote]);

  const confirmTeam = async () => {
    setTeamLoading(true);
    try {
      await modifyIncidentDetail(rowDetailId, { team: selectedTeams.map(String) });
      message.success(t('common.saveSuccess'));
      setPreTeams(selectedTeams);
      setEditingTeam(false);
      fetchTimeline();
    } catch {
      message.error(t('common.saveFailed'));
    } finally {
      setTeamLoading(false);
    }
  };

  const cancelTeam = useCallback(() => {
    setSelectedTeams(preTeams);
    setEditingTeam(false);
  }, [preTeams]);

  const getTeamDisplay = useCallback(() => {
    if (!preTeams.length) return '--';
    return preTeams
      .map(id => flatGroups.find(g => Number(g.id) === id)?.name || id)
      .join(', ');
  }, [preTeams, flatGroups]);

  const incidentContextLabels = useMemo(
    () => ({
      level: (value?: string | number) =>
        levelListIncident.find((item) => item.level_id === Number(value))
          ?.level_display_name || String(value ?? '--'),
      state: (value?: string) =>
        (value ? STATE_MAP[value as keyof typeof STATE_MAP] : undefined) ||
        value ||
        '--',
      formatTime: (value?: string) =>
        value ? convertToLocalizedTime(value) : '--',
      team: () => {
        const text = getTeamDisplay();
        return text && text !== '--' ? text : '';
      },
    }),
    [STATE_MAP, convertToLocalizedTime, getTeamDisplay, levelListIncident],
  );

  useAiPageContext(
    () =>
      buildIncidentDetailPageContext({
        visible: true,
        pageLoading: loadingDetail,
        alertLoading: tabLoading,
        incident: incidentDetail,
        alerts: tableData,
        labels: incidentContextLabels,
      }),
    [
      loadingDetail,
      tabLoading,
      incidentDetail,
      tableData,
      incidentContextLabels,
    ],
  );

  const onTabTableChange = useCallback(() => {
    fetchAlarmList();
  }, []);

  const handleUnlink = (keys?: React.Key[]) => {
    Modal.confirm({
      title: t('alarmCommon.unlinkAlert'),
      content: `${t('common.confirm')}${t('alarmCommon.unlinkAlert')}`,
      okText: t('common.confirm'),
      cancelText: t('common.cancel'),
      okButtonProps: { danger: true },
      centered: true,
      onOk: async () => {
        const isRow = !!keys;
        if (isRow) setRowUnlinkKey(keys![0]);
        else setUnlinkLoading(true);

        try {
          const selectedIds = collectSelectedAlertIds(keys ?? selectedRowKeys);
          if (!selectedIds.length) return;
          await removeAlertsFromIncident(rowDetailId, selectedIds);
          message.success(
            t('alarmCommon.unlinkAlert') + t('alarmCommon.success')
          );
          if (!isRow) setSelectedRowKeys([]);
          fetchAlarmList();
          fetchTimeline();
        } catch {
          console.error(t('common.unlinkFailed'));
        } finally {
          if (isRow) setRowUnlinkKey(null);
          else setUnlinkLoading(false);
        }
      },
    });
  };

  const handleLink = useCallback(() => {
    setOperateVisible(true);
  }, []);

  const handleLinkConfirm = async (selectedKeys: React.Key[]) => {
    const selectedIds = collectSelectedAlertIds(selectedKeys);
    if (!selectedIds.length) return;
    setLinkingLoading(true);
    try {
      await addAlertsToIncident(rowDetailId, selectedIds);
      message.success(t('alarmCommon.linkAlert') + t('alarmCommon.success'));
      setOperateVisible(false);
      fetchAlarmList();
      fetchTimeline();
    } catch {
      console.error(t('common.linkFailed'));
    } finally {
      setLinkingLoading(false);
    }
  };

  const onRefresh = useCallback(() => {
    fetchIncidentDetail();
    fetchAlarmList();
    fetchTimeline();
  }, []);

  const fetchTimeline = async () => {
    if (!incidentId) return;
    setRecordLoading(true);
    try {
      const res: any = await getLogList({
        target_id: incidentId,
        page_size: 10000,
        page: 1,
      });
      const list = (res.items || []).map((item: any) => ({
        color: 'blue',
        children: (
          <div className="flex px-4 text-sm">
            <span className="w-[160px]">
              {item.created_at ? convertToLocalizedTime(item.created_at) : '--'}
            </span>
            <span className="w-[160px]">{item.operator_object || '--'}</span>
            <span className="w-[120px]">{item.operator || '--'}</span>
            <span className="flex-1">{item.overview || '--'}</span>
          </div>
        ),
      }));
      const header = {
        color: 'blue',
        children: (
          <div className="flex px-4 text-sm font-semibold">
            <span className="w-[160px]">{t('alarmCommon.time')}</span>
            <span className="w-[160px]">{t('alarmCommon.action')}</span>
            <span className="w-[120px]">{t('alarmCommon.operator')}</span>
            <span className="flex-1">{t('settings.operationLog.summary')}</span>
          </div>
        ),
      };
      setTimeLineData([header, ...list]);
    } finally {
      setRecordLoading(false);
    }
  };

  const renderDescItems = () =>
    descFields.map(({ label, key }, idx) => {
      if (key === 'status') {
        return (
          <Descriptions.Item label={label} key={idx}>
            <div className={`${styles.descContent} flex items-start`}>
              <span className="mr-4">
                <AlarmStatusText
                  quiet
                  status={incidentDetail?.[key] as string}
                  label={
                    STATE_MAP[incidentDetail?.[key] as keyof typeof STATE_MAP] ||
                    '--'
                  }
                />
              </span>
              <AlarmAction
                from="incident"
                btnSize="small"
                displayMode="dropdown"
                rowData={[incidentDetail || ({} as IncidentTableDataItem)]}
                onAction={async () => {
                  fetchIncidentDetail();
                  fetchTimeline();
                }}
              />
            </div>
          </Descriptions.Item>
        );
      }
      if (key === 'operator_users') {
        return (
          <Descriptions.Item label={label} key={idx}>
            <div
              className={
                styles.descContent + ' flex-1 flex items-center overflow-hidden'
              }
            >
              {editingAssignee ? (
                <>
                  <Select
                    allowClear
                    showSearch
                    options={userOptions}
                    value={selectedAssignees}
                    maxTagCount={1}
                    mode="multiple"
                    className="flex-1 mr-[10px]"
                    filterOption={(input, option) =>
                      (option?.label as string)
                        ?.toLowerCase()
                        .includes(input.toLowerCase())
                    }
                    onChange={setSelectedAssignees}
                  />
                  <Button
                    size="small"
                    type="link"
                    icon={<CheckOutlined />}
                    loading={assigneeLoading}
                    disabled={!selectedAssignees.length}
                    onClick={confirmAssignee}
                  />
                  <Button
                    size="small"
                    type="link"
                    icon={<CloseOutlined />}
                    onClick={cancelAssignee}
                  />
                </>
              ) : (
                <>
                  <EllipsisWithTooltip
                    className="whitespace-nowrap overflow-hidden text-ellipsis mr-[6px]"
                    text={assigneeDisplay || '--'}
                  ></EllipsisWithTooltip>
                  <PermissionWrapper requiredPermissions={['Edit']}>
                    <Button
                      size="small"
                      type="link"
                      icon={<EditOutlined />}
                      className="mr-[10px]"
                      onClick={() => setEditingAssignee(true)}
                    />
                  </PermissionWrapper>
                </>
              )}
            </div>
          </Descriptions.Item>
        );
      }
      if (key === 'note') {
        return (
          <Descriptions.Item label={label} key={idx}>
            <div className={styles.descContent + ' flex-1 flex items-center'}>
              {editingNote ? (
                <>
                  <Input.TextArea
                    rows={3}
                    style={{ width: '220px', marginRight: '10px' }}
                    value={noteValue}
                    onChange={(e) => setNoteValue(e.target.value)}
                  />
                  <Button
                    size="small"
                    type="link"
                    icon={<CheckOutlined />}
                    onClick={confirmNote}
                    loading={noteLoading}
                    disabled={noteValue === preNote}
                  />
                  <Button
                    size="small"
                    type="link"
                    icon={<CloseOutlined />}
                    onClick={cancelNote}
                  />
                </>
              ) : (
                <>
                  <EllipsisWithTooltip
                    className="whitespace-nowrap overflow-hidden text-ellipsis mr-[6px] max-w-[280px]"
                    text={preNote || '--'}
                  />
                  <PermissionWrapper requiredPermissions={['Edit']}>
                    <Button
                      size="small"
                      type="link"
                      icon={<EditOutlined />}
                      onClick={() => setEditingNote(true)}
                    />
                  </PermissionWrapper>
                </>
              )}
            </div>
          </Descriptions.Item>
        );
      }
      if (key === 'team') {
        return (
          <Descriptions.Item label={label} key={idx}>
            <div
              className={
                styles.descContent + ' flex-1 flex items-center overflow-hidden'
              }
            >
              {editingTeam ? (
                <>
                  <GroupTreeSelect
                    value={selectedTeams}
                    onChange={(val) => setSelectedTeams(Array.isArray(val) ? val : val ? [val] : [])}
                    placeholder={t('incidents.selectTeam')}
                    multiple={true}
                    mode="ownership"
                    style={{ width: 220, marginRight: 10 }}
                  />
                  <Button
                    size="small"
                    type="link"
                    icon={<CheckOutlined />}
                    loading={teamLoading}
                    disabled={!selectedTeams.length}
                    onClick={confirmTeam}
                  />
                  <Button
                    size="small"
                    type="link"
                    icon={<CloseOutlined />}
                    onClick={cancelTeam}
                  />
                </>
              ) : (
                <>
                  <EllipsisWithTooltip
                    className="whitespace-nowrap overflow-hidden text-ellipsis mr-[6px]"
                    text={getTeamDisplay()}
                  />
                  <PermissionWrapper requiredPermissions={['Edit']}>
                    <Button
                      size="small"
                      type="link"
                      icon={<EditOutlined />}
                      className="mr-[10px]"
                      onClick={() => setEditingTeam(true)}
                    />
                  </PermissionWrapper>
                </>
              )}
            </div>
          </Descriptions.Item>
        );
      }
      return (
        <Descriptions.Item label={label} key={idx}>
          <div className={styles.descContent}>
            {incidentDetail?.[key] || '--'}
          </div>
        </Descriptions.Item>
      );
    });

  const descFields = [
    { label: t('alarms.createTime'), key: 'created_at' },
    { label: t('alarms.source'), key: 'sources' },
    {
      label: t('alarms.state'),
      key: 'status',
    },
    { label: t('alarms.assignee'), key: 'operator_users' },
    { label: t('incidents.team'), key: 'team' },
    { label: t('alarms.note'), key: 'note' },
  ];

  return (
    <div className={styles.detailContainer}>
      <div style={{ position: 'relative', marginBottom: '16px' }}>
        <CustomBreadcrumb>
          <Breadcrumb.Item>
            <span className="mr-[10px]">{incidentDetail?.title}</span>
            {incidentDetail && (
              <EventLevelTag
                color={
                  levelMapIncident[incidentDetail?.level as string] as string
                }
                label={
                  levelListIncident.find(
                    (item) =>
                      item.level_id === Number(incidentDetail?.level)
                  )?.level_display_name || '--'
                }
                icon={
                  <Icon
                    type={
                      levelListIncident.find(
                        (item) =>
                          item.level_id === Number(incidentDetail?.level)
                      )?.icon || ''
                    }
                    className="text-sm"
                  />
                }
              />
            )}
          </Breadcrumb.Item>
        </CustomBreadcrumb>
        <Button
          type="text"
          icon={<ReloadOutlined />}
          onClick={onRefresh}
          style={{
            position: 'absolute',
            top: 0,
            right: 0,
          }}
        />
      </div>
      <div className={styles.detailContent}>
        {loadingDetail ? (
          <div className="grid grid-cols-1 gap-4 py-2 sm:grid-cols-2 md:grid-cols-3 lg:grid-cols-4">
            {Array.from({ length: 6 }).map((_, index) => (
              <Skeleton
                key={index}
                active
                title={{ width: 72 }}
                paragraph={{ rows: 1, width: '90%' }}
              />
            ))}
          </div>
        ) : (
          <Descriptions
            column={{ xs: 1, sm: 2, md: 3, lg: 3, xl: 4, xxl: 4 }}
            size="default"
            className={styles.descriptions}
          >
            {renderDescItems()}
          </Descriptions>
        )}
        <div className={`${styles.tabsWrapper} w-full`}>
          <Tabs activeKey={activeTab} onChange={setActiveTab}>
            <TabPane tab={t('alarms.alert')} key="alert">
              <div className={styles.tabContent}>
                <ToolbarSplitShell
                  leading={(
                    <Segmented
                      defaultValue="table"
                      options={[
                        {
                          value: 'table',
                          label: t('incidents.table'),
                          icon: <AppstoreOutlined />,
                        },
                        {
                          value: 'gantt',
                          label: (
                            <span className="inline-flex items-center">
                              <Icon type="gantetu" className="mr-1" />
                              {t('incidents.gantt')}
                            </span>
                          ),
                        },
                        {
                          value: 'topology',
                          label: (
                            <span className="inline-flex items-center">
                              <ApartmentOutlined className="mr-1" />
                              {t('incidents.impactTopology')}
                            </span>
                          ),
                        },
                      ]}
                      onChange={setViewType as any}
                    />
                  )}
                  trailing={(
                    <>
                      {viewType === 'topology' ? (
                        <Button icon={<ReloadOutlined />} onClick={() => setTopologyRefresh((value) => value + 1)}>
                          {t('incidents.refreshTopology')}
                        </Button>
                      ) : null}
                      <SearchFilter
                        attrList={alarmAttrList}
                        onSearch={(condition) => {
                          setSelectedRowKeys([]);
                          fetchAlarmList(undefined, condition);
                        }}
                      />
                      <PermissionWrapper requiredPermissions={['Edit']}>
                        <Button type="primary" onClick={() => handleLink()}>
                          {t('alarmCommon.linkAlert')}
                        </Button>
                      </PermissionWrapper>
                      <PermissionWrapper requiredPermissions={['Edit']}>
                        <Button
                          disabled={!selectedRowKeys.length}
                          type="primary"
                          onClick={() => handleUnlink()}
                          loading={unlinkLoading}
                        >
                          {t('alarmCommon.unlinkAlert')}
                        </Button>
                      </PermissionWrapper>
                    </>
                  )}
                />
                {viewType === 'table' ? (
                  <AlarmTable
                    dataSource={tableData}
                    loading={tabLoading}
                    tableScrollY="calc(100vh - 430px)"
                    selectedRowKeys={selectedRowKeys}
                    onChange={onTabTableChange}
                    onSelectionChange={setSelectedRowKeys}
                    onRefresh={onRefresh}
                    extraActions={(record) => (
                      <PermissionWrapper requiredPermissions={['Edit']}>
                        <Button
                          type="link"
                          className="mr-[12px]"
                          onClick={() => handleUnlink([record.id as number])}
                          loading={rowUnlinkKey === record.id}
                        >
                          {t('alarmCommon.unlinkAlert')}
                        </Button>
                      </PermissionWrapper>
                    )}
                  />
                ) : viewType === 'gantt' ? (
                  <div className="min-h-0 min-w-0 w-full flex-1">
                    <GanttChart
                      loading={tabLoading}
                      alarmData={tableData}
                      selectedTasks={collectSelectedAlertIds(selectedRowKeys)}
                      onSelectionChange={(keys) => setSelectedRowKeys(keys)}
                    />
                  </div>
                ) : (
                  <ImpactTopologyView
                    alerts={tableData}
                    payload={impactReady ? impactPayload : null}
                    loading={tabLoading || impactLoading || (tableData.length > 0 && !impactReady)}
                    levels={levelList}
                    levelColors={levelMap}
                    loadAlerts={(instUuid, page) => getImpactTopologyAlerts(rowDetailId, instUuid, page)}
                  />
                )}
              </div>
            </TabPane>
            {showAssetChange && (
              <TabPane tab={t('alarms.assetChange')} key="assetChange">
                <div className={styles.tabContent}>
                  <PublicWidgetPane
                    active={activeTab === 'assetChange'}
                    loadWidget={assetChange.loadWidget}
                    identifier={currentAssetUuid}
                    identifierProp="instUuid"
                    toolbarStart={
                      instUuids.length > 1 ? (
                        <Select
                          className="w-[240px]"
                          value={currentAssetUuid}
                          options={assetOptions.map(({ instUuid, label }) => ({
                            value: instUuid,
                            label,
                          }))}
                          onChange={setSelectedAssetUuid}
                        />
                      ) : null
                    }
                  />
                </div>
              </TabPane>
            )}
            <TabPane tab={t('incidents.collaboration')} key="collaboration">
              <CollaborationTab
                incidentDetail={incidentDetail}
                incidentPk={rowDetailId}
                onRefresh={onRefresh}
              />
            </TabPane>
            <TabPane tab={t('alarms.changes')} key="timeline">
              <Spin spinning={recordLoading}>
                {timeLineData.length > 1 ? (
                  <div className={styles.timelineContent}>
                    <Timeline items={timeLineData} />
                  </div>
                ) : (
                  <Empty
                    image={Empty.PRESENTED_IMAGE_SIMPLE}
                    description={t('common.noData')}
                  />
                )}
              </Spin>
            </TabPane>
          </Tabs>
        </div>
      </div>
      <LinkModal
        visible={operateVisible}
        onClose={() => setOperateVisible(false)}
        onLink={handleLinkConfirm}
        confirmLoading={linkingLoading}
      />
    </div>
  );
};

export default IncidentDetail;
