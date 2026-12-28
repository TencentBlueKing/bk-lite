import { recordColumn } from '@/components/custom-table/tableColumn';
import type { ColumnsType } from 'antd/es/table';

interface MonitorIdentityEvent {
  monitor_id?: string | null;
  cmdb_id?: string | null;
}

export const getMonitorIdentityColumns = <T extends MonitorIdentityEvent>(
  t: (key: string) => string
): ColumnsType<T> => [
    recordColumn('monitor_id', t('alarms.monitorId'), {
      width: 160,
      render: (text?: string | null) => text || '--',
    }),
    recordColumn('cmdb_id', t('alarms.cmdbId'), {
      width: 160,
      render: (text?: string | null) => text || '--',
    }),
  ];
