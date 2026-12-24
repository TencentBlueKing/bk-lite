'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Modal, message } from 'antd';
import EllipsisWithTooltip from '@/components/ellipsis-with-tooltip';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import type { ColumnsType } from 'antd/es/table';
import { useTranslation } from '@/utils/i18n';
import { useClientData } from '@/context/client';
import CustomTable from '@/components/custom-table';
import { useRoleApi } from '@/app/system-manager/api/application';
import { clientsForRoleTree, flattenTreeSelectNodes, type TreeSelectNode } from '@/app/system-manager/utils/userFormUtils';
import { buildRuleFields, type RuleFormSubmitValues } from '@/app/system-manager/hooks/useDataManagement';
import type { ModuleItem } from '@/app/system-manager/constants/application';
import type { RuleAssignments } from '@/app/system-manager/utils/ruleAssignments';
import { describeRuleRangeEntries, moduleDisplayParts, type CatalogNameParts, type RuleRangeEntry } from '@/app/system-manager/utils/ruleRange';
import { PERMISSION_STATIC_OVERLAY_Z_INDEX } from '@/app/system-manager/utils/permissionOverlay';
import RuleRangeSummary from '@/app/system-manager/components/application/ruleRangeSummary';
import type { DataItem, PermissionFormValues } from '@/app/system-manager/types/permission';
import UserRuleFormModal from './userRuleFormModal';
import PermissionModal from './permissionModal';
import CompactEmptyState from '@/components/compact-empty-state';
import {
  USER_INSTANCE_ACTION_COL_WIDTH,
  USER_INSTANCE_APP_COL_WIDTH,
  USER_INSTANCE_EMPTY,
  USER_INSTANCE_RANGE_COL_WIDTH,
  USER_INSTANCE_RULE_COL_WIDTH,
  orgKindChipClass,
  orgKindOf,
} from './userDrawerVisual';

interface UserInstancePermissionTabProps {
  selectedGroups: React.Key[];
  treeData: TreeSelectNode[];
  ruleAssignments: RuleAssignments;
  focusOrgId?: string;
  canViewRules: boolean;
  canAddRules: boolean;
  canEditRules: boolean;
  onReplaceApp: (orgId: string, app: string, ruleId: number) => void;
  onRemoveApp: (orgId: string, app: string) => void;
  onApplyOrgRules: (orgId: string, selections: Record<string, number>) => void;
}

type OrgDataRule = DataItem & { app?: string };

export function ruleReplaceConfirmConfig(
  t: (key: string, fallback?: string, options?: Record<string, string>) => string,
  newName: string,
  currentNames: string,
) {
  return {
    title: t('system.user.form.replaceRuleConfirmTitle'),
    content: t('system.user.form.replaceRuleConfirm', undefined, {
      newName,
      currentNames,
    }),
    centered: true,
  };
}

function asRuleList(data: unknown): OrgDataRule[] {
  if (Array.isArray(data)) {
    return data as OrgDataRule[];
  }
  if (data && typeof data === 'object' && Array.isArray((data as { items?: unknown }).items)) {
    return (data as { items: OrgDataRule[] }).items;
  }
  return [];
}

async function fetchRulesByIds(
  getGroupDataRule: (args: { params: Record<string, unknown> }) => Promise<unknown>,
  groupId: string,
  ids: Array<string | number>,
): Promise<OrgDataRule[]> {
  const unique = [...new Set(ids.map((id) => String(id)).filter(Boolean))];
  const rows: OrgDataRule[] = [];
  for (let index = 0; index < unique.length; index += 50) {
    const batch = unique.slice(index, index + 50);
    rows.push(...asRuleList(await getGroupDataRule({
      params: { group_id: groupId, ids: batch.join(',') },
    })));
  }
  return rows;
}

interface InstanceRow {
  key: string;
  app: string;
  appLabel: string;
  rangeParts: RuleRangeEntry[];
  ruleId?: number;
  ruleName?: string;
  current?: OrgDataRule;
}

