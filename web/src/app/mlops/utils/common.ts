import { isJsonArray } from '@/utils/jsonArray';
import { createUniqueColorGenerator } from '@/utils/chartStyle';
import { MetricItem, ListItem, UserProfile } from "@/app/mlops/types";
import type { Group } from '@/types';
import { useChartTime } from '@/hooks/useChartTime';
import dayjs from "dayjs";

export const isStringArray = isJsonArray;

// 根据指标枚举获取值
export const getEnumValue = (metric: MetricItem, id: number | string) => {
  const { unit: input = '' } = metric || {};
  if (!id && id !== 0) return '--';
  if (isStringArray(input)) {
    return (
      JSON.parse(input).find((item: ListItem) => item.id === id)?.name || id
    );
  }
  return isNaN(+id)
    ? id
    : (+id).toFixed(2);
};

// 根据字符串生成确定性颜色（同一标签名始终返回同一颜色）
export const hashColor = (name: string): string => {
  let hash = 0;
  for (let i = 0; i < name.length; i++) {
    hash = name.charCodeAt(i) + ((hash << 5) - hash);
  }
  const h = ((hash % 360) + 360) % 360;
  return `hsl(${h}, 65%, 50%)`;
};

export const generateUniqueRandomColor = createUniqueColorGenerator();

export const useFormatTime = () => useChartTime('seconds');

// 柱形图或者折线图单条线时，获取其最大值、最小值、平均值和最新值、和
export const calculateMetrics = (data: any[], key = 'value1') => {
  if (!data || data.length === 0) return {};
  const values = data.map((item) => item[key]);
  const maxValue = Math.max(...values);
  const minValue = Math.min(...values);
  const sumValue = values.reduce((sum, value) => sum + value, 0);
  const avgValue = sumValue / values.length;
  const latestValue = values[values.length - 1];
  return {
    maxValue,
    minValue,
    avgValue,
    sumValue,
    latestValue,
  };
};

// 导出文件为csv
export const exportToCSV = (data: any[], columns: string[]) => {
  // 1. 生成表头
  const headers = columns.join(',');
  // 2. 生成数据行
  const rows = data.map(row =>
    columns.map(col => {
      let value = row[col] || 0;
      if (col === 'timestamp' && value) {
        // 支持秒或毫秒时间戳
        value = dayjs(
          typeof value === 'number'
            ? (value.toString().length === 10 ? value * 1000 : value)
            : value
        ).format('YYYY-MM-DD HH:mm:ss');
      }
      // 处理逗号、引号等特殊字符
      if (typeof value === 'string' && (value.includes(',') || value.includes('"'))) {
        return `"${value.replace(/"/g, '""')}"`;
      }
      return value ?? '';
    }).join(',')
  );
  // 3. 合并为完整 CSV 字符串
  const csvContent = [headers, ...rows].join('\n');

  // 4. 创建 Blob 并下载
  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
  return blob;
};

export const getName = (targetID: string, data: UserProfile[] | null) => {
  if (data) {
    const target = data.find((u) => String(u.id) === String(targetID));
    const name = target?.first_name + target?.last_name;
    return name || '--';
  }
  return '--';
};

export const getGroupNamesByIds = (groupIds: Array<string | number> | undefined, groups: Group[] = []): string[] => {
  if (!Array.isArray(groupIds) || groupIds.length === 0) {
    return [];
  }

  const groupNameMap = new Map(groups.map((group) => [String(group.id), group.name]));

  return groupIds
    .map((groupId) => groupNameMap.get(String(groupId)))
    .filter((name): name is string => Boolean(name));
};

export const formatGroupNames = (groupIds: Array<string | number> | undefined, groups: Group[] = []): string => {
  const groupNames = getGroupNamesByIds(groupIds, groups);
  return groupNames.length > 0 ? groupNames.join(' / ') : '--';
};

// Generate curl example for serving API
export const generateCurlExample = (endpoint: string, requestBody: object): string => {
  const bodyStr = JSON.stringify(requestBody, null, 2).split('\n').map((line, i) => i === 0 ? line : '  ' + line).join('\n');
  
  return `curl -X POST "${endpoint}" \\
  -H "Content-Type: application/json" \\
  -d '${bodyStr}'`;
};
