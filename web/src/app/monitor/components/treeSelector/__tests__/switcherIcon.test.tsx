import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import TreeSelector from '../index';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('../index.module.scss', () => ({
  default: {
    treeWrap: 'treeWrap',
    flatList: 'flatList',
    node: 'node',
    icon: 'icon',
    label: 'label',
    ellipsis: 'ellipsis',
    count: 'count',
  },
}));

const treeData = [
  {
    title: '网络',
    key: 'web',
    children: [
      { title: 'Ping', key: '22', children: [] },
      { title: 'TCP', key: '35', children: [] },
    ],
  },
];

afterEach(() => {
  cleanup();
});

describe('监控对象树展开图标', () => {
  it('使用三角箭头展开收起，不再显示加减方框', async () => {
    const user = userEvent.setup();
    render(<TreeSelector data={treeData} />);

    expect(await screen.findByText('Ping')).toBeTruthy();
    expect(document.querySelector('[data-icon="caret-down"]')).toBeTruthy();
    expect(document.querySelector('[data-icon="plus-square"]')).toBeNull();
    expect(document.querySelector('[data-icon="minus-square"]')).toBeNull();

    const switcher = document.querySelector('.ant-tree-switcher_open');
    expect(switcher).toBeTruthy();
    await user.click(switcher as Element);

    expect(document.querySelector('.ant-tree-switcher_close')).toBeTruthy();
    expect(document.querySelector('.ant-tree-switcher_open')).toBeNull();
  });

  it('一层列表不渲染展开箭头', async () => {
    render(
      <TreeSelector
        flat
        data={[
          { title: '操作系统（3）', key: 'os', children: [] },
          { title: '网络（3）', key: 'network', children: [] },
        ]}
      />,
    );

    expect(await screen.findByText('操作系统（3）')).toBeTruthy();
    expect(document.querySelector('.flatList')).toBeTruthy();
    expect(document.querySelector('[data-icon="caret-down"]')).toBeNull();
  });
});
