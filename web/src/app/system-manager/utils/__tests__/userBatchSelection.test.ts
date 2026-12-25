import { describe, expect, it } from 'vitest';
import { rememberSelectedUsers, selectedUsersFromKeys } from '../userBatchSelection';

interface Row {
  key: string;
  sync_source: number | null;
}

describe('userBatchSelection', () => {
  it('keeps users selected on earlier pages when the current page changes', () => {
    const pageOne: Row[] = [
      { key: '1', sync_source: null },
      { key: '2', sync_source: 9 },
    ];
    const pageTwo: Row[] = [
      { key: '21', sync_source: null },
    ];

    const afterPageOne = rememberSelectedUsers(new Map(), ['1', '2'], pageOne);
    const afterPageTwo = rememberSelectedUsers(afterPageOne, ['1', '2', '21'], pageTwo);

    expect(selectedUsersFromKeys(afterPageTwo, ['1', '2', '21']).map((user) => user.key)).toEqual(['1', '2', '21']);
    expect(afterPageTwo.get('2')?.sync_source).toBe(9);
  });

  it('drops users that are no longer selected', () => {
    const pageOne: Row[] = [{ key: '1', sync_source: null }];
    const selected = rememberSelectedUsers(new Map(), ['1'], pageOne);
    const next = rememberSelectedUsers(selected, [], pageOne);
    expect(selectedUsersFromKeys(next, [])).toEqual([]);
  });
});
