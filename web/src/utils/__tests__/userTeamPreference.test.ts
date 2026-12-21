import { describe, expect, it } from 'vitest';

import { resolveInitialGroup } from '@/utils/userTeamPreference';

const groups = [
  { id: '9', name: '广东分公司' },
  { id: '10', name: '深圳分公司' },
];

describe('resolveInitialGroup', () => {
  it('keeps the open session when another device saved a different org', () => {
    const selected = resolveInitialGroup({
      groups,
      defaultGroup: groups[0],
      rememberedGroupId: '9',
      rememberedOwnerId: 'admin',
      currentUserId: 'admin',
      savedGroupId: '10',
    });

    expect(selected?.id).toBe('9');
  });

  it('restores the saved org when this browser has no usable session', () => {
    const selected = resolveInitialGroup({
      groups,
      defaultGroup: groups[0],
      rememberedOwnerId: 'someone-else',
      rememberedGroupId: '9',
      currentUserId: 'admin',
      savedGroupId: '10',
    });

    expect(selected?.id).toBe('10');
  });

  it('uses the first selectable org without discarding a saved org that is unavailable now', () => {
    const selected = resolveInitialGroup({
      groups,
      defaultGroup: groups[0],
      currentUserId: 'admin',
      savedGroupId: 'missing',
    });

    expect(selected?.id).toBe('9');
  });
});
