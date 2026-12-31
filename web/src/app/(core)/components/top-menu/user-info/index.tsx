import React, { useState, useCallback, useMemo, useEffect, useRef } from 'react';
import { createPortal } from 'react-dom';
import { Dropdown, Avatar, MenuProps, message, Checkbox, Tree } from 'antd';
import KeywordSearch from '@/components/keyword-search';
import type { DataNode } from 'antd/lib/tree';
import { usePathname, useRouter } from 'next/navigation';
import { useSession, signOut } from 'next-auth/react';
import { DownOutlined, RightOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import VersionModal from './versionModal';
import ThemeSwitcher from './themeSwitcher';
import LayoutSwitcher, { LayoutSwitcherPanel, getLayoutPanelPosition } from './layoutSwitcher';
import {
  HomepageSwitcherPanel,
  HomepageSwitcherRow,
  useHomepageMenu,
} from './homepageSwitcher';
import { useUserInfoContext } from '@/context/userInfo';
import { clearAuthToken } from '@/utils/crossDomainAuth';
import type { Group } from '@/types/index';
import { moduleRootPath } from '@/app/(core)/orgScopeRefresh';
import UserInformation from './userInformation'
import { clearUserTeamPreference } from '@/utils/userTeamPreference';
import { clearConsoleChromeLayoutSession } from '@/console-layout/storage';
import useApiClient from '@/utils/request';
import { containsAuthorizedGroup, hasModulePrivilege } from '@/utils/moduleAccess';
import { useOperableGroupTree } from '@/hooks/useOperableGroupTree';

const ORG_SWITCH_REJECTED = new Set(['group_not_selectable', 'invalid_group']);

const isOrgSwitchRejected = (error: unknown) => {
  if (!error || typeof error !== 'object') return false;
  const { status, message } = error as { status?: unknown; message?: unknown };
  return status === 400 && typeof message === 'string' && ORG_SWITCH_REJECTED.has(message);
};

const firstAuthorizedGroup = (nodes: Group[]): Group | null => {
  for (const node of nodes) {
    if (node.hasAuth) return node;
    const child = node.subGroups ? firstAuthorizedGroup(node.subGroups) : null;
    if (child) return child;
  }
  return null;
};

// 将 Group 转换为 Tree DataNode
const convertGroupsToTreeData = (groups: Group[], selectedGroupId: string | undefined): DataNode[] => {
  return groups.map(group => ({
    key: group.id,
    title: group.name,
    selectable: true,
    children: group.subGroups && group.subGroups.length > 0
      ? convertGroupsToTreeData(group.subGroups, selectedGroupId)
      : undefined,
  }));
};

const UserInfo: React.FC = () => {
  const { data: session } = useSession();
  const { t } = useTranslation();
  const pathname = usePathname();
  const router = useRouter();
  const {
    groups,
    groupTree,
    selectedGroup,
    setSelectedGroup,
    displayName,
    isSuperUser,
    roles,
    includeChildren,
    setIncludeChildren,
    beginOrgSwitch,
  } = useUserInfoContext();
  const modulePrivileged = hasModulePrivilege(roles, pathname);
  const orgPickerTree = useOperableGroupTree();
  const unrestrictedOrgPicker = isSuperUser || roles.includes('auditor') || modulePrivileged;
  const homepageMenu = useHomepageMenu(selectedGroup?.id);
  const { post } = useApiClient();

  const [versionVisible, setVersionVisible] = useState<boolean>(false);
  const [userInfoVisible, setUserInfoVisible] = useState<boolean>(false);
  const [dropdownVisible, setDropdownVisible] = useState<boolean>(false);
  const [groupPanelVisible, setGroupPanelVisible] = useState<boolean>(false);
  const [layoutPanelVisible, setLayoutPanelVisible] = useState<boolean>(false);
  const [layoutPanelPos, setLayoutPanelPos] = useState({ top: 50, right: 200 });
  const [homepagePanelVisible, setHomepagePanelVisible] = useState<boolean>(false);
  const [homepagePanelPos, setHomepagePanelPos] = useState({ top: 50, right: 200 });
  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [consoleVersion, setConsoleVersion] = useState<string>('--');
  const [searchValue, setSearchValue] = useState<string>('');
  const [appliedSearch, setAppliedSearch] = useState<string>('');
  const [userExpandedKeys, setUserExpandedKeys] = useState<string[]>([]);

  const username = displayName || (session?.user as any)?.username || 'Test';

  useEffect(() => {
    const locale = typeof window !== 'undefined' && localStorage.getItem('locale') === 'en' ? 'en' : 'zh';

    fetch(`/api/versions?locale=${locale}&clientId=ops-console`)
      .then((res) => res.json())
      .then((data) => {
        const latestVersion = data.versionFiles?.[0];
        if (latestVersion) {
          setConsoleVersion(latestVersion);
        }
      })
      .catch(() => {
        setConsoleVersion('--');
      });
  }, []);

  useEffect(() => {
    if (orgPickerTree.length > 0 && userExpandedKeys.length === 0) {
      const collectAllKeys = (groups: Group[]): string[] => {
        const keys: string[] = [];
        const collect = (grps: Group[]) => {
          grps.forEach(g => {
            keys.push(g.id);
            if (g.subGroups) collect(g.subGroups);
          });
        };
        collect(groups);
        return keys;
      };
      setUserExpandedKeys(collectAllKeys(orgPickerTree));
    }
  }, [orgPickerTree]);

  // 组面板引用，用于检测点击外部关闭
  const groupPanelRef = useRef<HTMLDivElement>(null);
  const groupMenuItemRef = useRef<HTMLDivElement>(null);
  const layoutPanelRef = useRef<HTMLDivElement>(null);
  const layoutMenuItemRef = useRef<HTMLDivElement>(null);
  const homepagePanelRef = useRef<HTMLDivElement>(null);
  const homepageMenuItemRef = useRef<HTMLDivElement>(null);

  // 搜索时自动展开所有节点（仅在从无搜索变为有搜索时触发）
  const prevSearchValueRef = useRef<string>('');
  useEffect(() => {
    // 只在从无搜索变为有搜索时展开
    if (appliedSearch && !prevSearchValueRef.current && orgPickerTree.length > 0) {
      const collectAllKeys = (groups: Group[]): string[] => {
        const keys: string[] = [];
        const collect = (grps: Group[]) => {
          grps.forEach(g => {
            keys.push(g.id);
            if (g.subGroups) collect(g.subGroups);
          });
        };
        collect(groups);
        return keys;
      };
      setUserExpandedKeys(collectAllKeys(orgPickerTree));
    }
    prevSearchValueRef.current = appliedSearch;
  }, [appliedSearch, orgPickerTree]);

  const applyOrgScope = useCallback((nextScopeKey: string) => {
    const root = moduleRootPath(pathname || '');
    beginOrgSwitch(nextScopeKey, Boolean(root));
    if (root) {
      router.push(root);
    }
  }, [beginOrgSwitch, pathname, router]);

  useEffect(() => {
    if (modulePrivileged || !selectedGroup || groupTree.length === 0) return;
    if (containsAuthorizedGroup(groupTree, String(selectedGroup.id))) return;
    const fallback = firstAuthorizedGroup(groupTree)
      || groups.find((group) => containsAuthorizedGroup(groupTree, String(group.id)))
      || null;
    if (!fallback || String(fallback.id) === String(selectedGroup.id)) return;
    setSelectedGroup(fallback);
    applyOrgScope(`${fallback.id}:${includeChildren ? '1' : '0'}`);
  }, [applyOrgScope, groups, groupTree, includeChildren, modulePrivileged, selectedGroup, setSelectedGroup]);

  const handleIncludeChildrenChange = useCallback((checked: boolean) => {
    setIncludeChildren(checked);
    applyOrgScope(`${selectedGroup?.id ?? ''}:${checked ? '1' : '0'}`);
  }, [applyOrgScope, selectedGroup?.id, setIncludeChildren]);

  const toggleLayoutPanel = useCallback(() => {
    if (layoutPanelVisible) {
      setLayoutPanelVisible(false);
      return;
    }
    const item = layoutMenuItemRef.current;
    if (item) {
      setLayoutPanelPos(getLayoutPanelPosition(item));
    }
    setGroupPanelVisible(false);
    setHomepagePanelVisible(false);
    setLayoutPanelVisible(true);
  }, [layoutPanelVisible]);

  const toggleHomepagePanel = useCallback(() => {
    if (homepagePanelVisible) {
      setHomepagePanelVisible(false);
      return;
    }
    const item = homepageMenuItemRef.current;
    if (item) {
      setHomepagePanelPos(getLayoutPanelPosition(item));
    }
    setGroupPanelVisible(false);
    setLayoutPanelVisible(false);
    setHomepagePanelVisible(true);
    void homepageMenu.reloadState();
  }, [homepageMenu.reloadState, homepagePanelVisible]);

  const closeUserMenus = useCallback(() => {
    setDropdownVisible(false);
    setGroupPanelVisible(false);
    setLayoutPanelVisible(false);
    setHomepagePanelVisible(false);
  }, []);

  const federatedLogout = useCallback(async () => {
    setIsLoading(true);
    clearUserTeamPreference();
    clearConsoleChromeLayoutSession();
    try {
      // Call logout API for server-side cleanup
      await fetch('/api/auth/federated-logout', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
      });

      // Clear authentication token
      clearAuthToken();

      // Use NextAuth's signOut to clear client session
      await signOut({ redirect: false });

      // Build login page URL with current page as callback URL after successful login
      const currentPageUrl = `${window.location.origin}${pathname || ''}${window.location.search}`;
      const loginUrl = `/auth/signin?callbackUrl=${encodeURIComponent(currentPageUrl)}`;

      // Redirect to login page
      window.location.href = loginUrl;
    } catch (error) {
      console.error('Logout error:', error);
      message.error(t('common.logoutFailed'));

      // Even if API call fails, still clear token and redirect to login page
      clearAuthToken();
      await signOut({ redirect: false });

      const currentPageUrl = `${window.location.origin}${pathname || ''}${window.location.search}`;
      const loginUrl = `/auth/signin?callbackUrl=${encodeURIComponent(currentPageUrl)}`;
      window.location.href = loginUrl;
    } finally {
      setIsLoading(false);
    }
  }, [pathname, t]);

  const handleChangeGroup = useCallback(async (selectedKeys: React.Key[]) => {
    if (selectedKeys.length === 0) return;

    const selectedKey = selectedKeys[0] as string;

    const findGroup = (groups: Group[], id: string): Group | null => {
      for (const group of groups) {
        if (group.id === id) return group;
        if (group.subGroups) {
          const found = findGroup(group.subGroups, id);
          if (found) return found;
        }
      }
      return null;
    };

    const nextGroup = findGroup(orgPickerTree, selectedKey);
    if (!nextGroup) return;

    setDropdownVisible(false);
    setGroupPanelVisible(false);
    try {
      await post('/console_mgmt/user_preferences/active_group/', {
        group_id: String(nextGroup.id),
      });
    } catch (error) {
      if (isOrgSwitchRejected(error)) return;
    }

    setSelectedGroup(nextGroup);
    applyOrgScope(`${nextGroup.id}:${includeChildren ? '1' : '0'}`);
  }, [applyOrgScope, includeChildren, orgPickerTree, post, setSelectedGroup]);

  // 组选择面板内容
  const groupPanelContent = useMemo(() => {
    const filterGroups = (groups: Group[]): Group[] => {
      return groups
        .filter(group => unrestrictedOrgPicker || (session?.user as any)?.username === 'kayla' || group.name !== 'OpsPilotGuest')
        .map(group => ({
          ...group,
          subGroups: group.subGroups ? filterGroups(group.subGroups) : undefined,
        }));
    };

    const filteredGroupTree = filterGroups(orgPickerTree);

    // 搜索过滤逻辑（不分大小写）
    const searchFilterGroups = (groups: Group[], searchText: string): Group[] => {
      if (!searchText) return groups;

      const lowerSearch = searchText.toLowerCase();
      const result: Group[] = [];

      for (const group of groups) {
        const matchesSearch = group.name.toLowerCase().includes(lowerSearch);
        const filteredSubGroups = group.subGroups ? searchFilterGroups(group.subGroups, searchText) : [];

        if (matchesSearch || filteredSubGroups.length > 0) {
          result.push({
            ...group,
            subGroups: filteredSubGroups.length > 0 ? filteredSubGroups : group.subGroups,
          });
        }
      }

      return result;
    };

    const searchFiltered = searchFilterGroups(filteredGroupTree, appliedSearch);
    const treeData = convertGroupsToTreeData(searchFiltered, selectedGroup?.id);

    return (
      <>
        <div className="py-2 px-3 border-b border-[var(--color-border-2)]">
          <Checkbox
            checked={includeChildren}
            onChange={(e) => handleIncludeChildrenChange(e.target.checked)}
          >
            <span className="text-sm">{t('common.includeSubgroups')}</span>
          </Checkbox>
        </div>
        <div className="px-3 pt-2 pb-3 border-b border-[var(--color-border-2)]">
          <KeywordSearch
            placeholder={t('common.search')}
            aria-label={t('common.search')}
            value={searchValue}
            onChange={(e) => setSearchValue(e.target.value)}
            onSearch={(value) => {
              setSearchValue(value);
              setAppliedSearch(value);
            }}
            allowClear
            size="small"
          />
        </div>
        <div className="h-[300px] w-full overflow-hidden px-2 py-2">
          <Tree
            height={260}
            treeData={treeData}
            selectedKeys={selectedGroup ? [selectedGroup.id] : []}
            expandedKeys={userExpandedKeys}
            onExpand={(keys) => setUserExpandedKeys(keys as string[])}
            onSelect={handleChangeGroup}
            showLine
            blockNode
          />
        </div>
      </>
    );
  }, [selectedGroup, orgPickerTree, includeChildren, unrestrictedOrgPicker, session, searchValue, appliedSearch, userExpandedKeys, handleChangeGroup, handleIncludeChildrenChange, t]);

  const dropdownItems: MenuProps['items'] = useMemo(() => {
    const items: MenuProps['items'] = [
      {
        key: 'themeSwitch',
        label: <ThemeSwitcher />,
      },
      { type: 'divider' },
      {
        key: 'layout',
        label: (
          <div ref={layoutMenuItemRef}>
            <LayoutSwitcher onToggle={toggleLayoutPanel} />
          </div>
        ),
      },
      { type: 'divider' },
      {
        key: 'version',
        label: (
          <div className="w-full flex justify-between items-center">
            <span>{t('common.version')}</span>
            <span className="text-xs text-(--color-text-4)">{consoleVersion}</span>
          </div>
        ),
      },
      { type: 'divider' },
      {
        key: 'groups',
        label: (
          <div
            ref={groupMenuItemRef}
            className="w-full flex justify-between items-center"
            onClick={(e) => {
              e.stopPropagation();
              setLayoutPanelVisible(false);
              setHomepagePanelVisible(false);
              setGroupPanelVisible(!groupPanelVisible);
            }}
          >
            <span>{t('common.organization')}</span>
            <span className="flex min-w-0 items-center gap-1 text-xs text-[var(--color-text-4)]">
              <span className="max-w-[120px] truncate text-xs text-[var(--color-text-4)]">
                {selectedGroup?.name}
              </span>
              <RightOutlined className="text-[10px]" />
            </span>
          </div>
        ),
      },
      { type: 'divider' },
      {
        key: 'homepage',
        label: (
          <div ref={homepageMenuItemRef}>
            <HomepageSwitcherRow
              mode={homepageMenu.personalMode}
              dashboardName={homepageMenu.personalDashboardCaption}
              onToggle={toggleHomepagePanel}
            />
          </div>
        ),
      },
      { type: 'divider' },
      {
        key: 'userInfo',
        label: t('common.userInfo')
      },
      { type: 'divider' },
      {
        key: 'logout',
        label: t('common.logout'),
        disabled: isLoading,
      },
    ];

    return items;
  }, [consoleVersion, selectedGroup, groupTree, isLoading, isSuperUser, session, groupPanelContent, groupPanelVisible, homepageMenu.personalMode, homepageMenu.personalDashboardCaption, toggleHomepagePanel, toggleLayoutPanel, t]);

  const handleMenuClick = ({ key }: any) => {
    // 点击组选项时不关闭菜单（由 Popover 控制）
    if (key === 'groups' || key === 'layout' || key === 'homepage') {
      return;
    }

    if (key === 'version') setVersionVisible(true);
    if (key === 'userInfo') setUserInfoVisible(true);
    if (key === 'logout') federatedLogout();

    closeUserMenus();
  };

  const handleOpenChange = (open: boolean) => {
    if ((groupPanelVisible || layoutPanelVisible || homepagePanelVisible) && !open) {
      return;
    }
    setDropdownVisible(open);
    if (!open) {
      setGroupPanelVisible(false);
      setLayoutPanelVisible(false);
      setHomepagePanelVisible(false);
    }
  };

  return (
    <div className='flex items-center'>
      {username && (
        <Dropdown
          menu={{
            className: "min-w-[180px]",
            onClick: handleMenuClick,
            items: dropdownItems,
            subMenuOpenDelay: 0.1,
            subMenuCloseDelay: 0.1,
          }}
          trigger={['click']}
          open={dropdownVisible}
          onOpenChange={handleOpenChange}
        >
          <a
            className='flex cursor-pointer items-center gap-1 rounded-xl px-1 py-1 transition-colors hover:bg-[var(--color-fill-1)] sm:gap-2 sm:px-2'
            onClick={(e) => e.preventDefault()}
          >
            <Avatar size={20} style={{ backgroundColor: 'var(--color-primary)', fontSize: '12px' }}>
              {username.charAt(0).toUpperCase()}
            </Avatar>
            <span className="hidden min-w-0 flex-col gap-[3px] text-left leading-none sm:flex">
              <span className="truncate text-xs font-medium text-[var(--color-text-1)]">{username}</span>
              <span className="max-w-[120px] truncate text-[10px] text-[var(--color-text-3)]">
                {selectedGroup?.name || '--'}
              </span>
            </span>
            <DownOutlined className="text-[10px] text-[var(--color-text-3)]" />
          </a>
        </Dropdown>
      )}
      {/* 组选择面板 */}
      {groupPanelVisible && (
        <>
          {/* 透明遮罩层 - 点击关闭面板 */}
          <div
            className="fixed inset-0 z-[1059]"
            onClick={(e) => {
              e.stopPropagation();
              setGroupPanelVisible(false);
              setDropdownVisible(false);
            }}
          />
          {/* 面板内容 */}
          <div
            ref={groupPanelRef}
            className="fixed bg-[var(--color-bg-1)] border border-[var(--color-border-1)] rounded-lg shadow-lg z-[1060]"
            style={{
              top: '50px',
              right: '200px',
              width: '300px',
              maxHeight: '450px',
              display: 'flex',
              flexDirection: 'column'
            }}
            onClick={(e) => e.stopPropagation()}
          >
            {groupPanelContent}
          </div>
        </>
      )}
      {homepagePanelVisible && createPortal(
        <>
          <div
            className="fixed inset-0 z-[1079]"
            onClick={(e) => {
              e.stopPropagation();
              setHomepagePanelVisible(false);
              setDropdownVisible(false);
            }}
          />
          <div
            ref={homepagePanelRef}
            className="fixed z-[1080] overflow-hidden rounded-xl border border-[var(--color-border-1)] bg-[var(--color-bg-1)] shadow-[0_8px_24px_color-mix(in_srgb,var(--color-text-1)_10%,transparent)]"
            style={{
              top: homepagePanelPos.top,
              right: homepagePanelPos.right,
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <HomepageSwitcherPanel
              personalMode={homepageMenu.personalMode}
              adminDashboardName={homepageMenu.adminDashboardName}
              personalDashboardCaption={homepageMenu.personalDashboardCaption}
              showSettingsLink={homepageMenu.showSettingsLink}
              applying={homepageMenu.applying}
              onFollow={() => {
                void homepageMenu.followGlobal().then((ok) => {
                  if (ok) {
                    closeUserMenus();
                  }
                });
              }}
              onPinWorkbench={() => {
                void homepageMenu.pinWorkbench().then((ok) => {
                  if (ok) {
                    closeUserMenus();
                  }
                });
              }}
              onOpenSettings={() => {
                homepageMenu.openDashboardSettings();
                closeUserMenus();
              }}
            />
          </div>
        </>,
        document.body,
      )}
      {layoutPanelVisible && createPortal(
        <>
          <div
            className="fixed inset-0 z-[1079]"
            onClick={(e) => {
              e.stopPropagation();
              setLayoutPanelVisible(false);
              setDropdownVisible(false);
            }}
          />
          <div
            ref={layoutPanelRef}
            className="fixed z-[1080] rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg-1)] shadow-lg"
            style={{
              top: layoutPanelPos.top,
              right: layoutPanelPos.right,
            }}
            onClick={(e) => e.stopPropagation()}
          >
            <LayoutSwitcherPanel
              onApplied={() => {
                setLayoutPanelVisible(false);
                setDropdownVisible(false);
                setGroupPanelVisible(false);
                setHomepagePanelVisible(false);
              }}
            />
          </div>
        </>,
        document.body,
      )}
      <VersionModal visible={versionVisible} onClose={() => setVersionVisible(false)} />
      <UserInformation visible={userInfoVisible} onClose={() => setUserInfoVisible(false)} />
    </div>
  );
};

export default UserInfo;