const UserInstancePermissionTab: React.FC<UserInstancePermissionTabProps> = ({
  selectedGroups,
  treeData,
  ruleAssignments,
  focusOrgId,
  canViewRules,
  canAddRules,
  canEditRules,
  onReplaceApp,
  onRemoveApp,
  onApplyOrgRules,
}) => {
  const { t, locale } = useTranslation();
  const { clientData } = useClientData();
  const { getGroupDataRule, addGroupDataRule, updateGroupDataRule, getAppModules } = useRoleApi();
  const getGroupDataRuleRef = useRef(getGroupDataRule);
  getGroupDataRuleRef.current = getGroupDataRule;
  const getAppModulesRef = useRef(getAppModules);
  getAppModulesRef.current = getAppModules;
  const orgNodes = useMemo(() => flattenTreeSelectNodes(treeData), [treeData]);
  const orgs = useMemo(
    () => selectedGroups.map((id) => {
      const node = orgNodes.find((item) => String(item.key) === String(id));
      return {
        id: String(id),
        name: node?.title || String(id),
        isVirtual: node?.isVirtual === true,
        syncSource: node?.syncSource,
      };
    }),
    [orgNodes, selectedGroups],
  );
  const appOptions = useMemo(
    () => clientsForRoleTree(clientData).map((client) => ({
      value: client.name,
      label: client.display_name || client.name,
    })),
    [clientData],
  );

  const [activeOrgId, setActiveOrgId] = useState(focusOrgId || orgs[0]?.id || '');
  const [rulesByOrg, setRulesByOrg] = useState<Record<string, OrgDataRule[]>>({});
  const [rulesLoading, setRulesLoading] = useState(
    () => Boolean(canViewRules && orgs.length > 0),
  );
  const focusSectionRef = useRef<HTMLElement | null>(null);
  const [pickOpen, setPickOpen] = useState(false);
  const [pickOrgId, setPickOrgId] = useState('');
  const [formOpen, setFormOpen] = useState(false);
  const [formMode, setFormMode] = useState<'create' | 'preview' | 'edit'>('create');
  const [formApp, setFormApp] = useState('');
  const [previewRule, setPreviewRule] = useState<DataItem | null>(null);
  const [createLoading, setCreateLoading] = useState(false);
  const [moduleLabelsByApp, setModuleLabelsByApp] = useState<Record<string, Record<string, CatalogNameParts>>>({});

  useEffect(() => {
    if (focusOrgId) {
      setActiveOrgId(focusOrgId);
    }
  }, [focusOrgId]);

  useEffect(() => {
    if (orgs.length === 0) {
      setActiveOrgId('');
      return;
    }
    if (!orgs.some((org) => org.id === activeOrgId)) {
      setActiveOrgId(orgs[0].id);
    }
  }, [activeOrgId, orgs]);

  const orgIdsKey = orgs.map((org) => org.id).join('\0');

  useEffect(() => {
    if (!orgIdsKey || !canViewRules) {
      setRulesByOrg({});
      setRulesLoading(false);
      return;
    }
    let cancelled = false;
    setRulesLoading(true);
    const ids = orgIdsKey.split('\0');
    Promise.all(ids.map(async (orgId) => {
      try {
        const assignedIds = Object.values(ruleAssignments[orgId] ?? {}).flat().filter(Boolean);
        if (assignedIds.length === 0) {
          return [orgId, [] as OrgDataRule[]] as const;
        }
        const data = await fetchRulesByIds(getGroupDataRuleRef.current, orgId, assignedIds);
        return [orgId, data] as const;
      } catch {
        return [orgId, [] as OrgDataRule[]] as const;
      }
    })).then((entries) => {
      if (!cancelled) {
        setRulesByOrg(Object.fromEntries(entries));
      }
    }).finally(() => {
      if (!cancelled) {
        setRulesLoading(false);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [orgIdsKey, canViewRules, ruleAssignments]);

  useEffect(() => {
    if (!focusOrgId) {
      return;
    }
    focusSectionRef.current?.scrollIntoView({ block: 'nearest' });
  }, [focusOrgId, orgIdsKey]);

  const listedAppsKey = orgs
    .flatMap((org) => Object.keys(ruleAssignments[org.id] ?? {}))
    .filter((app, index, apps) => apps.indexOf(app) === index)
    .sort()
    .join('\0');

  useEffect(() => {
    if (!listedAppsKey) {
      return;
    }
    let cancelled = false;
    const apps = listedAppsKey.split('\0');
    Promise.all(apps.map(async (app) => {
      try {
        const modules = await getAppModulesRef.current({
          params: { app },
          suppressErrorNotification: true,
        }) as ModuleItem[];
        return [app, moduleDisplayParts(modules, { app, t })] as const;
      } catch {
        return [app, {}] as const;
      }
    })).then((entries) => {
      if (!cancelled) {
        setModuleLabelsByApp((prev) => ({ ...prev, ...Object.fromEntries(entries) }));
      }
    });
    return () => {
      cancelled = true;
    };
  }, [listedAppsKey, locale]);
  const activeOrgName = orgs.find((org) => org.id === activeOrgId)?.name || activeOrgId;

  const assignedApps = ruleAssignments[activeOrgId] ?? {};
  const ruleById = (id: number) => (rulesByOrg[activeOrgId] ?? []).find((rule) => Number(rule.id) === id);
  const pickAssignments = ruleAssignments[pickOrgId] ?? {};
  const currentRuleMap = useMemo(() => {
    const next: Record<string, number> = {};
    Object.keys(pickAssignments).forEach((app) => {
      const ruleId = pickAssignments[app][0];
      if (ruleId) {
        next[app] = ruleId;
      }
    });
    return next;
  }, [pickAssignments]);
  const pickOrgName = orgs.find((org) => org.id === pickOrgId)?.name || pickOrgId;
  const pickNode = useMemo<TreeDataNode>(() => ({
    key: pickOrgId,
    title: pickOrgName,
  }), [pickOrgId, pickOrgName]);

  const fetchRulesForModal = async ({ params }: { params: { group_id: string; page?: number; page_size?: number; search?: string; app?: string; ids?: string } }) => {
    return getGroupDataRule({
      params: {
        group_id: params.group_id,
        ...(params.ids ? { ids: params.ids } : {
          page: params.page || 1,
          page_size: params.page_size || 20,
        }),
        ...(params.search ? { search: params.search } : {}),
        ...(params.app ? { app: params.app } : {}),
      },
    });
  };

  const openCreate = (orgId: string, app: string) => {
    setActiveOrgId(orgId);
    setFormApp(app);
    setFormMode('create');
    setPreviewRule(null);
    setFormOpen(true);
  };

  const persistRule = async (values: RuleFormSubmitValues) => {
    const targetApp = values.app || formApp;
    const payload = {
      name: values.name,
      description: values.description,
      group_id: activeOrgId,
      group_name: activeOrgName,
      app: targetApp,
      ...await buildRuleFields(values, targetApp, activeOrgId, formMode === 'edit' ? previewRule : null, getAppModules),
    };
    if (formMode === 'edit' && previewRule?.id != null) {
      await updateGroupDataRule({
        id: previewRule.id,
        ...payload,
      });
      const assignedIds = Object.values(assignedApps).flat().filter(Boolean);
      const data = assignedIds.length
        ? await fetchRulesByIds(getGroupDataRule, activeOrgId, assignedIds)
        : [];
      setRulesByOrg((prev) => ({ ...prev, [activeOrgId]: data }));
      setFormOpen(false);
      message.success(t('system.user.form.ruleUpdatedImmediately'));
      return;
    }
    const created = await addGroupDataRule(payload);
    const newId = Number(created?.id);
    const assignedIds = [...Object.values(assignedApps).flat().filter(Boolean), newId].filter((id) => !Number.isNaN(Number(id)));
    const data = assignedIds.length
      ? await fetchRulesByIds(getGroupDataRule, activeOrgId, assignedIds)
      : [];
    setRulesByOrg((prev) => ({ ...prev, [activeOrgId]: data }));
    setFormOpen(false);
    if (Number.isNaN(newId)) {
      return;
    }
    const bindCreated = () => {
      onReplaceApp(activeOrgId, targetApp, newId);
      message.success(t('system.user.form.ruleCreatedTakesEffectOnSave'));
    };
    const currentIds = assignedApps[targetApp] ?? [];
    if (currentIds.length === 0) {
      bindCreated();
      return;
    }
    const currentNames = currentIds
      .map((id) => ruleById(id)?.name || String(id))
      .join(', ');
    Modal.confirm({
      ...ruleReplaceConfirmConfig(t, values.name || String(newId), currentNames),
      zIndex: PERMISSION_STATIC_OVERLAY_Z_INDEX,
      onOk: bindCreated,
    });
  };

  const orgKindLabel = (org: (typeof orgs)[number]) => {
    if (org.syncSource != null) {
      return t('system.user.detail.syncedGroup');
    }
    if (org.isVirtual) {
      return t('system.user.detail.virtualGroup');
    }
    return t('system.user.detail.normalGroup');
  };
  const appLabelOf = (app: string) =>
    appOptions.find((option) => option.value === app)?.label || app;
  const rowsFor = (orgId: string): InstanceRow[] => {
    const assigned = ruleAssignments[orgId] ?? {};
    const rules = rulesByOrg[orgId] ?? [];
    return Object.keys(assigned).map((app) => {
      const ruleId = assigned[app][0];
      const current = ruleId != null ? rules.find((rule) => Number(rule.id) === ruleId) : undefined;
      return {
        key: app,
        app,
        appLabel: appLabelOf(app),
        rangeParts: current ? describeRuleRangeEntries(current.rules, t, moduleLabelsByApp[app]) : [],
        ruleId,
        ruleName: current?.name || (ruleId != null ? String(ruleId) : undefined),
        current,
      };
    });
  };
  const columnsFor = (orgId: string): ColumnsType<InstanceRow> => [
    {
      title: t('system.permission.app'),
      dataIndex: 'appLabel',
      width: USER_INSTANCE_APP_COL_WIDTH,
      render: (text: string) => (
        <EllipsisWithTooltip
          text={text}
          className="w-full truncate"
          getPopupContainer={() => document.body}
        />
      ),
    },
    {
      title: t('system.user.form.rule'),
      dataIndex: 'ruleName',
      width: USER_INSTANCE_RULE_COL_WIDTH,
      render: (_: unknown, record: InstanceRow) => {
        if (record.ruleId == null) {
          return t('system.user.form.unspecifiedRule');
        }
        const name = record.ruleName || String(record.ruleId);
        return (
          <button
            type="button"
            className="block w-full min-w-0 cursor-pointer border-0 bg-transparent p-0 text-left"
            onClick={() => {
              if (!record.current) {
                return;
              }
              setActiveOrgId(orgId);
              setFormApp(record.app);
              setFormMode('preview');
              setPreviewRule(record.current);
              setFormOpen(true);
            }}
          >
            <EllipsisWithTooltip
              text={name}
              className="w-full truncate text-[13px] text-[var(--color-primary)]"
              getPopupContainer={() => document.body}
            />
          </button>
        );
      },
    },
    {
      title: t('system.user.form.ruleRange'),
      dataIndex: 'rangeParts',
      width: USER_INSTANCE_RANGE_COL_WIDTH,
      render: (rangeParts: RuleRangeEntry[], record: InstanceRow) => (
        record.ruleId == null ? '—' : (
          <RuleRangeSummary
            parts={rangeParts || []}
            rules={record.current?.rules}
            emptyText={t('system.permission.noGrantScope', '未配置授权范围')}
          />
        )
      ),
    },
    {
      title: t('system.permission.actions'),
      key: 'action',
      width: USER_INSTANCE_ACTION_COL_WIDTH,
      render: (_: unknown, record: InstanceRow) => {
        if (record.ruleId == null) {
          return null;
        }
        return (
          <div className="flex items-center gap-2">
            <Button
              type="link"
              danger
              className="h-auto p-0 text-[13px]"
              onClick={() => onRemoveApp(orgId, record.app)}
            >
              {t('system.user.form.unbindRule')}
            </Button>
          </div>
        );
      },
    },
  ];

  return (
    <div className="flex flex-col gap-3">
      {orgs.length === 0 ? (
        <div className="flex min-h-[440px] items-center justify-center">
          <CompactEmptyState description={t('system.user.form.noJoinedOrganizations')} />
        </div>
      ) : (
        <div>
          {orgs.map((org) => {
            const rows = rowsFor(org.id);
            const focused = focusOrgId === org.id;
            const orgActions = (
              <div className="ml-auto flex shrink-0 items-center gap-4">
                <Button
                  type="link"
                  disabled={!canViewRules && !canAddRules}
                  className="h-auto p-0 text-[13px]"
                  onClick={() => {
                    setActiveOrgId(org.id);
                    setPickOrgId(org.id);
                    setPickOpen(true);
                  }}
                >
                  {t('system.user.form.pickExistingRule')}
                </Button>
                {canAddRules ? (
                  <Button
                    type="link"
                    className="inline-flex h-auto items-center !gap-1 p-0 text-[13px]"
                    onClick={() => openCreate(org.id, '')}
                  >
                    <svg viewBox="0 0 12 12" className="h-3 w-3 shrink-0" aria-hidden>
                      <path d="M6 1.25v9.5M1.25 6h9.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
                    </svg>
                    {t('system.user.form.createRule')}
                  </Button>
                ) : null}
                {rows.length > 0 ? (
                  <Button
                    type="link"
                    danger
                    className="h-auto p-0 text-[13px]"
                    onClick={() => onApplyOrgRules(org.id, {})}
                  >
                    {t('system.user.form.clearSelectedRules')}
                  </Button>
                ) : null}
              </div>
            );
            return (
              <section
                key={org.id}
                ref={focused ? focusSectionRef : undefined}
                className="scroll-mt-2 py-3"
              >
                <div className="mb-2 flex min-h-7 min-w-0 items-center gap-2">
                  <span className="min-w-0 truncate text-sm font-medium leading-5 text-[var(--color-text-1)]">{org.name}</span>
                  <span className={orgKindChipClass(orgKindOf(org.syncSource, org.isVirtual))}>
                    {orgKindLabel(org)}
                  </span>
                  {orgActions}
                </div>
                {!canViewRules && !canAddRules ? (
                  <div className="mt-2 text-[13px] leading-5 text-[var(--color-text-3)]">{t('common.noAuth')}</div>
                ) : rows.length === 0 ? (
                  <p className={USER_INSTANCE_EMPTY}>{t('system.user.form.unspecifiedRuleDefaultAll')}</p>
                ) : (
                  <div className="mt-2">
                    <CustomTable
                      size="small"
                      pagination={false}
                      autoScrollX={false}
                      tableLayout="fixed"
                      rowKey="key"
                      loading={rulesLoading}
                      dataSource={rows}
                      columns={columnsFor(org.id)}
                    />
                  </div>
                )}
              </section>
            );
          })}
        </div>
      )}

      <PermissionModal
        visible={pickOpen}
        rules={currentRuleMap}
        node={pickNode}
        clientModules={appOptions.map((option) => option.value)}
        fetchGroupDataRule={fetchRulesForModal}
        onCreate={canAddRules ? (app) => {
          const orgId = pickOrgId;
          setPickOpen(false);
          openCreate(orgId, app || '');
        } : undefined}
        onOk={(values: PermissionFormValues) => {
          const selections: Record<string, number> = {};
          values.permissions?.forEach((row) => {
            selections[row.app] = row.permission;
          });
          onApplyOrgRules(pickOrgId, selections);
          setPickOpen(false);
        }}
        onCancel={() => setPickOpen(false)}
      />

      <UserRuleFormModal
        open={formOpen}
        mode={formMode}
        app={formApp}
        orgId={activeOrgId}
        orgName={activeOrgName}
        appOptions={appOptions}
        rule={previewRule}
        confirmLoading={createLoading}
        onCancel={() => setFormOpen(false)}
        onEdit={canEditRules ? () => setFormMode('edit') : undefined}
        onCreate={async (values) => {
          setCreateLoading(true);
          try {
            await persistRule(values);
          } catch {
            message.error(formMode === 'edit' ? t('common.updateFail') : t('common.addFail'));
          } finally {
            setCreateLoading(false);
          }
        }}
      />
    </div>
  );
};

export default UserInstancePermissionTab;
