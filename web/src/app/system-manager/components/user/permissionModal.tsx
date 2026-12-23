import React, { useEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Button, Form, Input, Select } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import { useClientData } from '@/context/client';
import OperateModal from '@/components/operate-modal';
import CustomTable from '@/components/custom-table';
import { useRoleApi } from '@/app/system-manager/api/application';
import {
  AppPermission,
  GroupDataRuleOption,
  PermissionModalProps,
  PermissionFormValues,
} from '@/app/system-manager/types/permission';

const RULE_PAGE_SIZE = 20;

function parseRulePage(data: unknown): { items: GroupDataRuleOption[]; count: number } {
  if (Array.isArray(data)) {
    return { items: data as GroupDataRuleOption[], count: data.length };
  }
  if (data && typeof data === 'object' && Array.isArray((data as { items?: unknown }).items)) {
    const page = data as { items: GroupDataRuleOption[]; count?: number };
    return { items: page.items, count: Number(page.count ?? page.items.length) };
  }
  return { items: [], count: 0 };
}

function mergeRule(rows: GroupDataRuleOption[], extra?: GroupDataRuleOption | null): GroupDataRuleOption[] {
  if (!extra) {
    return rows;
  }
  if (rows.some((item) => Number(item.id) === Number(extra.id))) {
    return rows;
  }
  return [extra, ...rows];
}

