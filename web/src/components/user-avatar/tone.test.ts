import { describe, expect, it } from 'vitest';
import {
  USER_AVATAR_TONES,
  userAvatarInitial,
  userAvatarToneIndex,
  userAvatarToneKey,
} from './tone';

describe('user avatar tone', () => {
  it('keeps the same user id on one tone', () => {
    expect(userAvatarToneIndex('42')).toBe(userAvatarToneIndex('42'));
    expect(userAvatarToneKey(42, '陈永(chenyong)')).toBe('42');
    expect(userAvatarToneIndex(userAvatarToneKey(42, '陈永(chenyong)'))).toBe(
      userAvatarToneIndex('42'),
    );
  });

  it('does not change when the display name changes but the id stays', () => {
    const byId = userAvatarToneIndex(userAvatarToneKey('42', '陈永'));
    const renamed = userAvatarToneIndex(userAvatarToneKey('42', '陈永(chenyong)'));
    expect(renamed).toBe(byId);
  });

  it('falls back to the name when there is no id', () => {
    expect(userAvatarToneKey(undefined, 'admin')).toBe('admin');
    expect(userAvatarToneIndex('admin')).toBe(userAvatarToneIndex('admin'));
  });

  it('stays inside the pastel set', () => {
    expect(userAvatarToneIndex('admin')).toBeGreaterThanOrEqual(0);
    expect(userAvatarToneIndex('admin')).toBeLessThan(USER_AVATAR_TONES.length);
  });

  it('uses the first character and uppercases latin letters', () => {
    expect(userAvatarInitial('admin')).toBe('A');
    expect(userAvatarInitial(' 张三')).toBe('张');
    expect(userAvatarInitial('')).toBe('');
  });
});
