import type { ReactNode } from 'react';

export type {
  CascaderItem,
  ChartData,
  ColumnItem,
  HexagonData,
  ModalConfig,
  ModalProps,
  ModalRef,
  Organization,
  OriginOrganization,
  OriginSubGroupItem,
  Pagination,
  SegmentedItem,
  SubGroupItem,
  TabItem,
  TableDataItem,
  TreeItem,
  UserItem,
  ViewQueryKeyValuePairs
} from './index';
export type { TimeSelectorDefaultValue } from '@/types';

export interface TimeLineItem {
  color?: any;
  children: ReactNode;
}

export interface AlarmLogItem {
  id: number;
  created_at: string;
  operator: string;
  action: 'add' | 'modify' | 'delete' | 'execute';
  target_type: string;
  operator_object: string;
  target_id: string;
  overview: string;
}
