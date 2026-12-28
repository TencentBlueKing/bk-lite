import { describe, expect, it } from 'vitest';
import { shouldBlockBatchDelete } from '../userDeleteGuards';
import { rememberSelectedUsers, selectedUsersFromKeys } from '../userBatchSelection';

describe('cross-page batch delete guard', () => {
  it('blocks delete when a synced user was selected on another page', () => {
    const pageOne = [{ key: '1', sync_source: 3 }];
    const pageTwo = [{ key: '21', sync_source: null }];
    const selected = rememberSelectedUsers(
      rememberSelectedUsers(new Map(), ['1'], pageOne),
      ['1', '21'],
      pageTwo,
    );

    expect(shouldBlockBatchDelete(selectedUsersFromKeys(selected, ['1', '21']))).toBe(true);
  });
});
