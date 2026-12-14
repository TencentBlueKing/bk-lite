export interface UserAvatarTone {
  lightBg: string;
  lightText: string;
  darkBg: string;
  darkText: string;
}

// 浅底 + 同色相深字，比第一版浅灰底再显一点色相。暗色用同色相深底浅字。
export const USER_AVATAR_TONES: readonly UserAvatarTone[] = [
  { lightBg: '#D9E6FC', lightText: '#3E68C8', darkBg: '#243450', darkText: '#C5D6F8' },
  { lightBg: '#D5EFE4', lightText: '#2E8A6C', darkBg: '#1E342C', darkText: '#C6EBD9' },
  { lightBg: '#E6DCF8', lightText: '#7A52B8', darkBg: '#2E2640', darkText: '#E0D0F6' },
  { lightBg: '#F8E3CC', lightText: '#C47E2A', darkBg: '#3A2C1C', darkText: '#F8DDB8' },
  { lightBg: '#D3EEF3', lightText: '#2E8498', darkBg: '#1C3238', darkText: '#C6E8F0' },
  { lightBg: '#F6DCE6', lightText: '#C45C84', darkBg: '#3A2430', darkText: '#F8D0E0' },
];

export const userAvatarToneIndex = (key: string): number => {
  let hash = 2166136261;
  for (let index = 0; index < key.length; index += 1) {
    hash ^= key.charCodeAt(index);
    hash = Math.imul(hash, 16777619);
  }
  return (hash >>> 0) % USER_AVATAR_TONES.length;
};

export const userAvatarTone = (key: string): UserAvatarTone =>
  USER_AVATAR_TONES[userAvatarToneIndex(key)];

export const userAvatarInitial = (name: string): string => {
  const trimmed = name.trim();
  if (!trimmed) return '';
  return trimmed.slice(0, 1).toUpperCase();
};

export const userAvatarToneKey = (
  userId: string | number | undefined,
  userName: string,
): string => {
  if (userId !== undefined && userId !== null && String(userId) !== '') {
    return String(userId);
  }
  return userName;
};
