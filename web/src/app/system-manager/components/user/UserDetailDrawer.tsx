'use client';

import React, { Fragment, useEffect, useMemo, useRef, useState } from 'react';
import { Button, Drawer, Empty, Tooltip, message } from 'antd';
import {
  ApartmentOutlined,
  ArrowLeftOutlined,
  ExportOutlined,
  EyeInvisibleOutlined,
  EyeOutlined,
  InfoCircleOutlined,
  RightOutlined,
  SafetyCertificateOutlined,
  UserOutlined,
} from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useClientData } from '@/context/client';
import { moduleRoleLabel } from '@/app/system-manager/utils/moduleRoles';
import { useLocalizedTime } from '@/hooks/useLocalizedTime';
import { useUserApi } from '@/app/system-manager/api/user';
import { useRoleApi } from '@/app/system-manager/api/application';
import type { UserStatus } from '@/app/system-manager/types/user';
import type { GroupDataRuleOption } from '@/app/system-manager/types/permission';
import type { ModuleItem } from '@/app/system-manager/constants/application';
import { describeRuleRangeEntries, moduleDisplayParts, type CatalogNameParts, type RuleRangeEntry } from '@/app/system-manager/utils/ruleRange';
import RuleRangeSummary from '@/app/system-manager/components/application/ruleRangeSummary';
import { USER_INHERIT_CHIP, USER_NEUTRAL_CHIP, USER_PRIMARY_CHIP, orgKindChipClass, orgKindOf } from '@/app/system-manager/components/user/userDrawerVisual';

interface DetailCustomField {
  key: string;
  name: string;
  value?: string;
}

interface DetailDataRule {
  id: number;
  name: string;
  app: string;
}

interface DetailGroup {
  id: number;
  name: string;
  path?: string;
  is_virtual?: boolean;
  sync_source?: number | null;
  data_rules?: DetailDataRule[];
}

interface DetailRoleSource {
  kind: 'direct' | 'group';
  group_id?: number;
  group_name?: string;
}

interface DetailRole {
  id: number;
  name: string;
  app: string;
  sources: DetailRoleSource[];
}

interface UserDetailPayload {
  username?: string;
  display_name?: string;
  email?: string;
  phone?: string;
  status?: UserStatus;
  sync_source?: number | null;
  sync_source_name?: string;
  last_login?: string | null;
  temporary_pwd?: boolean;
  locale?: string;
  timezone?: string;
  employment_status?: string;
  job_title?: string;
  job_level?: string;
  employee_no?: string;
  account_expires_at?: string | null;
  password_days_until_expire?: number | null;
  api_token_count?: number;
  manager?: number | null;
  manager_username?: string;
  manager_display_name?: string;
  is_superuser?: boolean;
  is_auditor?: boolean;
  custom_fields?: DetailCustomField[];
  groups?: DetailGroup[];
  effective_roles?: DetailRole[];
}

interface UserDetailDrawerProps {
  open: boolean;
  userId?: string;
  onClose: () => void;
}

const dash = '--';

/** 按应用稳定分组，用于表格里同应用行的纵向合并（grid row span）。 */
function groupByApp<T extends { app?: string }>(items: T[]): { app: string; items: T[] }[] {
  const groups = new Map<string, T[]>();
  items.forEach((item) => {
    const app = item.app || '';
    const list = groups.get(app);
    if (list) {
      list.push(item);
    } else {
      groups.set(app, [item]);
    }
  });
  return Array.from(groups, ([app, groupedItems]) => ({ app, items: groupedItems }));
}


const STATUS_TONE: Record<string, { badge: string; dot: string }> = {
  normal: {
    badge:
      'border-[color-mix(in_srgb,var(--color-success)_24%,transparent)] bg-[color-mix(in_srgb,var(--color-success)_12%,transparent)] text-[var(--color-success)]',
    dot: 'bg-[var(--color-success)]',
  },
  disabled: {
    badge: 'border-[var(--color-border-3)] bg-[var(--color-fill-2)] text-[var(--color-text-2)]',
    dot: 'bg-[var(--color-text-3)]',
  },
  locked: {
    badge:
      'border-[color-mix(in_srgb,var(--color-fail)_24%,transparent)] bg-[color-mix(in_srgb,var(--color-fail)_12%,transparent)] text-[var(--color-fail)]',
    dot: 'bg-[var(--color-fail)]',
  },
  password_expired: {
    badge:
      'border-[color-mix(in_srgb,var(--color-warning)_24%,transparent)] bg-[color-mix(in_srgb,var(--color-warning)_16%,transparent)] text-[var(--color-warning)]',
    dot: 'bg-[var(--color-warning)]',
  },
};

