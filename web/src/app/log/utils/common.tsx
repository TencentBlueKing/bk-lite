import * as organizationTree from '@/utils/organizationTree';
import { getRecentTimeRange as resolveRecentTimeRange } from '@/utils/relativeTime';
import { isJsonArray } from '@/utils/jsonArray';
import { createUniqueColorGenerator } from '@/utils/chartStyle';
import {
  TreeItem,
} from '@/app/log/types';
import { DetailItem, LogStream } from '@/app/log/types/search';
import dayjs from 'dayjs';
import React from 'react';

export const isStringArray = isJsonArray;
export const { findGroupNameById, showGroupName, transformTreeData } = organizationTree;
export const getRecentTimeRange = resolveRecentTimeRange;

// 获取头像随机色
export const getRandomColor = () => {
  const colors = ['#875CFF', '#FF9214', '#00CBA6', '#1272FF'];
  const randomIndex = Math.floor(Math.random() * colors.length);
  return colors[randomIndex];
};

export const generateUniqueRandomColor = createUniqueColorGenerator();

// 日志搜索数据处理
export const aggregateLogs = (logs: LogStream[]) => {
  try {
    const timeMap = new Map<string, { value: number; details: DetailItem[] }>();

    logs.forEach((log) => {
      log.timestamps.forEach((timestamp, index) => {
        const value = log.values[index];

        if (!timeMap.has(timestamp)) {
          timeMap.set(timestamp, {
            value: 0,
            details: [],
          });
        }

        const entry = timeMap.get(timestamp)!;
        entry.value += value;
        entry.details.push({
          stream: log.fields?._stream || '--',
          value: value,
        });
      });
    });

    return Array.from(timeMap.entries()).map(([time, { value, details }]) => ({
      time: dayjs(time).valueOf(),
      value,
      detail: details,
    }));
  } catch {
    return [];
  }
};

// 数组转义
export const escapeArrayToJson = (arr: React.Key[]) => {
  return JSON.stringify(arr).replace(/"/g, '\\"');
};

// 树形组件根据 id 查 label。key 可能是 number（建树）或 string（Ant Tree / 回调），须归一化比较。
export const findLabelById = (
  data: TreeItem[],
  key: string | number
): string | null => {
  const target = String(key);
  for (const node of data) {
    if (String(node.key) === target) {
      return node.label as string;
    }
    if (node.children) {
      const result = findLabelById(node.children, key);
      if (result) {
        return result;
      }
    }
  }
  return null;
};

export const findTreeParentKey = (
  treeData: TreeItem[],
  targetKey: React.Key
): React.Key | null => {
  let parentKey: React.Key | null = null;
  const target = String(targetKey);
  const loop = (nodes: TreeItem[], parent: React.Key | null) => {
    for (const node of nodes) {
      if (String(node.key) === target) {
        parentKey = parent;
        return;
      }
      if (node.children) {
        loop(node.children, node.key); // 递归遍历子节点
      }
    }
  };
  loop(treeData, null); // 初始父节点为 null
  return parentKey;
};

// 判断一个字符串是否是JSON
export const isJSON = (input: string): boolean => {
  try {
    if (typeof input !== 'string') {
      return false;
    }
    const parsed = JSON.parse(input);
    return !!parsed;
  } catch {
    return false;
  }
};

/**
 * 判断值是否可以转换为数字，如果可以则保留两位小数，否则返回原值
 * @param value 要处理的值
 * @returns 如果是数字则返回保留两位小数的数字，否则返回原值
 */
export const formatNumericValue = (value: any): string | number => {
  try {
    // 处理 null、undefined、空字符串等特殊情况
    if (value === null || value === undefined || value === '') {
      return '--';
    }
    // 如果已经是数字类型
    if (typeof value === 'number') {
      // 检查是否为有效数字（排除 NaN、Infinity 等）
      if (isFinite(value)) {
        return Number(value.toFixed(2));
      }
      return value;
    }
    // 如果是字符串，尝试转换为数字
    if (typeof value === 'string') {
      // 去除首尾空格
      const trimmedValue = value.trim();
      // 空字符串直接返回
      if (trimmedValue === '') {
        return value;
      }
      // 尝试转换为数字
      const numValue = Number(trimmedValue);
      // 检查转换结果是否为有效数字
      if (!isNaN(numValue) && isFinite(numValue)) {
        return Number(numValue.toFixed(2));
      }
    }
    // 如果不是数字或无法转换，返回原值
    return value;
  } catch {
    // 发生任何错误时，返回原值
    return value;
  }
};
