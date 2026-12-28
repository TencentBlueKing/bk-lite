import { describe, expect, it } from 'vitest';
import { getProfessionalDashboardPermissionPath } from '@bk-lite/monitor-navigation';
import { isProfessionalDashboardRoute } from '@/app/routeScope';
import * as withoutMonitor from '@/app/module-link/withoutMonitor';
import { PROFESSIONAL_DASHBOARD_METADATA, findProfessionalDashboardMetaByKey } from '../../metadata';

describe('专业仪表盘菜单权限', () => {
  it('所有已注册路径和别名按注册顺序继承，保留大小写和子路径规则', () => {
    for (const item of PROFESSIONAL_DASHBOARD_METADATA) {
      for (const key of [item.key, item.objectName, ...item.aliases || []]) {
        if (!key) continue;
        const path = '/monitor/view/dashboard/' + key.toLowerCase().trim();
        const first = findProfessionalDashboardMetaByKey(key);
        expect(isProfessionalDashboardRoute(path)).toBe(true);
        expect(getProfessionalDashboardPermissionPath(path)).toBe(first?.inheritedPermissionPath || '');
        expect(getProfessionalDashboardPermissionPath(path.toUpperCase() + '/child/')).toBe(first?.inheritedPermissionPath || '');
        expect(withoutMonitor.getProfessionalDashboardPermissionPath(path)).toBe('');
      }
    }
  });

  it('缺少权限映射时交还原始菜单判断', () => {
    expect(getProfessionalDashboardPermissionPath('/monitor/view/dashboard/mysql')).toBe('/monitor/view');
    expect(getProfessionalDashboardPermissionPath('/monitor/view/dashboard/mysql_other')).toBe('');
    expect(getProfessionalDashboardPermissionPath('/monitor/view/dashboard/mysql?foo')).toBe('');
    expect(isProfessionalDashboardRoute('/MONITOR/view/dashboard/mysql')).toBe(false);
    expect(isProfessionalDashboardRoute('/monitor/view/detail')).toBe(false);
  });
});
