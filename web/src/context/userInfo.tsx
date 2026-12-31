import useLatestRef from '@/hooks/useLatestRef';
import React, { createContext, useCallback, useContext, useEffect, useRef, useState } from 'react';
import useApiClient from '@/utils/request';
import { Group, UserInfoContextType } from '@/types/index'
import { convertTreeDataToGroupOptions } from '@/utils/index'
import Cookies from 'js-cookie';
import { useSession } from 'next-auth/react';
import { usePathname } from 'next/navigation';
import { useAuth } from '@/context/auth';
import {
  clearUserTeamPreference,
  CURRENT_TEAM_COOKIE,
  CURRENT_TEAM_OWNER_COOKIE,
  persistUserTeamPreference,
  resolveInitialGroup,
} from '@/utils/userTeamPreference';
import { hasModulePrivilege } from '@/utils/moduleAccess';
import { bindConsoleActivity, createConsoleIdleClock } from '@/utils/consoleIdleClock';
import { useConsoleLayout } from '@/console-layout';
import {
  CONSOLE_CHROME_LAYOUT_STORAGE_KEY,
  persistConsoleChromeLayout,
  readStoredConsoleChromeLayoutOwner,
  resolveLoginConsoleChromeLayout,
} from '@/console-layout/storage';

const INCLUDE_CHILDREN_COOKIE = 'include_children';
const STABLE_SCOPE_KEY = 'stable';

export const UserInfoContext = createContext<UserInfoContextType | undefined>(undefined);

// Filter out groups with name "OpsPilotGuest" (recursive processing for tree structure)
const flattenSubGroups = (nodes: Group[] = []): Group[] => {
  const flat: Group[] = [];
  const walk = (list: Group[]) => {
    list.forEach((node) => {
      flat.push(node);
      if (node.subGroups?.length) {
        walk(node.subGroups);
      }
    });
  };
  walk(nodes);
  return flat;
};

const filterOpsPilotGuest = (groups: Group[]): Group[] => {
  return groups
    .filter(group => group.name !== 'OpsPilotGuest')
    .map(group => ({
      ...group,
      subGroups: group.subGroups ? filterOpsPilotGuest(group.subGroups) : undefined,
    }));
};

const readIdleDeadline = (value: unknown) => (
  typeof value === 'number' && Number.isFinite(value) ? value : null
);

