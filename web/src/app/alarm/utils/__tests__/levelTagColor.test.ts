import {
  levelIconStyle,
  levelTagColorVars,
  normalizeLevelColor,
} from '../levelTagColor';

describe('告警级别标签配色', () => {
  it('配置色原样作为前景，背景为 20% 透明度', () => {
    expect(normalizeLevelColor('#F43B2C')).toBe('#f43b2c');
    expect(levelTagColorVars('#FFAD42')).toEqual({
      color: '#ffad42',
      foreground: '#ffad42',
      background: 'color-mix(in srgb, #ffad42 20%, transparent)',
    });
    expect(levelTagColorVars('#D97007').foreground).toBe('#d97007');
  });

  it('短 hex 展开后与长 hex 规则一致', () => {
    const expanded = levelTagColorVars('#f43');
    expect(expanded.foreground).toBe('#ff4433');
    expect(expanded.background).toBe('color-mix(in srgb, #ff4433 20%, transparent)');
  });

  it('非 hex 配置值原样使用', () => {
    expect(levelTagColorVars('var(--color-warning)')).toEqual({
      color: 'var(--color-warning)',
      foreground: 'var(--color-warning)',
      background: 'color-mix(in srgb, var(--color-warning) 20%, transparent)',
    });
  });

  it('内置图标跟随配置色，上传图标不套 color', () => {
    expect(levelIconStyle('gantanhao1', '#FFAD42')).toEqual({ color: '#ffad42' });
    expect(levelIconStyle('data:image/png;base64,abc', '#FFAD42')).toBeUndefined();
    expect(levelIconStyle('', '#FFAD42')).toBeUndefined();
  });
});