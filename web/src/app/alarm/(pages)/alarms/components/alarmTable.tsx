'use client';

import React, { useEffect, useRef, useState } from 'react';
import CustomTable from '@/components/custom-table';
import AlarmAction from './alarmAction';
import AlertDetail from './alarmDetail';
import AlarmStatusText from '@/app/alarm/components/alarm-status-text';
import EventLevelTag from '@/app/alarm/components/event-level-tag';
import LevelIcon from '@/app/alarm/components/levelIcon';
import OperatorWithOrgCell from '@/app/alarm/components/operator-with-org-cell';
import type { ColumnsType } from 'antd/es/table';
import { Button } from 'antd';
import { AlarmTableProps } from '@/app/alarm/types/alarms';
import { TableDataItem } from '@/app/alarm/types/types';
import { AlarmTableDataItem } from '@/app/alarm/types/alarms';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { ModalRef } from '@/app/alarm/types/types';
import { useStateMap } from '@/app/alarm/constants/alarm';
import { useCommon } from '@/app/alarm/context/common';
import NotificationStatusTooltip from './notificationStatusTooltip';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import type { ColumnItem } from '@/types/index';
import {
  ALARM_TABLE_ACTION_COLUMN_KEY,
  DEFAULT_ALARM_TABLE_FIELD_KEYS,
  getAlarmDetailTriggerCellProps,
  getAlarmTableChoosableColumns,
  readAlarmDisplayFieldKeys,
  resolveAlarmTableColumns,
  saveAlarmDisplayFieldKeys,
} from '@/app/alarm/utils/alarmTableColumns';

