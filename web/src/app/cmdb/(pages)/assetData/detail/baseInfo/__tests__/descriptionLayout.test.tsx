import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { Descriptions } from 'antd';
import { render } from '@testing-library/react';
import { describe, expect, it } from 'vitest';
import {
  TABLE_DESCRIPTION_CLASS,
  layoutDescriptionItems,
} from '../descriptionLayout';

const installMatchMedia = () => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
};

describe('layoutDescriptionItems', () => {
  it('前面只剩半行时，表格字段换到下一整行', () => {
    installMatchMedia();
    const source = [
      { key: 'u', attr_type: 'int', label: '占用U数', children: '--' },
      { key: 'sn', attr_type: 'table', label: 'SN', children: 'table-body' },
    ];

    const items = layoutDescriptionItems(source);

    expect(source[0].span).toBeUndefined();
    expect(items.map((item) => [item.key, item.span])).toEqual([
      ['u', 2],
      ['sn', 2],
    ]);
    expect(items[1].className).toContain(TABLE_DESCRIPTION_CLASS);

    const { container } = render(
      <Descriptions bordered column={2} items={items} />,
    );
    const rows = [...container.querySelectorAll('tbody tr')];

    expect(rows).toHaveLength(2);
    expect(rows[0].textContent).toContain('占用U数');
    expect(rows[0].textContent).not.toContain('SN');
    expect(rows[1].textContent).toContain('SN');
    expect(rows[1].textContent).toContain('table-body');
    expect(rows[1].querySelector('td')?.getAttribute('colspan')).toBe('3');
    expect(rows[1].querySelector('td')?.className).toContain(TABLE_DESCRIPTION_CLASS);
  });

  it('上一行已经排满时，不拉宽前一个字段', () => {
    const items = layoutDescriptionItems([
      { key: 'a', attr_type: 'str', label: 'A', children: 'a' },
      { key: 'b', attr_type: 'str', label: 'B', children: 'b' },
      { key: 'sn', attr_type: 'table', label: 'SN', children: 't' },
    ]);

    expect(items.map((item) => item.span)).toEqual([1, 1, 2]);
  });

  it('连续表格字段各自占一行', () => {
    const items = layoutDescriptionItems([
      { key: 'a', attr_type: 'str' },
      { key: 't1', attr_type: 'table' },
      { key: 't2', attr_type: 'table' },
      { key: 'b', attr_type: 'str' },
    ]);

    expect(items.map((item) => [item.key, item.span])).toEqual([
      ['a', 2],
      ['t1', 2],
      ['t2', 2],
      ['b', 1],
    ]);
  });
});
