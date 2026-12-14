import { describe, expect, it } from 'vitest';

import {
  getInstanceSelectLabel,
  getInstanceSelectTooltip,
  matchInstanceBatchFilter,
  matchInstanceSelectOption,
  mergeInstanceSelection,
  removeInstanceSelection,
} from '../searchQueryLogic';

const pod = {
  instance_id: 'inst-9001',
  instance_name: 'coredns-7db6d8ff4-abcde',
  instance_id_values: ['cluster-1', 'checkout-app', 'coredns-7db6d8ff4-abcde'],
};

describe('实例悬停', () => {
  it('展示名称和拆开的身份段，不展示元组字符串', () => {
    expect(
      getInstanceSelectTooltip({
        instance_id: "('MTVmOTFiYTM5ODZk',)",
        instance_name: '10.10.41.149',
        instance_id_values: ['MTVmOTFiYTM5ODZk'],
      })
    ).toBe('10.10.41.149\nMTVmOTFiYTM5ODZk');
    expect(
      getInstanceSelectTooltip({
        instance_id: "('bk-lite-737-cluster', 'orders-7f9')",
        instance_name: 'orders-7f9',
        instance_id_values: ['bk-lite-737-cluster', 'orders-7f9'],
      })
    ).toBe('bk-lite-737-cluster / orders-7f9');
    expect(
      getInstanceSelectTooltip({
        instance_id: "('af28df4ad8ef4fdea63abfa5bab49f54', 'coredns-7db6d8ff4-abcde')",
        instance_name: "('af28df4ad8ef4fdea63abfa5bab49f54', 'coredns-7db6d8ff4-abcde')",
        instance_id_values: [
          'af28df4ad8ef4fdea63abfa5bab49f54',
          'coredns-7db6d8ff4-abcde',
        ],
      })
    ).toBe('af28df4ad8ef4fdea63abfa5bab49f54 / coredns-7db6d8ff4-abcde');
  });
});

describe('批量选择筛选已加载实例', () => {
  it('命中身份路径中的应用名、Pod 名和实例 id，不命中无关词', () => {
    expect(
      matchInstanceSelectOption('checkout-app', {
        label: getInstanceSelectLabel(pod),
        title: getInstanceSelectTooltip(pod),
        value: pod.instance_id,
      })
    ).toBe(true);

    expect(matchInstanceBatchFilter('checkout-app', pod)).toBe(true);
    expect(matchInstanceBatchFilter('coredns-7db6d8ff4-abcde', pod)).toBe(true);
    expect(matchInstanceBatchFilter('inst-9001', pod)).toBe(true);
    expect(matchInstanceBatchFilter('redis', pod)).toBe(false);
  });
});

describe('批量选择草稿', () => {
  it('并入保持已有顺序，新 id 按命中顺序追加，并保留未命中', () => {
    expect(
      mergeInstanceSelection(
        ['kept', 'already'],
        ['miss-1', 'already', 'miss-2', 'miss-1']
      )
    ).toEqual(['kept', 'already', 'miss-1', 'miss-2']);
  });

  it('去掉只删除命中', () => {
    expect(
      removeInstanceSelection(
        ['kept', 'hit-a', 'hit-b'],
        ['hit-b', 'absent', 'hit-a']
      )
    ).toEqual(['kept']);
  });
});
