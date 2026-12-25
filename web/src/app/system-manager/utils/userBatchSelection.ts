import type { Key } from 'react';

export function rememberSelectedUsers<T extends { key: Key }>(
  previous: Map<string, T>,
  selectedKeys: Key[],
  currentPageUsers: T[],
): Map<string, T> {
  const next = new Map<string, T>();
  const pageMap = new Map(currentPageUsers.map((user) => [String(user.key), user]));
  for (const key of selectedKeys) {
    const id = String(key);
    const user = pageMap.get(id) || previous.get(id);
    if (user) {
      next.set(id, user);
    }
  }
  return next;
}

export function selectedUsersFromKeys<T>(
  selectedUsers: Map<string, T>,
  selectedKeys: Key[],
): T[] {
  return selectedKeys
    .map((key) => selectedUsers.get(String(key)))
    .filter((user): user is T => Boolean(user));
}

export interface SelectedUserPreview {
  key: string;
  username: string;
  displayName: string;
}

export function previewSelectedUsers(
  userIds: Key[],
  selectedUsers: Array<{
    key: Key;
    username?: string;
    display_name?: string;
    name?: string;
  }>,
): SelectedUserPreview[] {
  const byKey = new Map(selectedUsers.map((user) => [String(user.key), user]));
  return userIds.map((id) => {
    const key = String(id);
    const user = byKey.get(key);
    const username = user?.username || key;
    const displayName = user?.display_name || user?.name || '';
    return { key, username, displayName };
  });
}
