import { expect, it } from 'vitest';
import { filterVisibleMonitorObjects } from '../monitorVisibility';

it('隐藏标记会覆盖同 ID 的其他行并穿过逆序父链和环，不可达的环仍显示', () => {
  const rows = [
    { id: 3, parent: 2 }, { id: 2, parent: 1 }, { id: 1, parent: 2 },
    { id: 4, parent: 5 }, { id: 5, parent: 4 },
    { id: 1, is_visible: false }, { id: 4, parent: 8 },
  ];
  const visible = filterVisibleMonitorObjects(rows);
  expect(visible).toEqual([rows[3], rows[4], rows[6]]);
  expect(visible[0]).toBe(rows[3]);
});

it('深层逆序派生不依赖调用栈，保留原始父子关系', () => {
  const rows = Array.from({ length: 12000 }, (_, i) =>
    ({ id: i, parent: i - 1, is_visible: i > 0 })).reverse();
  expect(filterVisibleMonitorObjects(rows)).toEqual([]);
  expect(rows[0]).toEqual({ id: 11999, parent: 11998, is_visible: true });
});