const PermissionModal: React.FC<PermissionModalProps> = ({
  visible,
  rules = {},
  node,
  onOk,
  onCancel,
  onCreate,
  clientModules: injectedClientModules,
  fetchGroupDataRule: injectedFetchGroupDataRule,
}) => {
  const { t, locale } = useTranslation();
  const [form] = Form.useForm<PermissionFormValues>();
  const { clientData } = useClientData();
  const { getGroupDataRule } = useRoleApi();

  const [appDataPermissions, setAppDataPermissions] = useState<{ [key: string]: GroupDataRuleOption[] }>({});
  const [selectedRules, setSelectedRules] = useState<{ [key: string]: GroupDataRuleOption }>({});
  const [appRulePage, setAppRulePage] = useState<{ [key: string]: { page: number; total: number; search: string } }>({});
  const [appData, setAppData] = useState<AppPermission[]>([]);
  const [appLoadingStates, setAppLoadingStates] = useState<{ [key: string]: boolean }>({});
  const [openApp, setOpenApp] = useState<string | null>(null);
  const fetchSeqRef = useRef(0);
  const searchSeqRef = useRef<Record<string, number>>({});

  const clientModules = useMemo(
    () => injectedClientModules
      ?? clientData.filter(client => client.name !== 'ops-console').map(client => client.name),
    [clientData, injectedClientModules]
  );
  const fetchGroupDataRule = injectedFetchGroupDataRule ?? getGroupDataRule;

  useEffect(() => {
    if (visible && node) {
      fetchAllAppDataRules();
      form.setFieldsValue({
        groupName: typeof node?.title === 'string' ? node.title : ''
      });

      const newAppData = clientModules.map((item, index) => {
        let permission = 0;
        const ruleValue = rules[item];

        if (Array.isArray(ruleValue)) {
          permission = ruleValue.find(val => val !== 0) || 0;
        } else if (typeof ruleValue === 'number') {
          permission = ruleValue;
        } else {
          permission = 0;
        }

        return {
          key: index.toString(),
          app: item,
          permission: permission,
        };
      });

      setAppData(newAppData);
    }
  }, [visible, node, rules, form, clientModules, locale]);

  const loadSelectedRule = async (app: string, selectedId: number, groupId: string) => {
    const selectedData = await fetchGroupDataRule({
      params: { group_id: groupId, ids: String(selectedId) },
    });
    const selectedRows = parseRulePage(selectedData).items.filter((permission) => !permission.app || permission.app === app);
    return selectedRows[0] || null;
  };

  const loadAppRules = async (app: string, groupId: string, page: number, search: string, selectedId?: number) => {
    const pageData = await fetchGroupDataRule({
      params: {
        group_id: groupId,
        app,
        page,
        page_size: RULE_PAGE_SIZE,
        ...(search ? { search } : {}),
      },
    });
    const parsed = parseRulePage(pageData);
    const pageRows = parsed.items.filter((permission) => !permission.app || permission.app === app);
    let selected = selectedId
      ? pageRows.find((item) => Number(item.id) === Number(selectedId)) || null
      : null;
    if (selectedId && !selected) {
      selected = await loadSelectedRule(app, selectedId, groupId);
    }
    return {
      rows: mergeRule(pageRows, selected),
      selected,
      total: parsed.count,
    };
  };

  const fetchAllAppDataRules = async () => {
    if (!node?.key) return;

    const seq = fetchSeqRef.current + 1;
    fetchSeqRef.current = seq;
    const initialLoadingStates = clientModules.reduce((acc, app) => {
      acc[app] = true;
      return acc;
    }, {} as { [key: string]: boolean });
    setAppLoadingStates(initialLoadingStates);

    try {
      const groupedPermissions: { [key: string]: GroupDataRuleOption[] } = {};
      const nextSelected: { [key: string]: GroupDataRuleOption } = {};
      const nextPages: { [key: string]: { page: number; total: number; search: string } } = {};
      clientModules.forEach(app => {
        groupedPermissions[app] = [];
      });
      await Promise.all(clientModules.map(async (app) => {
        const selectedId = Number(rules[app] || 0) || undefined;
        const loaded = await loadAppRules(app, node.key.toString(), 1, '', selectedId);
        groupedPermissions[app] = loaded.rows;
        if (loaded.selected) {
          nextSelected[app] = loaded.selected;
        }
        nextPages[app] = { page: 1, total: loaded.total, search: '' };
      }));
      if (seq !== fetchSeqRef.current) {
        return;
      }

      setAppDataPermissions(groupedPermissions);
      setSelectedRules(nextSelected);
      setAppRulePage(nextPages);
    } catch (error) {
      console.error('Failed to fetch group data rules:', error);
      if (seq !== fetchSeqRef.current) {
        return;
      }
      const emptyPermissions = clientModules.reduce((acc, app) => {
        acc[app] = [];
        return acc;
      }, {} as { [key: string]: GroupDataRuleOption[] });
      setAppDataPermissions(emptyPermissions);
      setSelectedRules({});
      setAppRulePage({});
    } finally {
      if (seq === fetchSeqRef.current) {
        const clearedLoadingStates = clientModules.reduce((acc, app) => {
          acc[app] = false;
          return acc;
        }, {} as { [key: string]: boolean });
        setAppLoadingStates(clearedLoadingStates);
      }
    }
  };

  const refreshAppRules = async (app: string, page: number, search: string) => {
    if (!node?.key) {
      return;
    }
    const seq = (searchSeqRef.current[app] || 0) + 1;
    searchSeqRef.current[app] = seq;
    try {
      const selectedId = Number(appData.find((item) => item.app === app)?.permission || 0) || undefined;
      const loaded = await loadAppRules(app, String(node.key), page, search, selectedId);
      if (searchSeqRef.current[app] !== seq) {
        return;
      }
      setAppDataPermissions((prev) => ({ ...prev, [app]: loaded.rows }));
      if (loaded.selected) {
        setSelectedRules((prev) => ({ ...prev, [app]: loaded.selected as GroupDataRuleOption }));
      }
      setAppRulePage((prev) => ({ ...prev, [app]: { page, total: loaded.total, search } }));
    } catch {
      // Keep the previous page when a later search or page request fails.
    }
  };

  const columns = [
    {
      title: t('system.permission.app'),
      dataIndex: 'app',
      key: 'app',
      width: 150,
      render: (app: string) => clientData.find((client) => client.name === app)?.display_name || app,
    },
    {
      title: t('system.permission.dataPermission'),
      dataIndex: 'permission',
      key: 'permission',
      render: (_text: unknown, record: AppPermission, index: number) => {
        const options: Array<{ value: number; label: React.ReactNode }> = [
          { value: 0, label: t('system.permission.fullPermission') }
        ];

        const currentAppPermissions = mergeRule(appDataPermissions[record.app] || [], selectedRules[record.app]);
        currentAppPermissions.forEach(({ id, name }) => {
          options.push({ value: Number(id), label: name });
        });

        const isAppLoading = appLoadingStates[record.app] || false;
        const currentPermission = appData[index]?.permission ?? 0;
        const pageState = appRulePage[record.app] || { page: 1, total: currentAppPermissions.length, search: '' };
        const pageCount = Math.max(1, Math.ceil(pageState.total / RULE_PAGE_SIZE));

        return (
          <Select
            key={`${record.app}-${currentPermission}`}
            value={currentPermission}
            className="w-full"
            options={options}
            loading={isAppLoading}
            disabled={isAppLoading}
            showSearch
            filterOption={false}
            placeholder={t('common.select')}
            onSearch={(value) => {
              void refreshAppRules(record.app, 1, value.trim());
            }}
            open={openApp === record.app}
            onOpenChange={(open) => setOpenApp(open ? record.app : null)}
            onChange={(value: number) => {
              setAppData(prevData => {
                const newData = [...prevData];
                if (newData[index]) {
                  newData[index] = { ...newData[index], permission: value };
                }
                return newData;
              });
              const picked = currentAppPermissions.find((item) => Number(item.id) === Number(value));
              if (picked) {
                setSelectedRules((prev) => ({ ...prev, [record.app]: picked }));
              }
              setOpenApp(null);
            }}
            popupRender={(menu) => (
              <div>
                {menu}
                {pageCount > 1 ? (
                  <div className="flex items-center justify-between border-t border-[var(--color-border)] px-2 py-1 text-[12px] text-[var(--color-text-2)]">
                    <Button
                      type="link"
                      size="small"
                      disabled={pageState.page <= 1}
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => { void refreshAppRules(record.app, pageState.page - 1, pageState.search); }}
                    >
                      {t('system.permission.prevRulePage', '上一页')}
                    </Button>
                    <span>
                      {t('system.permission.rulePageStatus', '{page} / {total}', {
                        page: String(pageState.page),
                        total: String(pageCount),
                      })}
                    </span>
                    <Button
                      type="link"
                      size="small"
                      disabled={pageState.page >= pageCount}
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => { void refreshAppRules(record.app, pageState.page + 1, pageState.search); }}
                    >
                      {t('system.permission.nextRulePage', '下一页')}
                    </Button>
                  </div>
                ) : null}
                {onCreate ? (
                  <div className="border-t border-[var(--color-border)] px-2 py-1">
                    <Button
                      type="link"
                      size="small"
                      icon={<PlusOutlined />}
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => {
                        flushSync(() => setOpenApp(null));
                        onCreate(record.app);
                      }}
                    >
                      {t('system.user.form.createRule')}
                    </Button>
                  </div>
                ) : null}
              </div>
            )}
          />
        );
      },
    },
  ];

  const isAnyAppLoading = Object.values(appLoadingStates).some(loading => loading);

  const handleOk = () => {
    form.validateFields().then((values: PermissionFormValues) => {
      onOk({ ...values, permissions: appData });
    });
  };

  const handleCancel = () => {
    fetchSeqRef.current += 1;
    form.resetFields();
    setAppData([]);
    setAppDataPermissions({});
    setSelectedRules({});
    setAppRulePage({});
    setAppLoadingStates({});
    setOpenApp(null);
    onCancel();
  };

  return (
    <OperateModal
      title={t('system.permission.setDataPermission')}
      open={visible}
      onOk={handleOk}
      onCancel={handleCancel}
      destroyOnClose
      confirmLoading={isAnyAppLoading}
      width="min(550px, calc(100vw - 32px))"
      styles={{ body: { overflowY: 'auto', maxHeight: 'calc(55vh - 48px)' } }}
      footer={onCreate ? (
        <div className="flex items-center justify-between">
          <button
            type="button"
            className="flex cursor-pointer items-center gap-1 border-0 bg-transparent p-0 text-[13px] leading-5 text-[var(--color-primary)]"
            onClick={() => onCreate()}
          >
            <svg viewBox="0 0 12 12" className="h-3 w-3 shrink-0" aria-hidden>
              <path d="M6 1.25v9.5M1.25 6h9.5" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
            {t('system.user.form.createRule')}
          </button>
          <div className="flex items-center gap-2">
            <Button onClick={handleCancel}>{t('common.cancel')}</Button>
            <Button type="primary" loading={isAnyAppLoading} onClick={handleOk}>{t('common.confirm')}</Button>
          </div>
        </div>
      ) : undefined}
    >
      <Form
        form={form}
        layout="vertical"
      >
        <Form.Item
          name="groupName"
          label={t('system.data.group')}
          rules={[{ required: true, message: t('system.permission.pleaseInputGroupName') }]}
        >
          <Input disabled />
        </Form.Item>
        <Form.Item label={t('system.permission.dataPermission')}>
          <CustomTable
            columns={columns}
            dataSource={appData}
            pagination={false}
            size="small"
            rowKey="key"
            bordered={false}
            loading={isAnyAppLoading}
          />
        </Form.Item>
      </Form>
    </OperateModal>
  );
};

export default PermissionModal;
