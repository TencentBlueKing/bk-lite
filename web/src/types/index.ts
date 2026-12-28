import React from 'react';
import { Dayjs } from 'dayjs';
export interface TimeSelectorDefaultValue {
  selectValue: number | null;
  rangePickerVaule: [Dayjs, Dayjs] | null;
}

export interface ColumnItem {
  title: string;
  dataIndex: string;
  key: string;
  render?: (_: unknown, record: any) => React.ReactNode;
  [key: string]: unknown;
}

export interface GroupFieldItem {
  title: string;
  key: string;
  child: ColumnItem[];
}

export interface ListItem {
  title?: string;
  label?: string;
  name?: string;
  id?: string | number;
  value?: string | number;
  color?: string;
}

export interface groupProps {
  id: string;
  name: string;
  path: string;
}

export interface Group {
  id: string;
  name: string;
  children?: Group[];
  hasAuth?: boolean;
  parentId?: string;
  subGroupCount?: number;
  subGroups?: Group[];
  is_builtin?: boolean;
}

export interface UserInfoContextType {
  loading: boolean;
  roles: string[];
  groups: Group[];
  groupTree: Group[];
  moduleGroupTree?: Group[];
  selectedGroup: Group | null;
  flatGroups: Group[];
  isSuperUser: boolean;
  isFirstLogin: boolean;
  userId: string;
  username: string;
  displayName: string;
  setSelectedGroup: (group: Group) => void;
  refreshUserInfo: () => Promise<void>;
  includeChildren: boolean;
  setIncludeChildren: (checked: boolean) => void;
  /** 用户切换前是 stable，避免 login_info 回填组织时把页面再挂载一次。 */
  scopeKey: string;
  beginOrgSwitch: (nextScopeKey: string, deferKey?: boolean) => void;
}

export interface ClientData {
  id: string;
  name: string;
  display_name: string;
  description: string;
  url: string;
  icon?: string;
  is_build_in?: boolean;
  tags?: string[];
}

export interface AppConfigItem extends ClientData {
  index: number;
}

export interface TourItem {
  title: string;
  description: string;
  cover?: string;
  target: string;
  mask?: any;
  order: number;
}

export interface MenuItem {
  name: string;
  display_name?: string;
  url: string;
  icon: string;
  iconNode?: React.ReactNode;
  title: string;
  operation: string[];
  tour?: TourItem;
  isDirectory?: boolean;
  isNotMenuItem?: boolean;
  hasDetail?: boolean;
  children?: MenuItem[];
  withParentPermission?: boolean;
}

export interface Option {
  label: string;
  value: string;
}

export interface EntityListProps<T> {
  data: T[];
  loading: boolean;
  searchSize?: 'large' | 'middle' | 'small';
  singleActionType?: 'button' | 'icon';
  filterOptions?: Option[];
  filter?: boolean;
  filterPlaceholder?: string;
  filterLoading?: boolean;
  search?: boolean;
  toolbarPrefix?: React.ReactNode;
  /** split：内容区无标题时查询靠左、操作靠右。默认 grouped，查询和操作靠右。 */
  toolbarLayout?: 'grouped' | 'split';
  operateSection?: React.ReactNode;
  infoText?: string;
  nameField?: string;
  iconRender?: (icon: string) => React.ReactNode;
  descSlot?: (item: T) => React.ReactNode;
  showBuiltinTag?: boolean;
  menuActions?: (item: T) => React.ReactNode;
  singleAction?: (item: T) => { text: string; onClick: (item: T) => void };
  openModal?: (item?: T) => void;
  onSearch?: (value: string) => void;
  onCardClick?: (item: T) => void;
  changeFilter?: (value: string[]) => void;
  /** 自定义卡片渲染；传入后覆盖默认卡片壳（OpsPilot Look B 等） */
  renderCard?: (item: T) => React.ReactNode;
  /** 隐藏顶部工具条（由页面页头自行承载搜索/新建时使用） */
  hideToolbar?: boolean;
  /** 加载态自定义内容（如骨架屏）；未传则沿用居中 Spin */
  loadingContent?: React.ReactNode;
}

export interface TimeSelectorRef {
  getValue: () => number[] | null;
}

export interface HeatMapDataItem {
  event_time: string;
  [key: string]: any;
}

export interface CascaderItem {
  label: string;
  value: string | number;
  children: CascaderItem[];
}

export interface SubGroupItem {
  value?: string;
  label?: string;
  children?: Array<SubGroupItem>;
}

export interface TimeValuesProps {
  timeRange: number[];
  originValue: number | null;
}

export interface Organization {
  id: string;
  name: string;
  label?: string;
  value?: string;
  children: Array<SubGroupItem>;
  [key: string]: unknown;
}

export interface OriginSubGroupItem {
  id: string;
  name: string;
  parentId: string;
  subGroupCount: number;
  subGroups: Array<OriginSubGroupItem>;
}

export interface OriginOrganization {
  id: string;
  name: string;
  subGroupCount: number;
  subGroups: Array<OriginSubGroupItem>;
  [key: string]: unknown;
}

export interface Pagination {
  current: number;
  total: number;
  pageSize: number;
}

export interface ThresholdField {
  level: string;
  method: string;
  value: number | null;
}

export interface TabItem {
  key: string;
  label: string;
  name?: string;
  children?: React.ReactElement | string;
}

export interface TimeLineItem {
  color: string;
  children: React.ReactElement;
}

export interface ViewQueryKeyValuePairs {
  keys: string[];
  values: string[];
}
