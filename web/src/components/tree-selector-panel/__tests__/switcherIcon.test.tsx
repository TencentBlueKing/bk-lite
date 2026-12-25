import React from 'react';
import { cleanup, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, describe, expect, it, vi } from 'vitest';

import TreeSelectorPanel from '../index';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

vi.mock('../index.module.scss', () => ({
  default: {
    panel: 'panel',
    treeWrap: 'treeWrap',
    node: 'node',
    icon: 'icon',
    iconImage: 'iconImage',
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

describe('树选择面板展开图标', () => {
  it('使用三角箭头展开收起，不再显示加减方框', async () => {
    const user = userEvent.setup();
    render(<TreeSelectorPanel data={treeData} />);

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
});
