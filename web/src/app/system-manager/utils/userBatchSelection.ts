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