export const UserInfoProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { get, post } = useApiClient();
  const { setLayout } = useConsoleLayout();
  const setLayoutRef = useLatestRef(setLayout);
  const pathname = usePathname();
  const { data: session, status } = useSession();
  const { isCheckingAuth, token } = useAuth();
  const pathnameRef = useLatestRef(pathname);
  const sessionUser = session?.user as any;
  const sessionUserIdentity = status === 'authenticated' && sessionUser?.id
    ? String(sessionUser.id)
    : '';
  const sessionUsername = sessionUser?.username;
  const [selectedGroup, setSelectedGroupState] = useState<Group | null>(null);
  const [userId, setUserId] = useState<string>('');
  const [username, setUsername] = useState<string>('');
  const [displayName, setDisplayName] = useState<string>('');
  // login_info 返回前保持 loading，且不把用户当成首次登录。
  // 若 isFirstLogin 默认 true、loading 默认 false，控制台首页会在 useEffect
  // 拉完 /core/api/login_info/ 之前画出「初始化用户配置」弹窗。
  const [loading, setLoading] = useState<boolean>(true);
  const [roles, setRoles] = useState<string[]>([]);
  const [groups, setGroups] = useState<Group[]>([]);
  const [flatGroups, setFlatGroups] = useState<Group[]>([]);
  const [groupTree, setGroupTree] = useState<Group[]>([]);
  const [moduleGroupTree, setModuleGroupTree] = useState<Group[]>([]);
  const [isSuperUser, setIsSuperUser] = useState<boolean>(true);
  const [isFirstLogin, setIsFirstLogin] = useState<boolean>(false);
  const [loadedSessionIdentity, setLoadedSessionIdentity] = useState<string>('');
  const [idleDeadline, setIdleDeadline] = useState<number | null>(null);
  const [includeChildren, setIncludeChildrenState] = useState(false);
  const [scopeKey, setScopeKey] = useState(STABLE_SCOPE_KEY);
  const requestVersionRef = useRef(0);
  const scopeKeyRef = useRef(STABLE_SCOPE_KEY);
  const pendingScopeKeyRef = useRef<string | null>(null);
  const pathRef = useRef(pathname);
  const activeSessionIdentityRef = useLatestRef(sessionUserIdentity);
  const layoutRestoredIdentityRef = useRef('');

  const fetchLoginInfo = useCallback(async (expectedSessionIdentity: string) => {
    const requestVersion = ++requestVersionRef.current;
    setLoading(true);
    try {
      const data = await get('/core/api/login_info/');
      if (
        requestVersion !== requestVersionRef.current
        || activeSessionIdentityRef.current !== expectedSessionIdentity
      ) {
        return;
      }
      if (!data) {
        console.error('Failed to fetch login info: No data received');
        return;
      }

      const { group_list: groupList, group_tree: groupTreeData, module_group_tree: moduleGroupTreeData, roles, is_superuser, is_auditor, is_first_login, user_id, display_name, username } = data;
      const currentUserId = String(user_id || expectedSessionIdentity);
      setGroups(groupList || []);
      const shouldSkipFilter = username === 'kayla';
      const unrestricted = !!is_superuser || !!is_auditor;
      setGroupTree(unrestricted || shouldSkipFilter ? (groupTreeData || []) : filterOpsPilotGuest(groupTreeData || []));
      setModuleGroupTree(moduleGroupTreeData || []);
      setRoles(roles || []);
      setIsSuperUser(!!is_superuser);
      setIsFirstLogin(!!is_first_login);
      setUserId(currentUserId);
      setUsername(username || sessionUsername || 'admin');
      setDisplayName(display_name || sessionUsername || 'User');
      setIdleDeadline(readIdleDeadline(data.idle_deadline));

      if (layoutRestoredIdentityRef.current !== expectedSessionIdentity) {
        let localLayout: string | null = null;
        try {
          localLayout = window.localStorage.getItem(CONSOLE_CHROME_LAYOUT_STORAGE_KEY);
        } catch {
          localLayout = null;
        }
        const nextLayout = resolveLoginConsoleChromeLayout({
          localLayout,
          localOwnerId: readStoredConsoleChromeLayoutOwner(),
          currentUserId,
          savedLayout: data.console_layout,
        });
        setLayoutRef.current(nextLayout);
        persistConsoleChromeLayout(nextLayout, currentUserId);
        layoutRestoredIdentityRef.current = expectedSessionIdentity;
      }

      if (groupList?.length) {
        const flattenedGroups = convertTreeDataToGroupOptions(groupList);
        setFlatGroups(flattenedGroups);

        const filteredGroups = unrestricted || shouldSkipFilter
          ? [...flattenedGroups]
          : flattenedGroups.filter((group: Group) => group.name !== 'OpsPilotGuest');
        const selectableGroups = [...flattenedGroups];
        const seenGroupIds = new Set(flattenedGroups.map((group) => String(group.id)));
        if (hasModulePrivilege(roles, pathnameRef.current)) {
          flattenSubGroups(moduleGroupTreeData || []).forEach((group) => {
            const id = String(group.id);
            if (seenGroupIds.has(id)) return;
            seenGroupIds.add(id);
            selectableGroups.push(group);
          });
        }
        const initialGroup = resolveInitialGroup({
          groups: selectableGroups,
          defaultGroup: filteredGroups[0],
          rememberedGroupId: Cookies.get(CURRENT_TEAM_COOKIE),
          rememberedOwnerId: Cookies.get(CURRENT_TEAM_OWNER_COOKIE),
          currentUserId,
          savedGroupId: data.active_group_id == null ? undefined : String(data.active_group_id),
        });

        if (initialGroup) {
          setSelectedGroupState(initialGroup);
          persistUserTeamPreference(initialGroup.id, currentUserId);
        } else {
          setSelectedGroupState(null);
          clearUserTeamPreference();
        }
      } else {
        setFlatGroups([]);
        setSelectedGroupState(null);
        clearUserTeamPreference();
      }
    } catch (err) {
      console.error('Failed to fetch login_info:', err);
    } finally {
      if (
        requestVersion === requestVersionRef.current
        && activeSessionIdentityRef.current === expectedSessionIdentity
      ) {
        setLoadedSessionIdentity(expectedSessionIdentity);
        setLoading(false);
      }
    }
  }, [get, sessionUsername, setLayoutRef]);

  useEffect(() => {
    setIncludeChildrenState(Cookies.get(INCLUDE_CHILDREN_COOKIE) === '1');
  }, []);

  useEffect(() => {
    // 如果还在检查认证状态，不要进行API调用
    if (isCheckingAuth) {
      return;
    }

    if (status === 'authenticated' && sessionUserIdentity) {
      setSelectedGroupState(null);
      setGroups([]);
      setFlatGroups([]);
      setGroupTree([]);
      setModuleGroupTree([]);
      setRoles([]);
      setUserId('');
      setUsername('');
      setDisplayName('');
      setLoadedSessionIdentity('');
      setIdleDeadline(null);
      void fetchLoginInfo(sessionUserIdentity);
      return;
    }

    requestVersionRef.current += 1;
    setSelectedGroupState(null);
    setLoadedSessionIdentity('');
    setIdleDeadline(null);
    setLoading(status === 'loading');
  }, [fetchLoginInfo, isCheckingAuth, sessionUserIdentity, status]);

  // 同一用户重新登录不改变 sessionUserIdentity。凭证换了必须重开已经停止的空闲时钟。
  useEffect(() => {
    if (!sessionUserIdentity || idleDeadline == null || !post) {
      return;
    }
    const clock = createConsoleIdleClock({
      now: () => Date.now(),
      schedule: (delayMs, run) => {
        const timer = window.setTimeout(run, delayMs);
        return () => window.clearTimeout(timer);
      },
      sendHeartbeat: async () => {
        const data = await post('/core/api/login_session_heartbeat/', {});
        return readIdleDeadline(data?.idle_deadline);
      },
      readDeadline: async () => {
        const data = await get('/core/api/login_info/');
        return readIdleDeadline(data?.idle_deadline);
      },
      listenWake: (wake) => {
        const onVisible = () => {
          if (document.visibilityState === 'visible') {
            wake();
          }
        };
        document.addEventListener('visibilitychange', onVisible);
        return () => document.removeEventListener('visibilitychange', onVisible);
      },
    });
    clock.start(idleDeadline);
    const unbind = bindConsoleActivity(() => clock.noteActivity());
    return () => {
      unbind();
      clock.stop();
    };
  }, [get, idleDeadline, post, sessionUserIdentity, token]);

  const setSelectedGroup = (group: Group) => {
    setSelectedGroupState(group);
    persistUserTeamPreference(group.id, userId || sessionUserIdentity);
  };

  const setIncludeChildren = useCallback((checked: boolean) => {
    setIncludeChildrenState(checked);
    Cookies.set(INCLUDE_CHILDREN_COOKIE, checked ? '1' : '0', { expires: 365 });
  }, []);

  if (pathRef.current !== pathname) {
    pathRef.current = pathname;
    const pendingScopeKey = pendingScopeKeyRef.current;
    if (pendingScopeKey) {
      pendingScopeKeyRef.current = null;
      scopeKeyRef.current = pendingScopeKey;
      setScopeKey(pendingScopeKey);
    }
  }

  const beginOrgSwitch = useCallback((nextScopeKey: string, deferKey = false) => {
    if (scopeKeyRef.current === nextScopeKey && !pendingScopeKeyRef.current) {
      return;
    }
    scopeKeyRef.current = nextScopeKey;
    if (deferKey) {
      pendingScopeKeyRef.current = nextScopeKey;
    } else {
      pendingScopeKeyRef.current = null;
      setScopeKey(nextScopeKey);
    }
  }, []);

  const refreshUserInfo = async () => {
    if (sessionUserIdentity) {
      await fetchLoginInfo(sessionUserIdentity);
    }
  };

  const hasCurrentSessionData = Boolean(
    sessionUserIdentity && loadedSessionIdentity === sessionUserIdentity,
  );
  const isSessionIdentityChanging = Boolean(
    status === 'authenticated' && sessionUserIdentity && !hasCurrentSessionData,
  );

  return (
    <UserInfoContext.Provider value={{ loading: loading || isSessionIdentityChanging, roles, groups, groupTree, moduleGroupTree, selectedGroup: hasCurrentSessionData ? selectedGroup : null, flatGroups, isSuperUser, isFirstLogin, userId, username, displayName, setSelectedGroup, refreshUserInfo, includeChildren, setIncludeChildren, scopeKey, beginOrgSwitch }}>
      {children}
    </UserInfoContext.Provider>
  );
};

export const useUserInfoContext = () => {
  const context = useContext(UserInfoContext);
  if (!context) {
    throw new Error('useUserInfoContext must be used within a UserInfoProvider');
  }
  return context;
};
