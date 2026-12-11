export interface UserDisplayItem {
  id: string | number;
  username: string;
  display_name?: string;
  user_id?: string | number;
  avatar_url?: string;
}

export const formatUserName = (user: UserDisplayItem): string => {
  const username = user.username || String(user.id);
  const displayName = user.display_name?.trim();
  return displayName ? `${displayName}(${username})` : username;
};

export const findUserDisplay = (
  identifier: unknown,
  userList: UserDisplayItem[],
): UserDisplayItem | undefined => {
  if (identifier === null || identifier === undefined || identifier === '') {
    return undefined;
  }
  const userIdentifier = String(identifier);
  return userList.find(
    (item) =>
      String(item.id) === userIdentifier ||
      item.username === userIdentifier ||
      (item.user_id !== undefined &&
        item.user_id !== null &&
        String(item.user_id) === userIdentifier),
  );
};

export const formatUserDisplayName = (
  identifier: unknown,
  userList: UserDisplayItem[]
): string => {
  if (identifier === null || identifier === undefined || identifier === '') {
    return '--';
  }

  const user = findUserDisplay(identifier, userList);
  if (!user) return String(identifier);
  return formatUserName(user);
};

export const userAvatarIdentity = (
  identifier: unknown,
  userList: UserDisplayItem[],
): { userId?: string | number; userName: string; avatarUrl?: string } => {
  if (identifier === null || identifier === undefined || identifier === '') {
    return { userName: '' };
  }
  const user = findUserDisplay(identifier, userList);
  if (!user) {
    return { userId: String(identifier), userName: String(identifier) };
  }
  const avatarUrl = user.avatar_url?.trim();
  return {
    userId: user.id,
    userName: formatUserName(user),
    avatarUrl: avatarUrl || undefined,
  };
};