const UserDetailSkeleton = () => (
  <div aria-busy="true" className="flex flex-col gap-2.5">
    <div className="flex items-center gap-3 rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
      <div className="h-12 w-12 animate-neutral-pulse rounded-full bg-[var(--color-fill-2)]" />
      <div className="flex flex-1 flex-col gap-2">
        <div className="h-5 w-40 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
        <div className="h-3 w-24 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
      </div>
    </div>
    {[0, 1, 2].map((section) => (
      <div key={section} className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
        <div className="mb-2.5 h-4 w-28 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
        <div className="grid grid-cols-2 gap-3">
          <div className="h-4 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
          <div className="h-4 animate-neutral-pulse rounded bg-[var(--color-fill-2)]" />
        </div>
      </div>
    ))}
  </div>
);

const maskEmail = (email?: string): string => {
  if (!email) return '';
  if (email.includes('***')) return email;
  const atIndex = email.indexOf('@');
  if (atIndex <= 1) return email;
  const username = email.slice(0, atIndex);
  const domain = email.slice(atIndex);
  if (username.length <= 3) {
    return `${username.slice(0, 1)}***${domain}`;
  }
  return `${username.slice(0, 3)}***${domain}`;
};

const maskPhone = (phone?: string): string => {
  if (!phone) return '';
  if (phone.includes('*')) return phone;
  const clean = phone.replace(/\s+/g, '');
  if (clean.length < 7) return phone;
  const start = clean.slice(0, 3);
  const end = clean.slice(-4);
  return `${start}****${end}`;
};

const DetailItem: React.FC<{ label: string; children: React.ReactNode }> = ({ label, children }) => (
  <div className="flex min-w-0 items-center gap-3 text-[13px] leading-5">
    <span className="w-28 shrink-0 whitespace-nowrap text-[var(--color-text-3)]">{label}</span>
    <div className="flex min-w-0 flex-1 items-center gap-1.5 truncate text-[var(--color-text-1)]">
      {children}
    </div>
  </div>
);

const CardSection: React.FC<{
  icon: React.ReactNode;
  title: string;
  children: React.ReactNode;
}> = ({ icon, title, children }) => (
  <div className="mb-2.5 rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5 shadow-[0_1px_3px_rgba(0,0,0,0.03)] last:mb-0">
    <div className="mb-2.5 flex items-center gap-2">
      <span className="text-[16px] text-[var(--color-primary)]">{icon}</span>
      <span className="text-[14.5px] font-semibold leading-[22px] text-[var(--color-text-1)]">{title}</span>
    </div>
    {children}
  </div>
);

