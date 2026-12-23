import { dashboardMetrics, chart } from '../common/metric-config';
import type { SimpleDashboardConfig, SimpleMetricConfig } from '../common/simple-dashboard-core';

export const HEALTH_ENUM = {
  1: { label: 'OK', color: '#27c274' },
  2: { label: 'Warning', color: '#faad14' },
  3: { label: 'Critical', color: '#ff4d4f' }
};

export const POWER_ENUM = {
  0: { label: 'Off', color: '#ff4d4f' },
  1: { label: 'On', color: '#27c274' },
  2: { label: 'Other', color: '#faad14' }
};

export const LINK_ENUM = {
  0: { label: 'Down', color: '#ff4d4f' },
  1: { label: 'Up', color: '#27c274' }
};

const REDFISH = "instance_type='hardware_server', collect_type='redfish', __$labels__";
const IPMI_TEMP = 'ipmi_sensor_value{instance_type=\'hardware_server\', unit="degrees_c", __$labels__}';
const IPMI_WATTS = 'ipmi_sensor_value{instance_type=\'hardware_server\', unit="watts", __$labels__}';
const IPMI_RPM = 'ipmi_sensor_value{instance_type=\'hardware_server\', unit="rpm", __$labels__}';

const redfishMetric = (
  name: string,
  display_name: string,
  dimension: string,
  { description, unit, color }: Pick<SimpleMetricConfig, 'description' | 'unit' | 'color'>,
  fallback?: string
): SimpleMetricConfig => {
  const query = `max by (${dimension}) (${name}_gauge{${REDFISH}}${fallback ? ` or ${fallback}` : ''})`;
  return { name, display_name, description, unit, query, color };
};

const { metrics, series, card } = dashboardMetrics([
  redfishMetric('redfish_system_health', '系统健康', 'instance_id', {
    description: '整机健康状态。',
    unit: 'none',
    color: '#27c274'
  }),
  redfishMetric('redfish_system_power_state', '电源状态', 'instance_id', {
    description: '整机电源开/关状态。',
    unit: 'none',
    color: '#2f6bff'
  }),
  redfishMetric('redfish_manager_health', 'BMC 健康', 'instance_id', {
    description: 'BMC 管理控制器健康。',
    unit: 'none',
    color: '#13c2c2'
  }),
  redfishMetric('redfish_processor_health_rollup', '处理器健康', 'instance_id', {
    description: '全部 CPU 的汇总健康。',
    unit: 'none',
    color: '#597ef7'
  }),
  redfishMetric('redfish_memory_health_rollup', '内存健康', 'instance_id', {
    description: '全部内存的汇总健康。',
    unit: 'none',
    color: '#8a5cff'
  }),
  redfishMetric('redfish_power_consumed_watts', '整机功耗', 'instance_id', {
    description: '系统当前消耗功率。',
    unit: 'watts',
    color: '#ff8a1f'
  }, IPMI_WATTS),
  redfishMetric('redfish_firmware_info', '固件', 'bmc_firmware, bios_version', {
    description: 'BMC / BIOS 版本信息。',
    unit: 'none',
    color: '#597ef7'
  }),
  redfishMetric('redfish_temperature_celsius', '温度', 'name', {
    description: '各温度传感器读数。',
    unit: 'celsius',
    color: '#f5222d'
  }, IPMI_TEMP),
  redfishMetric('redfish_fan_speed', '风扇转速', 'name', {
    description: '各风扇转速。',
    unit: 'none',
    color: '#13c2c2'
  }, IPMI_RPM),
  redfishMetric('redfish_fan_health', '风扇健康', 'name', {
    description: '各风扇健康状态。',
    unit: 'none',
    color: '#27c274'
  }),
  redfishMetric('redfish_psu_health', '电源健康', 'name', {
    description: '各电源模块健康。',
    unit: 'none',
    color: '#722ed1'
  }),
  redfishMetric('redfish_psu_input_watts', '电源输入功率', 'name', {
    description: '各电源模块输入功率。',
    unit: 'watts',
    color: '#ff8a1f'
  }),
  redfishMetric('redfish_psu_input_voltage', '电源输入电压', 'name', {
    description: '各电源模块输入电压。',
    unit: 'volts',
    color: '#d48806'
  }),
  redfishMetric('redfish_storage_health', '存储子系统健康', 'id', {
    description: '存储子系统汇总健康。',
    unit: 'none',
    color: '#2f6bff'
  }),
  redfishMetric('redfish_storage_controller_health', '存储控制器健康', 'id, storage_id', {
    description: '存储控制器健康。',
    unit: 'none',
    color: '#597ef7'
  }),
  redfishMetric('redfish_nic_port_link_up', '网口链路', 'adapter_id, id', {
    description: '网口链路是否连通。',
    unit: 'none',
    color: '#27c274'
  }),
  redfishMetric('redfish_nic_port_health', '网口健康', 'adapter_id, id', {
    description: '网口健康状态。',
    unit: 'none',
    color: '#13c2c2'
  }),
  redfishMetric('redfish_nic_port_speed_mbps', '网口速率', 'adapter_id, id', {
    description: '网口当前链路速率。',
    unit: 'none',
    color: '#2f6bff'
  })
]);

