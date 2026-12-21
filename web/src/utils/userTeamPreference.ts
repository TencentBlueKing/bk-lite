import Cookies from 'js-cookie';

import type { Group } from '@/types/index';

export const CURRENT_TEAM_COOKIE = 'current_team';
export const CURRENT_TEAM_OWNER_COOKIE = 'current_team_owner';

interface ResolveInitialGroupParams {
  groups: Group[];
  defaultGroup?: Group;
  rememberedGroupId?: string;
  rememberedOwnerId?: string;
  currentUserId: string;
  savedGroupId?: string;
}

const groupById = (groups: Group[], groupId?: string) => {
  if (!groupId) return undefined;
  return groups.find(group => String(group.id) === String(groupId));
};

export const resolveInitialGroup = ({
  groups,
  defaultGroup,
  rememberedGroupId,
  rememberedOwnerId,
  currentUserId,
  savedGroupId,
}: ResolveInitialGroupParams): Group | undefined => {
  if (rememberedOwnerId === currentUserId) {
    const remembered = groupById(groups, rememberedGroupId);
    if (remembered) return remembered;
  }

  return groupById(groups, savedGroupId) || defaultGroup;
};

export const persistUserTeamPreference = (groupId: string, userId: string) => {
  Cookies.set(CURRENT_TEAM_COOKIE, String(groupId));
  Cookies.set(CURRENT_TEAM_OWNER_COOKIE, String(userId));
};

export const clearUserTeamPreference = () => {
  Cookies.remove(CURRENT_TEAM_COOKIE);
  Cookies.remove(CURRENT_TEAM_OWNER_COOKIE);
};