const UserDetailDrawer: React.FC<UserDetailDrawerProps> = ({ open, userId, onClose }) => {
  const { t, locale } = useTranslation();
  const tRef = useRef(t);
  tRef.current = t;
  const { clientData } = useClientData();
  const { convertToLocalizedTime } = useLocalizedTime();
  const { getUserDetail } = useUserApi();
  const getUserDetailRef = useRef(getUserDetail);
  getUserDetailRef.current = getUserDetail;
  const { getGroupDataRule, getAppModules } = useRoleApi();
  const getGroupDataRuleRef = useRef(getGroupDataRule);
  getGroupDataRuleRef.current = getGroupDataRule;
  const getAppModulesRef = useRef(getAppModules);
  getAppModulesRef.current = getAppModules;

  const [currentUserId, setCurrentUserId] = useState<string | undefined>(userId);
  const [userHistory, setUserHistory] = useState<string[]>([]);
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState<UserDetailPayload | null>(null);

  const [showEmail, setShowEmail] = useState(false);
  const [showPhone, setShowPhone] = useState(false);
  const [expandedGroupIds, setExpandedGroupIds] = useState<number[]>([]);
  const [ruleRangeParts, setRuleRangeParts] = useState<Record<number, RuleRangeEntry[]>>({});
  const [ruleRangeRules, setRuleRangeRules] = useState<Record<number, GroupDataRuleOption['rules']>>({});
  const [ruleRangeFailedIds, setRuleRangeFailedIds] = useState<number[]>([]);

  useEffect(() => {
    if (open) {
      setCurrentUserId(userId);
      setUserHistory([]);
    }
  }, [open, userId]);

  useEffect(() => {
    if (!open || !currentUserId) return;
    let cancelled = false;
    setLoading(true);
    setDetail(null);
    setShowEmail(false);
    setShowPhone(false);
    setRuleRangeParts({});
    setRuleRangeRules({});
    setRuleRangeFailedIds([]);

    getUserDetailRef.current({ user_id: currentUserId })
      .then(async (data: UserDetailPayload) => {
        if (cancelled) {
          return;
        }
        setDetail(data || null);
        // 默认只展开第一个配置了数据权限规则的组织；无规则（默认全权限）的组织保持收起
        const groups = data?.groups || [];
        const firstGroupWithRules = groups.find(
          (group) => (group.data_rules || []).length > 0
        );
        setExpandedGroupIds(firstGroupWithRules ? [firstGroupWithRules.id] : []);
        const groupsWithRules = groups.filter((group) => (group.data_rules || []).length > 0);
        if (groupsWithRules.length === 0) {
          return;
        }
        try {
          const apps = [...new Set(groupsWithRules.flatMap((group) => (group.data_rules || []).map((rule) => rule.app).filter(Boolean)))];
          const runLimited = async <T,>(items: T[], worker: (item: T) => Promise<void>, limit = 3) => {
            let index = 0;
            const runners = Array.from({ length: Math.min(limit, items.length) }, async () => {
              while (index < items.length) {
                const current = items[index];
                index += 1;
                await worker(current);
              }
            });
            await Promise.all(runners);
          };
          const ruleLists: GroupDataRuleOption[] = [];
          const failedIds: number[] = [];
          await runLimited(groupsWithRules, async (group) => {
            const ids = (group.data_rules || []).map((rule) => rule.id).filter(Boolean);
            if (ids.length === 0) {
              return;
            }
            try {
              const rows: GroupDataRuleOption[] = [];
              for (let index = 0; index < ids.length; index += 50) {
                const batch = ids.slice(index, index + 50);
                const list = await getGroupDataRuleRef.current({
                  params: { group_id: String(group.id), ids: batch.join(',') },
                });
                rows.push(...(Array.isArray(list)
                  ? list
                  : (list && typeof list === 'object' && Array.isArray((list as { items?: unknown }).items)
                    ? (list as { items: GroupDataRuleOption[] }).items
                    : [])));
              }
              ruleLists.push(...rows);
              const found = new Set(rows.map((rule) => Number(rule.id)));
              ids.forEach((id) => {
                if (!found.has(Number(id))) {
                  failedIds.push(Number(id));
                }
              });
            } catch {
              failedIds.push(...ids.map((id) => Number(id)));
            }
          });
          const labelsByApp: Record<string, Record<string, CatalogNameParts>> = {};
          await runLimited(apps, async (app) => {
            try {
              const modules = await getAppModulesRef.current({
                params: { app },
                suppressErrorNotification: true,
              }) as ModuleItem[];
              labelsByApp[app] = moduleDisplayParts(modules, { app, t: tRef.current });
            } catch {
              labelsByApp[app] = {};
            }
          });
          if (cancelled) {
            return;
          }
          const nextParts: Record<number, RuleRangeEntry[]> = {};
          const nextRules: Record<number, GroupDataRuleOption['rules']> = {};
          ruleLists.forEach((rule) => {
            nextParts[Number(rule.id)] = describeRuleRangeEntries(rule.rules, tRef.current, labelsByApp[rule.app]);
            nextRules[Number(rule.id)] = rule.rules;
          });
          setRuleRangeParts(nextParts);
          setRuleRangeRules(nextRules);
          setRuleRangeFailedIds(failedIds);
        } catch {
          if (!cancelled) {
            setRuleRangeParts({});
            setRuleRangeRules({});
            setRuleRangeFailedIds(
              groupsWithRules.flatMap((group) => (group.data_rules || []).map((rule) => Number(rule.id))),
            );
          }
        }
      })
      .catch(() => {
        if (!cancelled) {
          setDetail(null);
          message.error(tRef.current('common.fetchFailed'));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [open, currentUserId, locale]);

  const appLabel = (app: string) => {
    if (!app) return t('system.user.detail.platform');
    return clientData.find((item) => item.name === app)?.display_name || app;
  };

  const roleAppGroups = useMemo(
    () => groupByApp(detail?.effective_roles || []),
    [detail?.effective_roles]
  );

  const statusView = useMemo(() => {
    const tone = STATUS_TONE[detail?.status || ''] || {
      badge: 'border-[var(--color-border-3)] bg-[var(--color-fill-2)] text-[var(--color-text-3)]',
      dot: 'bg-[var(--color-text-4)]',
    };
    const textByStatus: Record<string, string> = {
      normal: t('system.user.status.normal'),
      disabled: t('system.user.status.disabled'),
      locked: t('system.user.status.locked'),
      password_expired: t('system.user.status.password_expired'),
    };
    return {
      ...tone,
      text: textByStatus[detail?.status || ''] || dash,
    };
  }, [detail?.status, t]);

  const employmentText = (value?: string) => {
    if (value === 'employed') return t('system.user.form.employmentEmployed');
    if (value === 'resigned') return t('system.user.form.employmentResigned');
    return t('system.user.form.employmentUnspecified');
  };

  const text = (value?: string | null) => {
    const trimmed = (value || '').trim();
    return trimmed || dash;
  };

  const timeText = (value?: string | null) => (value ? convertToLocalizedTime(value) : dash);

  const passwordText = () => {
    const days = detail?.password_days_until_expire;
    if (days == null) return t('system.user.detail.passwordUnlimited');
    if (days <= 0) return t('system.user.detail.passwordExpired');
    return t('system.user.detail.passwordDaysLeft').replace('{days}', String(days));
  };

  const accountExpiryText = () => (
    detail?.account_expires_at
      ? timeText(detail.account_expires_at)
      : t('system.user.detail.accountPermanent')
  );

  const sourceText = detail?.sync_source != null
    ? (detail.sync_source_name ? `${t('system.user.detail.syncedUser')} (${detail.sync_source_name})` : t('system.user.detail.syncedUser'))
    : t('system.user.detail.localUser');

  const loginMethodText = detail?.sync_source != null
    ? t('system.user.detail.localAndSsoLogin')
    : t('system.user.detail.localLogin');

  const customFields = (detail?.custom_fields || []).filter((field) => field.name || field.key);

  const toggleGroupExpand = (groupId: number) => {
    setExpandedGroupIds((prev) =>
      prev.includes(groupId) ? prev.filter((id) => id !== groupId) : [...prev, groupId]
    );
  };

  const handleViewManager = (managerId: number) => {
    if (currentUserId) {
      setUserHistory((prev) => [...prev, currentUserId]);
    }
    setCurrentUserId(String(managerId));
  };

  const handleBack = () => {
    if (userHistory.length === 0) return;
    const prevUserId = userHistory[userHistory.length - 1];
    setUserHistory((prev) => prev.slice(0, -1));
    setCurrentUserId(prevUserId);
  };

  return (
    <Drawer
      title={
        <div className="flex items-center gap-2">
          {userHistory.length > 0 && (
            <Button
              type="text"
              size="small"
              icon={<ArrowLeftOutlined />}
              onClick={handleBack}
              aria-label={t('system.user.detail.backToPreviousUser')}
            />
          )}
          <span>{t('system.user.detail.title')}</span>
        </div>
      }
      open={open}
      width={720}
      onClose={onClose}
      classNames={{ body: '!p-4 flex flex-col bg-[var(--color-bg)]' }}
      destroyOnHidden
    >
      {loading && !detail ? (
        <UserDetailSkeleton />
      ) : !detail ? (
        <Empty className="m-auto" />
      ) : (
        <div>
            {/* 顶部个人摘要卡片 */}
            <div className="mb-2.5 flex items-center gap-3 rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5 shadow-[0_1px_3px_rgba(0,0,0,0.03)]">
              <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--color-primary)_12%,var(--color-bg))] text-[20px] font-semibold text-[var(--color-primary)]">
                {(detail.display_name || detail.username || '?').slice(0, 1).toUpperCase()}
              </div>
              <div className="min-w-0 flex-1">
                <div className="flex items-center gap-3">
                  <span className="truncate text-[18px] font-semibold text-[var(--color-text-1)]">
                    {text(detail.display_name || detail.username)}
                  </span>
                  <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${statusView.badge}`}>
                    <span className={`h-1.5 w-1.5 rounded-full ${statusView.dot}`} />
                    {statusView.text}
                  </span>
                </div>
                <div className="mt-1 text-xs text-[var(--color-text-3)]">
                  {sourceText}
                </div>
              </div>
            </div>

            {/* 卡片 1：账号信息 */}
            <CardSection
              icon={<UserOutlined />}
              title={t('system.user.detail.account')}
            >
              <div className="mb-2 text-[13px] font-semibold text-[var(--color-text-1)]">
                {t('system.user.detail.basic')}
              </div>
              <div className="grid grid-cols-2 gap-x-6 gap-y-2">
                <DetailItem label={t('system.user.table.username')}>
                  <span className="truncate">{text(detail.username)}</span>
                </DetailItem>
                <DetailItem label={t('system.user.table.email')}>
                  <span className="truncate">
                    {showEmail ? text(detail.email) : maskEmail(detail.email) || dash}
                  </span>
                  {detail.email && (
                    <Tooltip title={showEmail ? t('system.user.detail.hideSecret') : t('system.user.detail.showSecret')}>
                      <button
                        type="button"
                        onClick={() => setShowEmail(!showEmail)}
                        aria-label={showEmail ? t('system.user.detail.hideSecret') : t('system.user.detail.showSecret')}
                        className="inline-flex items-center text-[var(--color-text-4)] hover:text-[var(--color-primary)] cursor-pointer"
                      >
                        {showEmail ? <EyeInvisibleOutlined aria-hidden className="text-xs" /> : <EyeOutlined aria-hidden className="text-xs" />}
                      </button>
                    </Tooltip>
                  )}
                </DetailItem>

                <DetailItem label={t('system.user.table.lastName')}>
                  <span className="truncate">{text(detail.display_name)}</span>
                </DetailItem>
                <DetailItem label={t('system.user.table.phone')}>
                  <span className="truncate">
                    {showPhone ? text(detail.phone) : maskPhone(detail.phone) || dash}
                  </span>
                  {detail.phone && (
                    <Tooltip title={showPhone ? t('system.user.detail.hideSecret') : t('system.user.detail.showSecret')}>
                      <button
                        type="button"
                        onClick={() => setShowPhone(!showPhone)}
                        aria-label={showPhone ? t('system.user.detail.hideSecret') : t('system.user.detail.showSecret')}
                        className="inline-flex items-center text-[var(--color-text-4)] hover:text-[var(--color-primary)] cursor-pointer"
                      >
                        {showPhone ? <EyeInvisibleOutlined aria-hidden className="text-xs" /> : <EyeOutlined aria-hidden className="text-xs" />}
                      </button>
                    </Tooltip>
                  )}
                </DetailItem>

                <DetailItem label={t('system.user.table.status')}>
                  <span className="inline-flex items-center gap-1.5">
                    <span className={`h-1.5 w-1.5 rounded-full ${statusView.dot}`} />
                    <span>{statusView.text}</span>
                  </span>
                </DetailItem>
                <DetailItem label={t('system.user.table.lastLogin')}>
                  <span className="truncate">{timeText(detail.last_login)}</span>
                </DetailItem>

                <DetailItem label={t('system.user.detail.source')}>
                  <span className="truncate">{sourceText}</span>
                  <Tooltip title={detail.sync_source != null ? t('system.user.detail.sourceTooltip') : undefined}>
                    <InfoCircleOutlined className="text-xs text-[var(--color-text-4)]" />
                  </Tooltip>
                </DetailItem>
                <DetailItem label={t('system.user.detail.temporaryPassword')}>
                  <span>{detail.temporary_pwd ? t('common.yes') : t('common.no')}</span>
                </DetailItem>

                <DetailItem label={t('system.user.form.accountExpiresAt')}>
                  <span>{accountExpiryText()}</span>
                </DetailItem>
                <DetailItem label={t('system.user.detail.loginMethod')}>
                  <span className="truncate">{loginMethodText}</span>
                </DetailItem>

                <DetailItem label={t('system.user.detail.passwordExpiry')}>
                  <span>{passwordText()}</span>
                  <Tooltip title={t('system.user.detail.passwordTooltip')}>
                    <InfoCircleOutlined className="text-xs text-[var(--color-text-4)]" />
                  </Tooltip>
                </DetailItem>
                <DetailItem label={t('system.user.detail.apiToken')}>
                  <span>{t('system.user.detail.apiTokenEnabled', undefined, { count: detail.api_token_count ?? 0 })}</span>
                </DetailItem>
              </div>

              <div className="my-2.5 border-b border-dashed border-[var(--color-border-2)]" />

              <div className="mb-2 text-[13px] font-semibold text-[var(--color-text-1)]">
                {t('system.user.detail.employment')}
              </div>
              <div className="grid grid-cols-2 gap-x-6 gap-y-2">
                <DetailItem label={t('system.user.form.employmentStatus')}>
                  {detail.employment_status === 'employed' ? (
                    <span className={USER_PRIMARY_CHIP}>
                      {employmentText(detail.employment_status)}
                    </span>
                  ) : detail.employment_status === 'resigned' ? (
                    <span className={USER_NEUTRAL_CHIP}>
                      {employmentText(detail.employment_status)}
                    </span>
                  ) : (
                    <span className="text-[var(--color-text-3)]">{dash}</span>
                  )}
                </DetailItem>
                <DetailItem label={t('system.user.form.jobLevel')}>
                  <span className="truncate">{text(detail.job_level)}</span>
                </DetailItem>

                <DetailItem label={t('system.user.form.employeeNo')}>
                  <span className="truncate">{text(detail.employee_no)}</span>
                </DetailItem>
                <DetailItem label={t('system.user.form.manager')}>
                  {detail.manager_display_name || detail.manager_username ? (
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-[color-mix(in_srgb,var(--color-primary)_12%,var(--color-bg))] text-[11px] font-medium text-[var(--color-primary)]">
                        {(detail.manager_display_name || detail.manager_username || '?').slice(0, 1).toUpperCase()}
                      </span>
                      <span className="truncate font-medium">
                        {detail.manager_display_name || detail.manager_username}
                      </span>
                      {detail.manager && (
                        <Tooltip title={t('system.user.detail.viewManager')}>
                          <button
                            type="button"
                            aria-label={t('system.user.detail.viewManager')}
                            className="inline-flex items-center text-[var(--color-text-4)] hover:text-[var(--color-primary)] cursor-pointer"
                            onClick={() => handleViewManager(detail.manager!)}
                          >
                            <ExportOutlined aria-hidden className="text-xs" />
                          </button>
                        </Tooltip>
                      )}
                    </div>
                  ) : (
                    <span className="text-[var(--color-text-3)]">{dash}</span>
                  )}
                </DetailItem>

                <DetailItem label={t('system.user.form.jobTitle')}>
                  <span className="truncate">{text(detail.job_title)}</span>
                </DetailItem>
              </div>

              {customFields.length > 0 && (
                <>
                  <div className="my-2.5 border-b border-dashed border-[var(--color-border-2)]" />
                  <div className="mb-2 text-[13px] font-semibold text-[var(--color-text-1)]">
                    {t('system.user.detail.custom')}
                  </div>
                  <div className="grid grid-cols-2 gap-x-6 gap-y-2">
                    {customFields.map((field) => (
                      <DetailItem key={field.key} label={field.name || field.key}>
                        <span className="truncate">{text(field.value)}</span>
                      </DetailItem>
                    ))}
                  </div>
                </>
              )}
            </CardSection>

            {/* 卡片 2：所属组织 */}
            <CardSection
              icon={<ApartmentOutlined />}
              title={t('system.user.detail.organizations')}
            >
              {(detail.groups || []).length === 0 ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
              ) : (
                <div className="space-y-2">
                  {(detail.groups || []).map((group) => {
                    const isExpanded = expandedGroupIds.includes(group.id);
                    const rules = group.data_rules || [];
                    return (
                      <div
                        key={group.id}
                        className="overflow-hidden rounded-md border border-[var(--color-border-2)] bg-[var(--color-bg)]"
                      >
                        <button
                          type="button"
                          aria-expanded={isExpanded}
                          className="flex w-full cursor-pointer items-center justify-between border-0 bg-[var(--color-fill-1)] px-3 py-2 text-left transition-colors hover:bg-[var(--color-fill-2)]"
                          onClick={() => toggleGroupExpand(group.id)}
                        >
                          <div className="flex items-center gap-2 min-w-0">
                            <span className="truncate text-[13px] font-medium text-[var(--color-text-1)]">
                              {group.path || group.name}
                            </span>
                            <span className={orgKindChipClass(orgKindOf(group.sync_source, group.is_virtual), 'field')}>
                              {group.sync_source != null
                                ? t('system.user.detail.syncedGroup')
                                : group.is_virtual
                                  ? t('system.user.detail.virtualGroup')
                                  : t('system.user.detail.normalGroup')}
                            </span>
                          </div>
                          <RightOutlined
                            aria-hidden
                            className={`text-xs text-[var(--color-text-4)] transition-transform duration-200 ${
                              isExpanded ? 'rotate-90' : ''
                            }`}
                          />
                        </button>

                        {isExpanded && (
                          <div className="border-t border-[var(--color-border-2)] bg-[var(--color-bg)] px-2.5 pb-2.5 pt-2">
                            {rules.length === 0 ? (
                              <div className="px-1 py-0.5 text-[13px] text-[var(--color-text-3)]">
                                {t('system.user.form.unspecifiedRuleDefaultAll', '未指定规则，默认全部数据')}
                              </div>
                            ) : (
                              <div className="overflow-hidden rounded border border-[var(--color-border-2)]">
                                <div className="grid grid-cols-[12rem_minmax(0,1fr)] border-b border-[var(--color-border-2)] bg-[var(--color-fill-1)] px-2.5 py-1.5 text-xs font-medium text-[var(--color-text-2)]">
                                  <span className="pr-3 text-center">{t('system.permission.app')}</span>
                                  <span>{t('system.permission.dataPermission')}</span>
                                </div>
                                <div className="grid grid-cols-[12rem_minmax(0,1fr)] bg-[var(--color-bg)] px-2.5 text-[13px] text-[var(--color-text-1)]">
                                  {groupByApp(rules).map((appGroup, groupIndex, appGroups) => {
                                    const isLastGroup = groupIndex === appGroups.length - 1;
                                    return (
                                      <Fragment key={appGroup.app || 'unknown-app'}>
                                        <div
                                          className={`flex min-w-0 items-center justify-center py-1.5 pr-3 ${
                                            isLastGroup ? '' : 'border-b border-[var(--color-border-2)]'
                                          }`}
                                          style={{ gridRow: `span ${appGroup.items.length}` }}
                                        >
                                          <span className="truncate">{appLabel(appGroup.app)}</span>
                                        </div>
                                        {appGroup.items.map((rule, ruleIndex) => {
                                          const isLastRow = isLastGroup && ruleIndex === appGroup.items.length - 1;
                                          return (
                                            <div
                                              key={rule.id}
                                              className={`flex min-w-0 flex-col justify-center gap-0.5 py-1.5 ${
                                                isLastRow ? '' : 'border-b border-[var(--color-border-2)]'
                                              }`}
                                            >
                                              <span className="truncate">{rule.name}</span>
                                              {ruleRangeParts[rule.id] ? (
                                                <div className="text-xs text-[var(--color-text-3)]">
                                                  <RuleRangeSummary
                                                    parts={ruleRangeParts[rule.id]}
                                                    rules={ruleRangeRules[rule.id]}
                                                    emptyText={t('system.permission.noGrantScope', '未配置授权范围')}
                                                  />
                                                </div>
                                              ) : ruleRangeFailedIds.includes(Number(rule.id)) ? (
                                                <div className="text-xs text-[var(--color-danger)]">
                                                  {t('system.permission.ruleDetailLoadFailed', '规则详情加载失败')}
                                                </div>
                                              ) : null}
                                            </div>
                                          );
                                        })}
                                      </Fragment>
                                    );
                                  })}
                                </div>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </CardSection>

            {/* 卡片 3：角色信息 */}
            <CardSection
              icon={<SafetyCertificateOutlined />}
              title={t('system.user.detail.roles')}
            >
              {detail.is_superuser ? (
                <span className={`inline-block px-2.5 py-1 ${USER_PRIMARY_CHIP}`}>
                  {t('system.user.form.superuser')}
                </span>
              ) : detail.is_auditor ? (
                <span className={`inline-block px-2.5 py-1 ${USER_PRIMARY_CHIP}`}>
                  {t('system.user.form.auditor')}
                </span>
              ) : (detail.effective_roles || []).length === 0 ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} />
              ) : (
                <div className="overflow-hidden rounded border border-[var(--color-border-2)]">
                  <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.2fr)] border-b border-[var(--color-border-2)] bg-[var(--color-fill-1)] text-xs font-medium text-[var(--color-text-2)]">
                    <span className="border-r border-[var(--color-border-2)] px-2.5 py-1.5 text-center">{t('system.permission.app')}</span>
                    <span className="border-r border-[var(--color-border-2)] px-2.5 py-1.5">{t('system.user.detail.roleName')}</span>
                    <span className="px-2.5 py-1.5">{t('system.user.detail.roleSource')}</span>
                  </div>
                  <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1.2fr)] bg-[var(--color-bg)] text-[13px]">
                    {roleAppGroups.map((appGroup, groupIndex) => {
                      const isLastGroup = groupIndex === roleAppGroups.length - 1;
                      return (
                        <Fragment key={appGroup.app || 'unknown-app'}>
                          <div
                            className={`flex min-w-0 items-center justify-center border-r border-[var(--color-border-2)] px-2.5 py-1.5 text-[var(--color-text-1)] ${
                              isLastGroup ? '' : 'border-b'
                            }`}
                            style={{ gridRow: `span ${appGroup.items.length}` }}
                          >
                            <span className="truncate">{appLabel(appGroup.app)}</span>
                          </div>
                          {appGroup.items.map((role, roleIndex) => {
                            const isLastRow = isLastGroup && roleIndex === appGroup.items.length - 1;
                            return (
                              <Fragment key={role.id}>
                                <div className={`flex min-w-0 items-center border-r border-[var(--color-border-2)] px-2.5 py-1.5 ${isLastRow ? '' : 'border-b'}`}>
                                  <span className={`${USER_PRIMARY_CHIP} inline-block max-w-full truncate`}>
                                    {moduleRoleLabel(role.name, t, appLabel(appGroup.app))}
                                  </span>
                                </div>
                                <div className={`flex min-w-0 flex-wrap items-center gap-1 px-2.5 py-1.5 ${isLastRow ? '' : 'border-b border-[var(--color-border-2)]'}`}>
                                  {role.sources.map((source, idx) => {
                                    if (source.kind === 'direct') {
                                      return (
                                        <span key={`direct-${idx}`} className={USER_PRIMARY_CHIP}>
                                          {t('system.user.detail.directGrant')}
                                        </span>
                                      );
                                    }
                                    const matchedGroup = source.group_id == null
                                      ? undefined
                                      : (detail.groups || []).find((group) => group.id === source.group_id);
                                    const groupLabel = matchedGroup?.path || matchedGroup?.name || source.group_name;
                                    const inheritText = groupLabel
                                      ? t('system.user.detail.groupInheritFrom', 'Inherited from {group}', { group: groupLabel })
                                      : t('system.user.detail.groupInherit');
                                    return (
                                      <span
                                        key={`group-${source.group_id ?? source.group_name ?? idx}`}
                                        className={USER_INHERIT_CHIP}
                                        title={inheritText}
                                      >
                                        {inheritText}
                                      </span>
                                    );
                                  })}
                                </div>
                              </Fragment>
                            );
                          })}
                        </Fragment>
                      );
                    })}
                  </div>
                </div>
              )}
            </CardSection>
          </div>
      )}
    </Drawer>
  );
};

export default UserDetailDrawer;
