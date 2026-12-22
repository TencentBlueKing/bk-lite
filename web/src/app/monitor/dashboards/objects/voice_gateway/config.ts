import { buildTrafficPanels } from '../common/snmp/traffic';
import type { SimpleDashboardConfig } from '../common/simple-dashboard-core';

// 共享语音网关仪表盘：覆盖 bk-lite VoiceGateway 对象下的 SNMP 插件（首品牌 AudioCodes）。
// 接口-only 基线：仅采集 IF-MIB 64 位 HC 接口流量（ifHCInOctets/ifHCOutOctets）+ 运行时长。
// 通话/媒体/SBC 会话等私有健康指标为 per-row 索引表（需行级过滤），telegraf 无法采集 → 不展示。
// 取不到的实例对应卡片/趋势显示「--」/空，不伪造。
export const VOICE_GATEWAY_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'voice_gateway',
  pageTitle: '语音网关监控仪表盘',
  objectFallbackName: 'VoiceGateway',
  instanceType: 'voice_gateway',
  collectionStatusQuery:
    "count({instance_type='voice_gateway', __$labels__}) by (instance_id)",
  ...buildTrafficPanels()
};
