import type { CSSProperties } from 'react';

const HEX_COLOR = /^#?([0-9a-f]{3}|[0-9a-f]{6})$/i;

const expandHex = (color: string): string | null => {
  const match = color.trim().match(HEX_COLOR);
  if (!match) return null;
  const body = match[1].length === 3
    ? match[1].split('').map((char) => char + char).join('')
    : match[1];
  return `#${body.toLowerCase()}`;
};

/** 配置色归一化：合法 hex 转小写 6 位，其余原样返回。 */
export const normalizeLevelColor = (color?: string): string => {
  const raw = (color || '').trim();
  if (!raw) return 'var(--color-text-3)';
  return expandHex(raw) ?? raw;
};

/** 标签前景为配置色，背景为配置色 20% 透明度，无按色相/明度的例外。 */
export const levelTagColorVars = (color?: string) => {
  const foreground = normalizeLevelColor(color);
  const hex = expandHex(foreground);
  const background = hex
    ? `color-mix(in srgb, ${hex} 20%, transparent)`
    : `color-mix(in srgb, ${foreground} 20%, transparent)`;
  return { color: foreground, foreground, background };
};

/** 内置单色图标用配置色；自定义 data URL 图标不传 color，保留原图。 */
export const levelIconStyle = (
  icon: string | undefined,
  color?: string,
): CSSProperties | undefined => {
  if (!icon || icon.startsWith('data:image/')) return undefined;
  return { color: normalizeLevelColor(color) };
};