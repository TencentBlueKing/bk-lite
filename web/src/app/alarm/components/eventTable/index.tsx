import React, { useState } from 'react';
import CustomTable from '@/components/custom-table';
import FieldGuideTip from '@/components/field-guide-tip';
import AlarmStatusText from '@/app/alarm/components/alarm-status-text';
import EventLevelTag from '@/app/alarm/components/event-level-tag';
import LevelIcon from '@/app/alarm/components/levelIcon';
import { Drawer, Button } from 'antd';
import { ColumnsType } from 'antd/es/table';
import { useTranslation } from '@/utils/i18n';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useCommon } from '@/app/alarm/context/common';
import { presentEventRawData } from '@/app/alarm/utils/eventRawData';
import ShieldReplayNote from '@/app/alarm/components/shield-replay-note';
import { useStateMap } from '@/app/alarm/constants/alarm';
import { EventTableItem } from '@/app/alarm/types/integration';
import { getMonitorIdentityColumns } from '@/app/alarm/components/monitor-object-list/columns';

interface EventTableProps {
  dataSource: EventTableItem[];
  loading?: boolean;
  tableScrollY?: string;
  pagination: {
    current: number;
    pageSize: number;
    total: number;
  };
  onChange: (pagination: { current: number; pageSize: number }) => void;
}

const EventTable: React.FC<EventTableProps> = ({
  dataSource,
  loading,
  pagination,
  tableScrollY,
  onChange,
}) => {
  const { t } = useTranslation();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { levelListEvent, levelMapEvent } = useCommon();
  const [rawVisible, setRawVisible] = useState(false);
  const [rawData, setRawData] = useState<unknown>();
  const STATE_MAP = useStateMap();

  const handleShowRaw = (record: EventTableItem) => {
    setRawData(presentEventRawData(record));
    setRawVisible(true);
  };

  const timeColumnTitle = (label: string, tip: string) => (
    <span className="inline-flex items-center">
      {label}
      <FieldGuideTip title={label} short={tip} />
    </span>
  );

  const columns: ColumnsType<EventTableItem> = [
    { title: 'ID', dataIndex: 'id', key: 'id', width: 110 },
    {
      title: t('alarms.level'),
      dataIndex: 'level',
      key: 'level',
      width: 110,
      render: (_: any, { level }) => {
        const target = levelListEvent.find(
          (item) => item.level_id === Number(level)
        );
        return (
          <EventLevelTag
            color={levelMapEvent[level || '']}
            label={target?.level_display_name || '--'}
            icon={<LevelIcon icon={target?.icon || ''} className="h-3.5 w-3.5" />}
          />
        );
      },
    },
    {
      title: timeColumnTitle(
        t('alarms.receivedTime'),
        t('alarms.receivedTimeTip')
      ),
      dataIndex: 'received_at',
      key: 'received_at',
      width: 180,
      render: (text: string) => (text ? convertToLocalizedTime(text) : '--'),
    },
    {
      title: timeColumnTitle(
        t('alarms.occurrenceTime'),
        t('alarms.occurrenceTimeTip')
      ),
      dataIndex: 'start_time',
      key: 'start_time',
      width: 180,
      render: (text: string) => (text ? convertToLocalizedTime(text) : '--'),
    },
    {
      title: t('alarms.eventTitle'),
      dataIndex: 'title',
      key: 'title',
      width: 230,
      render: (text: string, record: EventTableItem) => (
        <div>
          <div>{text || '--'}</div>
          <ShieldReplayNote raw={record.raw_data} />
        </div>
      ),
    },
    {
      title: t('alarms.object'),
      dataIndex: 'resource_type',
      key: 'resource_type',
      width: 120,
    },
    ...getMonitorIdentityColumns<EventTableItem>(t),
    {
      title: t('alarms.state'),
      dataIndex: 'status',
      key: 'status',
      width: 100,
      render: (_: any, { status }: EventTableItem) => (
        <AlarmStatusText
          quiet
          status={status}
          label={STATE_MAP[status as keyof typeof STATE_MAP] || '--'}
        />
      ),
    },
    {
      title: t('alarms.metricName'),
      dataIndex: 'item',
      key: 'item',
      width: 120,
    },
    {
      title: t('alarms.metricValue'),
      dataIndex: 'value',
      key: 'value',
      width: 120,
    },
    {
      title: t('alarms.source'),
      dataIndex: 'source_name',
      key: 'source_name',
      width: 120,
    },
    {
      title: t('integration.pushSourceId'),
      dataIndex: 'push_source_id',
      key: 'push_source_id',
      width: 140,
      render: (text: string) => text || '--',
    },
    {
      title: t('alarmCommon.action'),
      key: 'action',
      fixed: 'right',
      width: 100,
      render: (_: any, record: EventTableItem) => (
        <Button type="link" onClick={() => handleShowRaw(record)}>
          {t('alarms.rawData')}
        </Button>
      ),
    },
  ];

  return (
    <>
      <CustomTable
        rowKey="id"
        loading={loading}
        columns={columns}
        dataSource={dataSource}
        scroll={{ x: 'max-content', y: tableScrollY }}
        pagination={{
          current: pagination.current,
          pageSize: pagination.pageSize,
          total: pagination.total,
        }}
        onChange={(pag) =>
          onChange({
            current: pag.current ?? pagination.current,
            pageSize: pag.pageSize ?? pagination.pageSize,
          })
        }
      />
      <Drawer
        title={t('alarms.rawData')}
        open={rawVisible}
        width={600}
        onClose={() => setRawVisible(false)}
        maskClosable={false}
      >
        <ShieldReplayNote raw={rawData} className="mb-3 text-sm text-[var(--color-text-3)]" />
        <pre
          style={{
            whiteSpace: 'pre-wrap',
            wordBreak: 'break-word',
            overflow: 'auto',
            maxHeight: 'calc(100vh - 120px)',
            backgroundColor: '#f6f8fa',
            padding: '16px',
            borderRadius: '6px',
            fontSize: '14px',
            lineHeight: '1.5',
          }}
        >
          {JSON.stringify(rawData, null, 2)}
        </pre>
      </Drawer>
    </>
  );
};

export default EventTable;
