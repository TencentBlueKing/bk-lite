import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import type { ModuleItem } from '@/app/system-manager/constants/application';

// Permission related interfaces
export interface DataPermission {
  id: string;
  name: string;
  view: boolean;
  operate: boolean;
  ip?: string;
  [key: string]: any; // Allow additional properties
}

export interface DataItem {
  id: string;
  name: string;
  description: string;
  group_id: string;
  group_name?: string;
  rules: {
    [key: string]: any;
  };
}

export interface FilterQueryItem {
  field: string;
  type: string;
  value?: string | number | boolean | (string | number)[];
  start?: string;
  end?: string;
}

export interface PermissionRuleItem {
  id: string;
  name: string;
  permission: string[];
  scope?: 'condition';
  query_list?: FilterQueryItem[];
}

export interface ConditionPermission {
  id: string;
  name: string;
  view: boolean;
  operate: boolean;
  query_list: FilterQueryItem[];
}

// Permission configuration interfaces
export interface PermissionConfig {
  type: string;
  allEnabled?: boolean;
  allPermissions: {
    view: boolean;
    operate: boolean;
  };
  specificData: Array<DataPermission>;
  conditionData?: ConditionPermission[];
}

// Module permission configuration (for flat structure modules)
export type ModulePermissionConfig = PermissionConfig;

// Provider permission configuration (for nested structure modules)
export interface ProviderPermissionConfig {
  [key: string]: PermissionConfig | ProviderPermissionConfig | undefined;
}

// Using discriminated union type
export type ModulePermission = ModulePermissionConfig | ProviderPermissionConfig;

// Permission state interface
export interface PermissionsState {
  [key: string]: ModulePermission;
}

// Pagination information interface
export interface PaginationInfo {
  current: number;
  pageSize: number;
  total: number;
  query?: string;
}

// Interface for handling nested pagination
export interface IndexedPagination {
  [key: string]: PaginationInfo;
}

export interface PermissionRuleProps {
  value?: any;
  modules: string[];
  moduleConfigs?: ModuleItem[];
  onChange?: (value: any) => void;
  formGroupId?: string;
  formGroupName?: string;
  clientId?: string | null;
  preview?: boolean;
}

// Permission modal related interfaces
export interface AppPermission {
  key: string;
  app: string;
  permission: number;
}

export interface GroupDataRuleOption {
  id: string | number;
  name: string;
  app?: string;
  rules?: DataItem['rules'];
}

export interface PermissionModalProps {
  visible: boolean;
  rules: { [app: string]: number };
  node: TreeDataNode | null;
  onOk: (values: PermissionFormValues) => void;
  onCancel: () => void;
  onCreate?: (app?: string) => void;
  clientModules?: string[];
  fetchGroupDataRule?: (params: {
    params: { group_id: string; page?: number; page_size?: number; search?: string; app?: string; ids?: string };
  }) => Promise<GroupDataRuleOption[] | { items?: GroupDataRuleOption[]; count?: number }>;
}

export interface PermissionFormValues {
  groupName: string;
  permissions: AppPermission[];
  [key: string]: any;
}
