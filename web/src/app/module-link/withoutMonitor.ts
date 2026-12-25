import { monitorInstanceDetailHref } from '@/utils/embeddedModuleHref';
import type { MonitorDetailLinkInput } from './monitorLinks';

// 未安装监控时不向任何 URL 授予仪表盘的继承路径，仍走宿主原有菜单校验。
export const getProfessionalDashboardPermissionPath: (url?: string | null) => string = () => '';

export const buildMonitorDetailHref = ({ instanceId }: MonitorDetailLinkInput): string =>
  monitorInstanceDetailHref(instanceId);
