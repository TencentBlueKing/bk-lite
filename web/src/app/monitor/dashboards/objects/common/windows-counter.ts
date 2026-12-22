import type { SimpleMetricConfig } from './simple-dashboard-core';

export const HTTP_PROBE_ENUM = {
  0: { label: '成功', color: '#27c274' },
  1: { label: '内容不匹配', color: '#faad14' },
  2: { label: '读取失败', color: '#faad14' },
  3: { label: '连接失败', color: '#ff4d4f' },
  4: { label: '超时', color: '#ff4d4f' },
  5: { label: 'DNS 错误', color: '#ff4d4f' },
  6: { label: '状态码不匹配', color: '#faad14' },
};

type CounterDisplay = Pick<SimpleMetricConfig, 'description' | 'unit' | 'color'> & { name?: string };

// PerfMon 字段区分大小写，仪表盘 ID 默认小写。已有别名必须保留以匹配卡片与历史配置。
export function windowsCounter(prefix: string, queryFor: (field: string) => string) {
  return (field: string, display_name: string, display: CounterDisplay): SimpleMetricConfig => {
    const { name = `${prefix}_${field.toLowerCase()}`, description, unit, color } = display;
    return { name, display_name, description, unit, query: queryFor(field), color };
  };
}
