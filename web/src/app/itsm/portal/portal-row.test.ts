import { expect, it } from 'vitest';
import { alignPortalRow } from './portal-row';

it('短内容按本行最高卡片对齐，不因此进入内部滚动', () => {
  expect(alignPortalRow([160, 240], 380)).toEqual([
    { height: 240, scroll: false },
    { height: 240, scroll: false },
  ]);
});

it('超过上限时整行停在上限，只有超高的卡片内部滚动', () => {
  expect(alignPortalRow([120, 560], 380)).toEqual([
    { height: 380, scroll: false },
    { height: 380, scroll: true },
  ]);
});