/**
 * Hardware Server 专业盘：Redfish 整机健康 + 热功耗 + 风扇/电源/网口/存储子系统。
 * 温度 / 风扇 / 整机功耗对 IPMI 同类物理量做 PromQL `or` 回退；Redfish 独有健康卡无数据时隐藏。
 * 不按品牌拆盘，也不逐盘 GET。
 */
export const HARDWARE_SERVER_DASHBOARD_CONFIG: SimpleDashboardConfig = {
  routeKey: 'hardware-server',
  pageTitle: '硬件服务器监控仪表盘',
  objectFallbackName: 'Hardware Server',
  instanceType: 'hardware_server',
  collectionStatusQuery:
    "count({instance_type='hardware_server', __$labels__}) by (instance_id)",
  metaItems: ['Telegraf', 'redfish'],
  metrics,
  summaryCards: [
    card('redfish_system_health', {
      unit: false,
      icon: 'health',
      enumMap: HEALTH_ENUM,
      hideTrend: true,
      hideWhenNoData: true,
      guide: '整机当前健康状态：OK 正常，Warning 警告，Critical 严重。'
    }),
    card('redfish_system_power_state', {
      unit: false,
      icon: 'thunder',
      enumMap: POWER_ENUM,
      hideTrend: true,
      hideWhenNoData: true,
      guide: '整机电源开/关状态：On 开机，Off 关机，Other 其它状态。'
    }),
    card('redfish_manager_health', {
      unit: false,
      icon: 'node',
      enumMap: HEALTH_ENUM,
      hideTrend: true,
      hideWhenNoData: true,
      guide: '管理控制器当前健康状态：OK 正常，Warning 警告，Critical 严重。'
    }),
    card('redfish_power_consumed_watts', {
      icon: 'thunder',
      compare: true,
      compareFavorableDirection: 'down',
      guide: '系统当前消耗功率。'
    }),
    card('redfish_processor_health_rollup', {
      unit: false,
      icon: 'health',
      enumMap: HEALTH_ENUM,
      hideTrend: true,
      hideWhenNoData: true,
      guide: '全部 CPU 的汇总健康（非单颗）：OK 正常，Warning 警告，Critical 严重。'
    }),
    card('redfish_memory_health_rollup', {
      unit: false,
      icon: 'memory',
      enumMap: HEALTH_ENUM,
      hideTrend: true,
      hideWhenNoData: true,
      guide: '全部内存的汇总健康（非单条）：OK 正常，Warning 警告，Critical 严重。'
    })
  ],
  charts: [
    {
      title: '温度',
      subtitle: '按传感器',
      metric: 'redfish_temperature_celsius',
      keepDimensionSeries: true,
      guide: [
        {
          label: '温度',
          detail: '进风口、CPU 等温度传感器，按传感器分线。'
        }
      ],
      series: [series('redfish_temperature_celsius')]
    },
    chart({
      title: '整机功耗',
      subtitle: '系统功耗',
      guide: '系统当前消耗功率；持续抬升时结合风扇与进风温度排查。',
      series: [series('redfish_power_consumed_watts', '系统功耗')]
    }),
    {
      title: '风扇转速',
      subtitle: '按风扇 · RPM',
      metric: 'redfish_fan_speed',
      keepDimensionSeries: true,
      guide: [
        {
          label: '风扇转速',
          detail: '各风扇转速；健康状态见右侧表。'
        }
      ],
      series: [{ metric: 'redfish_fan_speed', label: '转速', color: '#13c2c2' }]
    },
    {
      title: '固件资产',
      subtitle: 'BMC / BIOS 版本',
      metric: 'redfish_firmware_info',
      keepDimensionSeries: true,
      guide: [{ label: '固件', detail: '展示 BMC 与 BIOS 版本。' }],
      series: [{ metric: 'redfish_firmware_info', label: '固件', color: '#597ef7' }]
    },
    {
      title: '风扇健康',
      subtitle: '按风扇',
      metric: 'redfish_fan_health',
      keepDimensionSeries: true,
      guide: [
        {
          label: '风扇健康',
          detail: '各风扇健康状态：OK 正常，Warning 警告，Critical 严重。'
        }
      ],
      series: [{ metric: 'redfish_fan_health', label: '健康', color: '#27c274' }]
    },
    {
      title: '电源健康',
      subtitle: '按电源模块',
      metric: 'redfish_psu_health',
      keepDimensionSeries: true,
      guide: [
        {
          label: '电源健康',
          detail: '各电源模块健康状态：OK 正常，Warning 警告，Critical 严重。'
        }
      ],
      series: [{ metric: 'redfish_psu_health', label: '健康', color: '#722ed1' }]
    },
    {
      title: '电源输入功率',
      subtitle: '按电源模块',
      metric: 'redfish_psu_input_watts',
      keepDimensionSeries: true,
      guide: [{ label: '输入功率', detail: '热备电源输入功率通常接近 0。' }],
      series: [series('redfish_psu_input_watts', '输入功率')]
    },
    {
      title: '电源输入电压',
      subtitle: '按电源模块',
      metric: 'redfish_psu_input_voltage',
      keepDimensionSeries: true,
      guide: [{ label: '输入电压', detail: '各电源模块的输入电压。' }],
      series: [series('redfish_psu_input_voltage', '输入电压')]
    },
    {
      title: '存储健康',
      subtitle: '按子系统',
      metric: 'redfish_storage_health',
      keepDimensionSeries: true,
      guide: [
        {
          label: '存储健康',
          detail: '存储子系统汇总健康（不含逐盘）：OK 正常，Warning 警告，Critical 严重。'
        }
      ],
      series: [{ metric: 'redfish_storage_health', label: '健康', color: '#2f6bff' }]
    },
    {
      title: '控制器健康',
      subtitle: '按控制器',
      metric: 'redfish_storage_controller_health',
      keepDimensionSeries: true,
      guide: [
        {
          label: '控制器健康',
          detail: '各存储控制器健康状态：OK 正常，Warning 警告，Critical 严重。'
        }
      ],
      series: [{ metric: 'redfish_storage_controller_health', label: '健康', color: '#597ef7' }]
    },
    {
      title: '网口链路',
      subtitle: '按端口',
      metric: 'redfish_nic_port_link_up',
      keepDimensionSeries: true,
      guide: [
        {
          label: '网口链路',
          detail: '各网口链路状态：Up 连通，Down 断开。'
        }
      ],
      series: [{ metric: 'redfish_nic_port_link_up', label: '链路', color: '#27c274' }]
    },
    {
      title: '网口健康',
      subtitle: '按端口',
      metric: 'redfish_nic_port_health',
      keepDimensionSeries: true,
      guide: [
        {
          label: '网口健康',
          detail: '各网口健康状态：OK 正常，Warning 警告，Critical 严重。'
        }
      ],
      series: [{ metric: 'redfish_nic_port_health', label: '健康', color: '#13c2c2' }]
    },
    {
      title: '网口速率',
      subtitle: 'Mbps',
      metric: 'redfish_nic_port_speed_mbps',
      keepDimensionSeries: true,
      guide: [{ label: '速率', detail: '网口当前链路速率。' }],
      series: [{ metric: 'redfish_nic_port_speed_mbps', label: '速率', color: '#2f6bff' }]
    }
  ],
  details: []
};
