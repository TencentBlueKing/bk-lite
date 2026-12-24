import { MODULE_ADMIN_ROLE, MODULE_AUDITOR_ROLE } from '@/utils/moduleAccess';

export function canAssignModuleRoles(isSuperUser?: boolean): boolean {
  return Boolean(isSuperUser);
}

export function canAssignPlatformIdentities(isSuperUser?: boolean, loginInfoReady = true): boolean {
  return Boolean(isSuperUser) && loginInfoReady;
}

export function isModuleBuiltinRole(name?: string | null): boolean {
  return name === MODULE_ADMIN_ROLE || name === MODULE_AUDITOR_ROLE;
}

export function extractModuleRoleIds(
  roleData: Array<{ children?: Array<{ id: number; name?: string; builtin?: string }> }> | undefined,
): number[] {
  const ids: number[] = [];
  for (const item of roleData || []) {
    for (const child of item.children || []) {
      if (child.builtin === 'module' || isModuleBuiltinRole(child.name)) {
        ids.push(child.id);
      }
    }
  }
  return ids;
}

export function moduleRoleDescription(
  name: string | null | undefined,
  appName: string,
  t: (key: string, fallback?: string, values?: { app: string }) => string,
): string {
  const values = { app: appName };
  if (name === MODULE_ADMIN_ROLE) {
    return t(
      'system.role.moduleAdminDesc',
      '拥有 {app} 的全部菜单和操作权限，可管理所有组织的 {app} 数据。',
      values,
    );
  }
  if (name === MODULE_AUDITOR_ROLE) {
    return t(
      'system.role.moduleAuditorDesc',
      '可查看 {app} 的全部菜单，可查看所有组织的 {app} 数据，不能修改。',
      values,
    );
  }
  return '';
}

export function moduleRoleLabel(
  name: string | null | undefined,
  t: (key: string, fallback?: string, values?: { app: string }) => string,
  appName?: string,
): string {
  if (name === MODULE_ADMIN_ROLE) {
    if (appName) {
      return t('system.role.moduleAdminName', '{app}管理员', { app: appName });
    }
    return t('system.role.moduleAdmin', '模块管理员');
  }
  if (name === MODULE_AUDITOR_ROLE) {
    if (appName) {
      return t('system.role.moduleAuditorName', '{app}审计员', { app: appName });
    }
    return t('system.role.moduleAuditor', '模块审计员');
  }
  return name || '';
}
