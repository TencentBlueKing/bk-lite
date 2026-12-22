'use client';

import React from 'react';
import { SWITCH_DASHBOARD_CONFIG } from './config';
import { SnmpDashboard, PERFORMANCE_TRENDS } from '../common/snmp/dashboard';
import { useHealthDashboard } from '../common/snmp/health';
import InterfaceBoard from '../common/interface-board';

// 通用交换机始终展示的面板（所有品牌都采集 IF-MIB 接口 / 运行时长 / 流量）
const UNIVERSAL_KPI = ['运行时长', '入向总流量', '出向总流量'];
const HEALTH_KPI = ['CPU 使用率', '内存使用率', '最高温度'];
// 仅当实例采集到厂商私有健康指标（如思科 CPU/内存/温度）时才显示的健康面板
const HEALTH_METRICS = [
  'device_cpu_usage',
  'device_memory_usage',
  'device_temperature_celsius',
  'device_fan_state'
];

export default function SwitchDashboardPage() {
  const device = useHealthDashboard(SWITCH_DASHBOARD_CONFIG, 'switch');
  const { dashboard, resolved } = device;

  // 健康区段开关：品牌命中时按能力矩阵判定（确定性，区分"不支持"与"暂时没数据"）；
  // 未命中品牌时退回原有"数据存在性"判定，保证不退化已可用实例。
  const hasHealthData = (dashboard.summaryCards || []).some(
    (c) =>
      HEALTH_METRICS.includes(c.card?.metric) &&
      Array.isArray(c.trendData) &&
      c.trendData.length > 0
  );
  const hasHealthCapability = resolved.matched
    ? (['cpu', 'memory', 'temperature'] as const).some((cap) => resolved.capabilities.has(cap))
    : hasHealthData;

  // 健康场景：运行时长 + CPU/内存/温度 + 入向 = 5 张 + 采集状态卡 = 6，正好一行。
  // 通用场景或健康指标尚未到达：运行时长 + 入向 + 出向 + 采集状态 = 4，按实际张数铺满，不留空列。
  const kpiTitles = hasHealthCapability
    ? ['运行时长', ...HEALTH_KPI, '入向总流量']
    : UNIVERSAL_KPI;

  return (
    <SnmpDashboard
      device={device}
      Interfaces={InterfaceBoard}
      kpiTitles={kpiTitles}
      sections={hasHealthCapability
        ? [
          PERFORMANCE_TRENDS,
          { title: '温度与硬件状态', charts: [['温度趋势', 4], ['风扇状态', 4], ['电源状态', 4]] }
        ]
        : [{ title: '流量趋势', charts: [['设备收发流量趋势', 12]] }]}
    />
  );
}
