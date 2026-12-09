'use client';

import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Empty, Modal, Spin, Tabs, Tooltip, message } from 'antd';
import type { DataNode as TreeDataNode } from 'antd/lib/tree';
import type { ColumnsType } from 'antd/es/table';
import { useTranslation } from '@/utils/i18n';
import { useClientData } from '@/context/client';
import CustomTable from '@/components/custom-table';
import { useRoleApi } from '@/app/system-manager/api/application';
import { clientsForRoleTree, flattenTreeSelectNodes, type TreeSelectNode } from '@/app/system-manager/utils/userFormUtils';
import { transformPermissionRulesForApi } from '@/app/system-manager/utils/permissionTreeUtils';
import { buildModulesMap, type ModuleItem } from '@/app/system-manager/constants/application';
import type { RuleAssignments } from '@/app/system-manager/utils/ruleAssignments';
import { describeRuleRange, moduleDisplayNames } from '@/app/system-manager/utils/ruleRange';
import type { DataItem, PermissionFormValues } from '@/app/system-manager/types/permission';
import UserRuleFormModal from './userRuleFormModal';
import PermissionModal from './permissionModal';
import {
  USER_INSTANCE_ACTION_COL_WIDTH,
  USER_INSTANCE_APP_COL_WIDTH,
  USER_INSTANCE_RANGE_COL_WIDTH,
  USER_INSTANCE_RULE_COL_WIDTH,
  USER_INSTANCE_TABLE_BODY_HEIGHT,
  USER_NEUTRAL_CHIP,
  USER_PRIMARY_CHIP,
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

const DATA_RULE_PAGE_SIZE = 200;

interface InstanceRow {
  key: string;
  app: string;
  appLabel: string;
  rangeText: string;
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
  const { t } = useTranslation();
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
  const [orgRules, setOrgRules] = useState<OrgDataRule[]>([]);
  const [rulesLoading, setRulesLoading] = useState(
    () => Boolean((focusOrgId || orgs[0]?.id) && canViewRules),
  );
  const [pickOpen, setPickOpen] = useState(false);
  const [formOpen, setFormOpen] = useState(false);
  const [formMode, setFormMode] = useState<'create' | 'preview' | 'edit'>('create');
  const [formApp, setFormApp] = useState('');
  const [previewRule, setPreviewRule] = useState<DataItem | null>(null);
  const [createLoading, setCreateLoading] = useState(false);
  const [moduleLabelsByApp, setModuleLabelsByApp] = useState<Record<string, Record<string, string>>>({});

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

  useEffect(() => {
    if (!activeOrgId || !canViewRules) {
      setOrgRules([]);
      setRulesLoading(false);
      return;
    }
    let cancelled = false;
    setRulesLoading(true);
    getGroupDataRuleRef.current({ params: { group_id: activeOrgId, page: 1, page_size: DATA_RULE_PAGE_SIZE } })
      .then((data: unknown) => {
        if (!cancelled) {
          setOrgRules(asRuleList(data));
        }
      })
      .catch(() => {
        if (!cancelled) {
          setOrgRules([]);
        }
      })
      .finally(() => {
        if (!cancelled) {
          setRulesLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [activeOrgId, canViewRules]);

  const assignedApps = ruleAssignments[activeOrgId] ?? {};
  const listedApps = Object.keys(assignedApps);
  const listedAppsKey = listedApps.slice().sort().join('\0');

  useEffect(() => {
    if (!listedAppsKey) {
      return;
    }
    let cancelled = false;
    const apps = listedAppsKey.split('\0');
    Promise.all(apps.map(async (app) => {
      try {
        const modules = await getAppModulesRef.current({ params: { app } }) as ModuleItem[];
        return [app, moduleDisplayNames(modules)] as const;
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
  }, [listedAppsKey]);
  const activeOrgName = orgs.find((org) => org.id === activeOrgId)?.name || activeOrgId;

  const ruleById = (id: number) => orgRules.find((rule) => Number(rule.id) === id);

  const currentRuleMap = useMemo(() => {
    const next: Record<string, number> = {};
    for (const app of Object.keys(assignedApps)) {
      const ruleId = assignedApps[app][0];
      if (ruleId) {
        next[app] = ruleId;
      }
    }
    return next;
  }, [assignedApps]);

  const pickNode = useMemo<TreeDataNode>(() => ({
    key: activeOrgId,
    title: activeOrgName,
  }), [activeOrgId, activeOrgName]);

  const fetchRulesForModal = async ({ params }: { params: { group_id: string } }) => {
    const data = await getGroupDataRule({
      params: { group_id: params.group_id, page: 1, page_size: DATA_RULE_PAGE_SIZE },
    });
    return asRuleList(data);
  };

  const openCreate = (app: string) => {
    setFormApp(app);
    setFormMode('create');
    setPreviewRule(null);
    setFormOpen(true);
  };

  const openEdit = (record: InstanceRow) => {
    if (!record.current) {
      return;
    }
    setFormApp(record.app);
    setFormMode('edit');
    setPreviewRule(record.current);
    setFormOpen(true);
  };

  const persistRule = async (
    values: { name: string; description: string; app: string; permissionRule: Record<string, unknown> },
  ) => {
    const targetApp = values.app || formApp;
    const modules = buildModulesMap(await getAppModules({ params: { app: targetApp } }));
    const payload = {
      name: values.name,
      description: values.description,
      group_id: activeOrgId,
      group_name: activeOrgName,
      app: targetApp,
      rules: transformPermissionRulesForApi(values.permissionRule, modules),
    };
    if (formMode === 'edit' && previewRule?.id != null) {
      await updateGroupDataRule({
        id: previewRule.id,
        ...payload,
      });
      const data = await getGroupDataRule({
        params: { group_id: activeOrgId, page: 1, page_size: DATA_RULE_PAGE_SIZE },
      });
      setOrgRules(asRuleList(data));
      setFormOpen(false);
      message.success(t('system.user.form.ruleUpdatedImmediately'));
      return;
    }
    const created = await addGroupDataRule(payload);
    const newId = Number(created?.id);
    const data = await getGroupDataRule({
      params: { group_id: activeOrgId, page: 1, page_size: DATA_RULE_PAGE_SIZE },
    });
    setOrgRules(asRuleList(data));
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
      onOk: bindCreated,
    });
  };

  const namedCount = appOptions.filter((option) => (assignedApps[option.value] ?? []).length > 0).length;
  const unspecifiedCount = Math.max(appOptions.length - namedCount, 0);
  const activeOrg = orgs.find((org) => org.id === activeOrgId);
  const appLabelOf = (app: string) =>
    appOptions.find((option) => option.value === app)?.label || app;
  const dataSource = useMemo(
    () => listedApps.map((app): InstanceRow => {
      const ruleId = (assignedApps[app] ?? [])[0];
      const current = ruleId != null ? ruleById(ruleId) : undefined;
      return {
        key: app,
        app,
        appLabel: appLabelOf(app),
        rangeText: current ? describeRuleRange(current.rules, t, moduleLabelsByApp[app]) : '—',
        ruleId,
        ruleName: current?.name || (ruleId != null ? String(ruleId) : undefined),
        current,
      };
    }),
    [appOptions, assignedApps, listedApps, moduleLabelsByApp, orgRules, t],
  );

  return (
    <div className="flex flex-col gap-3">
      {orgs.length === 0 ? (
        <p className="m-0 text-xs text-[var(--color-text-3)]">{t('system.user.form.noJoinedOrganizations')}</p>
      ) : (
        <Tabs
          size="small"
          activeKey={activeOrgId}
          onChange={setActiveOrgId}
          tabBarExtraContent={
            <span className="text-xs text-[var(--color-text-3)]">
              {t('system.user.form.instanceRuleSummary', undefined, {
                unspecified: unspecifiedCount,
                named: namedCount,
              })}
            </span>
          }
          items={orgs.map((org) => ({
            key: org.id,
            label: org.name,
            children: org.id === activeOrgId ? (
          <div className="rounded-lg border border-[var(--color-border-2)] bg-[var(--color-bg)] p-3.5">
            <div className="mb-3 flex flex-wrap items-center gap-2">
              <div className="flex items-center gap-2">
                <span className="text-[14px] font-semibold leading-5 text-[var(--color-text-1)]">{activeOrgName}</span>
                {activeOrg?.syncSource != null ? (
                  <span className={`${USER_PRIMARY_CHIP} leading-5`}>{t('system.user.detail.syncedGroup')}</span>
                ) : activeOrg?.isVirtual ? (
                  <span className={`${USER_NEUTRAL_CHIP} leading-5`}>{t('system.user.detail.virtualGroup')}</span>
                ) : (
                  <span className={`${USER_NEUTRAL_CHIP} leading-5`}>{t('system.user.detail.normalGroup')}</span>
                )}
              </div>
              <span className="flex-1" />
              <Button
                type="link"
                className="h-auto p-0 text-[13px]"
                disabled={listedApps.length === 0}
                onClick={() => onApplyOrgRules(activeOrgId, {})}
              >
                {t('system.user.form.clearSelectedRules')}
              </Button>
              <Button
                type="link"
                className="h-auto p-0 text-[13px]"
                disabled={!canViewRules}
                onClick={() => setPickOpen(true)}
              >
                {t('system.user.form.pickExistingRule')}
              </Button>
              <Button
                type="link"
                className="h-auto p-0 text-[13px]"
                disabled={!canAddRules}
                onClick={() => openCreate('')}
              >
                {t('system.user.form.createRule')}
              </Button>
            </div>
            {!canViewRules && !canAddRules ? (
              <div className="text-xs text-[var(--color-text-3)]">{t('common.noAuth')}</div>
            ) : listedApps.length === 0 ? (
              <Spin spinning={rulesLoading}>
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description={t('system.user.form.unspecifiedRule')} />
              </Spin>
            ) : (
              <CustomTable
                size="small"
                pagination={false}
                autoScrollX={false}
                tableLayout="fixed"
                rowKey="key"
                loading={rulesLoading}
                scroll={{ y: USER_INSTANCE_TABLE_BODY_HEIGHT }}
                dataSource={dataSource}
                columns={[
                  {
                    title: t('system.permission.app'),
                    dataIndex: 'appLabel',
                    width: USER_INSTANCE_APP_COL_WIDTH,
                    render: (text: string) => (
                      <Tooltip title={text} getPopupContainer={() => document.body}>
                        <span className="block w-full truncate">{text}</span>
                      </Tooltip>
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
                        <Tooltip title={name} getPopupContainer={() => document.body}>
                          <button
                            type="button"
                            className="block w-full truncate border-0 bg-transparent p-0 text-left text-[13px] text-[var(--color-primary)]"
                            onClick={() => {
                              if (!record.current) {
                                return;
                              }
                              setFormApp(record.app);
                              setFormMode('preview');
                              setPreviewRule(record.current);
                              setFormOpen(true);
                            }}
                          >
                            {name}
                          </button>
                        </Tooltip>
                      );
                    },
                  },
                  {
                    title: t('system.user.form.ruleRange'),
                    dataIndex: 'rangeText',
                    width: USER_INSTANCE_RANGE_COL_WIDTH,
                    render: (text: string) => (
                      <Tooltip title={text} getPopupContainer={() => document.body}>
                        <span className="block w-full truncate">{text}</span>
                      </Tooltip>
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
                          {canEditRules ? (
                            <Button
                              type="link"
                              className="h-auto p-0 text-[13px]"
                              onClick={() => openEdit(record)}
                            >
                              {t('common.edit')}
                            </Button>
                          ) : null}
                          <Button
                            type="link"
                            className="h-auto p-0 text-[13px]"
                            onClick={() => onRemoveApp(activeOrgId, record.app)}
                          >
                            {t('system.user.form.unbindRule')}
                          </Button>
                        </div>
                      );
                    },
                  },
                ] as ColumnsType<InstanceRow>}
              />
            )}
          </div>
            ) : null,
          }))}
        />
      )}

      <PermissionModal
        visible={pickOpen}
        rules={currentRuleMap}
        node={pickNode}
        clientModules={appOptions.map((option) => option.value)}
        fetchGroupDataRule={fetchRulesForModal}
        onOk={(values: PermissionFormValues) => {
          const selections: Record<string, number> = {};
          values.permissions?.forEach((row) => {
            selections[row.app] = row.permission;
          });
          onApplyOrgRules(activeOrgId, selections);
          setPickOpen(false);
        }}
        onCancel={() => setPickOpen(false)}
        onCreateRule={canAddRules ? () => {
          setPickOpen(false);
          openCreate('');
        } : undefined}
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
