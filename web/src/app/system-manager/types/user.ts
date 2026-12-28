import type { TableProps } from 'antd';
import type { Key } from 'react';

type UserStatus = 'normal' | 'disabled' | 'locked' | 'password_expired';
type ChangeUserStatusAction = 'enable' | 'disable' | 'unlock' | 'unbind_otp';

// 定义接口
interface UserDataType {
  id?: string;
  key: string;
  username: string;
  email: string;
  phone?: string;
  display_name: string;
  avatar_url?: string;
  name?: string;
  team?: string;
  role?: string;
  roles: Array<{ id: string; name: string }>;
  group_role_list?: string[];
  groups: Array<any>;
  last_login?: string;
  employment_status?: string;
  status?: UserStatus;
  sync_source?: number | null;
  has_otp?: boolean;
}

interface ChangeUserStatusParams {
  user_ids: Key[];
  action: ChangeUserStatusAction;
}

interface ChangeUserStatusSkippedItem {
  id: number;
  reason: string;
}

interface ChangeUserStatusResponse {
  action: ChangeUserStatusAction;
  total: number;
  success_ids: number[];
  skipped: ChangeUserStatusSkippedItem[];
}

interface BatchUpdateUsersParams {
  user_ids: Key[];
  group_ids?: Key[];
  role_ids?: number[];
  rule_ids?: number[];
  overwrite_conflicts?: boolean;
}

interface BatchUpdateUsersFailedItem {
  id: number;
  username?: string;
  reason: string;
}

interface BatchUpdateUsersConflictItem {
  user_id: number;
  username: string;
  group_id: number;
  app: string;
  current_rule_id: number;
  current_rule_name: string;
  submitted_rule_id: number;
  submitted_rule_name: string;
}

interface BatchUpdateUsersResponse {
  total: number;
  success_ids: number[];
  failed: BatchUpdateUsersFailedItem[];
  conflicts: BatchUpdateUsersConflictItem[];
  pending_user_ids: number[];
  overwrite_required: boolean;
}

interface UserImportFailure {
  row_number: number;
  username: string;
  message: string;
}

interface UserImportResult {
  total_count: number;
  success_count: number;
  failed_count: number;
  failures: UserImportFailure[];
}

interface Access {
  manageGroupMembership: boolean;
  view: boolean;
  mapRoles: boolean;
  impersonate: boolean;
  manage: boolean;
}

interface BruteForceStatus {
  numFailures: number;
  disabled: boolean;
  lastIPFailure: string;
  lastFailure: number;
}

interface TransmitUserData {
  id: string;
  createdTimestamp: number;
  username: string;
  enabled: boolean;
  emailVerified: boolean;
  firstName: string;
  lastName: string;
  phone?: string;
  Number: string;
  email: string;
  access: Access;
  team: string;
  role: string;
  bruteForceStatus: BruteForceStatus;
}

// 定义组织列表的接口
type TableRowSelection<T extends object = object> =
    TableProps<T>['rowSelection'];
export type {
  Access,
  BruteForceStatus,
  BatchUpdateUsersConflictItem,
  BatchUpdateUsersFailedItem,
  BatchUpdateUsersParams,
  BatchUpdateUsersResponse,
  ChangeUserStatusAction,
  ChangeUserStatusParams,
  ChangeUserStatusResponse,
  ChangeUserStatusSkippedItem,
  TableRowSelection,
  UserImportFailure,
  UserImportResult,
  TransmitUserData,
  UserDataType,
  UserStatus,
};