const AlarmTable: React.FC<AlarmTableProps> = ({
  dataSource,
  pagination,
  loading,
  tableScrollY,
  selectedRowKeys,
  onChange,
  onRefresh,
  onSelectionChange,
  extraActions,
  readonly = false,
  openAlertId = '',
}) => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { levelList, levelMap } = useCommon();
  const STATE_MAP = useStateMap();
  const detailRef = useRef<ModalRef>(null);
  const openedAlertIdRef = useRef('');
  const [displayFieldKeys, setDisplayFieldKeys] = useState<string[] | null>(
    () => (typeof window === 'undefined' ? null : readAlarmDisplayFieldKeys(window.localStorage))
  );

  const onOpenDetail = (
    row: AlarmTableDataItem,
    defaultTab: string = 'baseInfo',
  ) => {
    detailRef.current?.showModal({
      title: row.title,
      form: row,
      type: '',
      defaultTab,
    });
  };

  useEffect(() => {
    if (!openAlertId || openedAlertIdRef.current === openAlertId) return;
    const row = dataSource.find((item) => item.alert_id === openAlertId);
    if (!row) return;
    openedAlertIdRef.current = openAlertId;
    onOpenDetail(row as AlarmTableDataItem);
  }, [openAlertId, dataSource]);

  const columns: ColumnsType<AlarmTableDataItem> = [
    {
      title: t('alarms.level'),
      dataIndex: 'level',
      key: 'level',
      width: 90,
      fixed: 'left',
      onCell: (record) => getAlarmDetailTriggerCellProps(record, 'level', onOpenDetail),
      render: (_: any, { level }: AlarmTableDataItem) => {
        const target = levelList.find(
          (item) => item.level_id === Number(level),
        );
        return (
          <EventLevelTag
            color={levelMap[level || '']}
            label={target?.level_display_name || '--'}
            icon={<LevelIcon icon={target?.icon || ''} className="h-3.5 w-3.5" />}
          />
        );
      },
    },
    {
      title: t('alarms.firstEventTime'),
      dataIndex: 'first_event_time',
      key: 'first_event_time',
      width: 180,
      render: (_: any, { first_event_time }: AlarmTableDataItem) =>
        first_event_time ? convertToLocalizedTime(first_event_time) : '--',
    },
    {
      title: t('alarms.lastEventTime'),
      dataIndex: 'last_event_time',
      key: 'last_event_time',
      width: 180,
      render: (_: any, { last_event_time }: AlarmTableDataItem) =>
        last_event_time ? convertToLocalizedTime(last_event_time) : '--',
    },
    {
      title: t('alarms.closeTime'),
      dataIndex: 'closed_at',
      key: 'closed_at',
      width: 180,
      render: (_: any, { closed_at }: AlarmTableDataItem) =>
        closed_at ? convertToLocalizedTime(closed_at) : '--',
    },
    {
      title: t('alarms.alertName'),
      dataIndex: 'title',
      key: 'title',
      width: 280,
      onCell: (record) => getAlarmDetailTriggerCellProps(record, 'title', onOpenDetail),
      render: (title: unknown) => {
        const text = typeof title === 'string' && title.trim() ? title : '--';
        return (
          <EllipsisWithTooltip
            text={text}
            className="block w-full truncate"
          />
        );
      },
    },
    {
      title: t('alarms.alertObject'),
      dataIndex: 'resource_name',
      key: 'resource_name',
      width: 180,
      render: (_: unknown, { resource_name }: AlarmTableDataItem) => (
        <EllipsisWithTooltip text={resource_name || '--'} className="block w-full truncate" />
      ),
    },
    {
      title: t('alarms.alertContent'),
      dataIndex: 'content',
      key: 'content',
      width: 310,
      onCell: (record) => getAlarmDetailTriggerCellProps(record, 'content', onOpenDetail),
      render: (content: unknown) => {
        const text = typeof content === 'string' && content.trim() ? content : '--';
        return (
          <EllipsisWithTooltip
            text={text}
            className="block w-full truncate"
          />
        );
      },
    },
    {
      title: t('alarms.incidentName'),
      dataIndex: 'incident_name',
      key: 'incident_name',
      width: 250,
    },
    {
      title: t('alarms.eventCount'),
      dataIndex: 'event_count',
      key: 'event_count',
      width: 100,
      onCell: (record) => getAlarmDetailTriggerCellProps(record, 'event_count', onOpenDetail),
      render: (_: any, record: AlarmTableDataItem) => (
        <span className="text-[var(--color-primary)]">{record.event_count}</span>
      ),
    },
    {
      title: t('alarms.state'),
      dataIndex: 'status',
      key: 'status',
      width: 100,
      onCell: (record) => getAlarmDetailTriggerCellProps(record, 'status', onOpenDetail),
      render: (_: any, record: AlarmTableDataItem) => (
        <span className="inline-flex items-center gap-1">
          <AlarmStatusText
            quiet
            status={record.status}
            label={STATE_MAP[record.status as keyof typeof STATE_MAP] || '--'}
          />
          {record.has_itsm_ticket ? <span className="rounded bg-[var(--color-fill-1)] px-1 text-xs text-[var(--color-primary)]">{t('itsm.linked')}</span> : null}
        </span>
      ),
    },
    {
      title: t('alarms.duration'),
      dataIndex: 'duration',
      key: 'duration',
      width: 140,
      render: (duration: string) => duration || '--',
    },
    {
      title: t('alarmCommon.operator'),
      dataIndex: 'operator_user',
      key: 'operator_user',
      width: 240,
      shouldCellUpdate: (prev: AlarmTableDataItem, next: AlarmTableDataItem) =>
        prev?.operator_user !== next?.operator_user ||
        JSON.stringify(prev?.team) !== JSON.stringify(next?.team),
      render: (_: any, { operator_user, team }: AlarmTableDataItem) => (
        <OperatorWithOrgCell operatorUser={operator_user} team={team} />
      ),
    },
    {
      title: t('alarms.owners'),
      dataIndex: 'owners',
      key: 'owners',
      width: 180,
      render: (_: unknown, { owners }: AlarmTableDataItem) => (
        <EllipsisWithTooltip
          text={Array.isArray(owners) && owners.length ? owners.join('、') : '--'}
          className="block w-full truncate"
        />
      ),
    },
    {
      title: t('alarms.notificationStatus'),
      dataIndex: 'notify_status',
      key: 'notify_status',
      width: 150,
      render: (_: any, { notify_status, notify_total, notify_records }: AlarmTableDataItem) => (
        <NotificationStatusTooltip
          status={notify_status}
          total={notify_total}
          records={notify_records}
        />
      ),
    },
    // {
    //   title: t('alarms.ruleId'),
    //   dataIndex: 'rule_id',
    //   key: 'rule_id',
    //   width: 250,
    // },
    {
      title: t('alarms.createTime'),
      dataIndex: 'created_at',
      key: 'created_at',
      width: 180,
      render: (_: any, { created_at }: AlarmTableDataItem) =>
        created_at ? convertToLocalizedTime(created_at) : '--',
    },
    {
      title: t('alarmCommon.action'),
      key: ALARM_TABLE_ACTION_COLUMN_KEY,
      fixed: 'right',
      width: readonly ? 83 : 151,
      render: (_: any, record: AlarmTableDataItem) => {
        const detail = (
          <Button
            key="detail"
            type="link"
            size="small"
            className="!h-6 !px-0"
            onClick={() => onOpenDetail(record)}
          >
            {t('common.detail')}
          </Button>
        );
        if (readonly) return detail;
        const extra = extraActions?.(record);
        return (
          <AlarmAction
            rowData={[record]}
            btnSize="small"
            maxVisible={2}
            leading={extra ? [detail, extra] : [detail]}
            onAction={onRefresh}
          />
        );
      },
    },
  ];

  const choosableFields = getAlarmTableChoosableColumns(columns) as ColumnItem[];
  const resolvedDisplayFieldKeys =
    displayFieldKeys ?? [...DEFAULT_ALARM_TABLE_FIELD_KEYS];
  const currentColumns = resolveAlarmTableColumns(columns, displayFieldKeys);

  const onSelectFields = (fields: string[]) => {
    setDisplayFieldKeys(fields);
    saveAlarmDisplayFieldKeys(fields, window.localStorage);
  };

  return (
    <>
      <CustomTable
        scroll={tableScrollY ? { y: tableScrollY, x: 'max-content' } : { x: 'max-content' }}
        columns={currentColumns as ColumnsType<TableDataItem>}
        dataSource={dataSource}
        pagination={pagination}
        loading={loading}
        rowKey="id"
        onChange={onChange}
        fieldSetting={{
          showSetting: true,
          displayFieldKeys: resolvedDisplayFieldKeys,
          choosableFields,
        }}
        onSelectFields={onSelectFields}
        rowSelection={
          readonly
            ? undefined
            : { selectedRowKeys, onChange: onSelectionChange }
        }
      />
      <AlertDetail
        ref={detailRef}
        handleAction={onRefresh}
        readonly={readonly}
      />
    </>
  );
};

export default AlarmTable;
