import React from 'react';
import { Dayjs } from 'dayjs';
import type { Organization } from '@/types';

export type {
  CascaderItem,
  Organization,
  OriginOrganization,
  OriginSubGroupItem,
  Pagination,
  SubGroupItem,
  TabItem,
  TimeLineItem,
  TimeSelectorDefaultValue,
  TimeValuesProps,
  ViewQueryKeyValuePairs
} from '@/types';

export interface ColumnItem {
  title: string;
  dataIndex: string;
  key: string;
  render?: (_: unknown, record: any) => React.ReactElement;
  [key: string]: unknown;
}

export interface ListItem {
  title?: string;
  label?: string;
  name?: string;
  icon?: string;
  content?: string;
  display_name?: string;
  id?: string | number;
  value?: string | number;
  [key: string]: any;
}

export interface ModalConfig {
  type: string;
  form: any;
  subTitle?: string;
  title: string;
  [key: string]: any;
}

export interface ModalRef {
  showModal: (config: ModalConfig) => void;
}

export interface TreeItem {
  title: React.ReactElement | string;
  key: string | number;
  label?: string;
  children: TreeItem[];
}

export interface UserItem {
  id: number | string;
  username: string;
  display_name: string;
  [key: string]: unknown;
}

export interface ChartData {
  time: number;
  value: number;
  [key: string]: any;
}

export interface SegmentedItem {
  label: string;
  value: string;
}

export interface TableDataItem {
  id?: number | string;
  [key: string]: any;
}

export interface ModalProps {
  onSuccess?: () => void;
  organizationList?: Organization[];
  fields?: string[];
  [key: string]: any;
}

// 图表组件 Props
export interface BasicBarChartProps {
  data: ChartData[];
  className?: string;
  onXRangeChange?: (arr: [Dayjs, Dayjs]) => void;
}

export interface DashboardWidgetProps {
  rawData: any;
  loading?: boolean;
  config?: any;
}

export interface DashboardChartProps extends DashboardWidgetProps {
  onReady?: (ready: boolean) => void;
}

export interface HexagonData {
  name: string;
  description: React.ReactNode | string;
  fill: string;
}

export interface CardItem {
  id: string;
  name: string;
  description: string;
  icon: string;
  tagList: string[];
}
