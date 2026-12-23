import React from 'react';
import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import UserInstancePermissionTab, { ruleReplaceConfirmConfig } from '../userInstancePermissionTab';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, values?: Record<string, string>) => {
      const templates: Record<string, string> = {
        'system.user.form.ruleRangeCount': '{name}：{count} 个',
        'system.user.form.ruleRangeAll': '{name}：所有数据',
        'system.user.form.ruleRangeViewOnlyCount': '仅查看·{count}',
        'system.user.form.ruleRangeOperateCount': '可操作·{count}',
        'system.user.form.ruleRangeAllView': '全部仅查看',
        'system.user.form.ruleRangeAllOperate': '全部可操作',
      };
      const template = templates[key] || fallback || key;
      if (!values) {
        return template;
      }
      return template.replace(/\{(\w+)\}/g, (_, name: string) => values[name] ?? `{${name}}`);
    },
  }),
}));

vi.mock('@/context/client', () => ({
  useClientData: () => ({
    clientData: [
      { name: 'cmdb', display_name: 'CMDB' },
      { name: 'opspilot', display_name: 'OpsPilot' },
    ],
  }),
}));

const getGroupDataRule = vi.hoisted(() => vi.fn());
const getAppModules = vi.hoisted(() => vi.fn().mockResolvedValue([]));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getGroupDataRule,
    addGroupDataRule: vi.fn(),
    updateGroupDataRule: vi.fn(),
    getAppModules,
  }),
}));

const ruleForm = vi.hoisted(() => ({ props: { open: false, app: '' } }));

vi.mock('../userRuleFormModal', () => ({
  default: (props: { open: boolean; app: string; onEdit?: () => void }) => {
    ruleForm.props = props;
    if (!props.open) {
      return null;
    }
    return (
      <div data-testid="user-rule-form">
        {props.onEdit ? <button type="button" onClick={props.onEdit}>common.edit</button> : null}
      </div>
    );
  },
}));

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, 'ResizeObserver', {
    writable: true,
    value: ResizeObserverStub,
  });
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

describe('UserInstancePermissionTab', () => {
  afterEach(() => {
    cleanup();
    getGroupDataRule.mockReset();
    getAppModules.mockReset();
    getAppModules.mockResolvedValue([]);
    ruleForm.props = { open: false, app: '' };
  });

  it('uses a notice title and body for rule replacement', () => {
    const t = (key: string, _fallback?: string, options?: Record<string, string>) => {
      if (key === 'system.user.form.replaceRuleConfirmTitle') {
        return '规则替换提示';
      }
      if (key === 'system.user.form.replaceRuleConfirm') {
        return `将用「${options?.newName}」替换当前的「${options?.currentNames}」`;
      }
      return key;
    };
    expect(ruleReplaceConfirmConfig(t, '测试', 'OpsPilot内置规则')).toEqual({
      title: '规则替换提示',
      content: '将用「测试」替换当前的「OpsPilot内置规则」',
      centered: true,
    });
  });

  it('shows a loading state while org rules are fetching', async () => {
    let resolveRules: (value: unknown) => void = () => undefined;
    getGroupDataRule.mockImplementation(
      () => new Promise((resolve) => {
        resolveRules = resolve;
      }),
    );
    render(
      <UserInstancePermissionTab
        selectedGroups={['10']}
        treeData={[{ key: '10', value: '10', title: '广州分公司', children: [] }]}
        ruleAssignments={{ 10: { cmdb: [7] } }}
        canViewRules
        canAddRules
        canEditRules
        onReplaceApp={vi.fn()}
        onRemoveApp={vi.fn()}
        onApplyOrgRules={vi.fn()}
      />,
    );
    await waitFor(() => {
      expect(document.querySelector('.ant-spin-spinning, .ant-spin-nested-loading')).not.toBeNull();
    });
    await act(async () => {
      resolveRules([
        {
          id: 7,
          name: '广州主机',
          app: 'cmdb',
          rules: { 主机: [{ id: '1' }, { id: '2' }] },
        },
      ]);
    });
    await waitFor(() => {
      expect(screen.getByText('广州主机')).not.toBeNull();
    });
  });

  it('renders a four-column rule table with prototype actions', async () => {
    getGroupDataRule.mockResolvedValue([
      {
        id: 7,
        name: '广州主机',
        app: 'cmdb',
        rules: { 主机: [{ id: '1' }, { id: '2' }] },
      },
    ]);
    render(
      <UserInstancePermissionTab
        selectedGroups={['10']}
        treeData={[{ key: '10', value: '10', title: '广州分公司', children: [] }]}
        ruleAssignments={{ 10: { cmdb: [7] } }}
        canViewRules
        canAddRules
        canEditRules
        onReplaceApp={vi.fn()}
        onRemoveApp={vi.fn()}
        onApplyOrgRules={vi.fn()}
      />,
    );

    expect(screen.getByText('system.user.form.pickExistingRule')).not.toBeNull();
    expect(screen.getByText('system.user.form.createRule')).not.toBeNull();
    expect(screen.queryByText('system.user.form.addRule')).toBeNull();
    expect(screen.getAllByText('system.permission.app').length).toBeGreaterThan(0);
    expect(screen.getAllByText('system.user.form.rule').length).toBeGreaterThan(0);
    expect(screen.getAllByText('system.user.form.ruleRange').length).toBeGreaterThan(0);
    expect(screen.getAllByText('system.permission.actions').length).toBeGreaterThan(0);
    await waitFor(() => {
      expect(screen.getByText('广州主机')).not.toBeNull();
    });
    expect(screen.queryByText('common.edit')).toBeNull();
    expect(screen.getByText('system.user.form.unbindRule')).not.toBeNull();
    fireEvent.click(screen.getByText('广州主机'));
    expect(await screen.findByText('common.edit')).not.toBeNull();
  });

  it('renders unconfigured range for an empty rules object', async () => {
    getGroupDataRule.mockResolvedValue([
      {
        id: 8,
        name: '游客数据权限',
        app: 'cmdb',
        rules: {},
      },
    ]);
    render(
      <UserInstancePermissionTab
        selectedGroups={['10']}
        treeData={[{ key: '10', value: '10', title: 'OpsPilotGuest', children: [] }]}
        ruleAssignments={{ 10: { cmdb: [8] } }}
        canViewRules
        canAddRules
        canEditRules
        onReplaceApp={vi.fn()}
        onRemoveApp={vi.fn()}
        onApplyOrgRules={vi.fn()}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText('游客数据权限')).not.toBeNull();
    });
    expect(screen.getByText('未配置授权范围')).not.toBeNull();
  });

  it('opens the rule form directly when creating a rule', async () => {
    getGroupDataRule.mockResolvedValue([]);
    render(
      <UserInstancePermissionTab
        selectedGroups={['10']}
        treeData={[{ key: '10', value: '10', title: 'OpsPilotGuest', children: [] }]}
        ruleAssignments={{}}
        canViewRules
        canAddRules
        canEditRules
        onReplaceApp={vi.fn()}
        onRemoveApp={vi.fn()}
        onApplyOrgRules={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByText('system.user.form.createRule'));
    await waitFor(() => {
      expect(screen.getByTestId('user-rule-form')).toBeTruthy();
    });
    expect(ruleForm.props.app).toBe('');
    expect(screen.queryByText('system.permission.setDataPermission')).toBeNull();
    expect(screen.queryByText('system.user.form.selectAppRequired')).toBeNull();
  });

  it('clears selected rules for the current org in one click', async () => {
    getGroupDataRule.mockResolvedValue([
      {
        id: 7,
        name: '广州主机',
        app: 'cmdb',
        rules: { 主机: [{ id: '1' }] },
      },
    ]);
    const onApplyOrgRules = vi.fn();
    render(
      <UserInstancePermissionTab
        selectedGroups={['10']}
        treeData={[{ key: '10', value: '10', title: '广州分公司', children: [] }]}
        ruleAssignments={{ 10: { cmdb: [7] } }}
        canViewRules
        canAddRules
        canEditRules
        onReplaceApp={vi.fn()}
        onRemoveApp={vi.fn()}
        onApplyOrgRules={onApplyOrgRules}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText('广州主机')).not.toBeNull();
    });
    screen.getByText('system.user.form.clearSelectedRules').click();
    expect(onApplyOrgRules).toHaveBeenCalledWith('10', {});
  });

  it('opens the data permission modal and keeps create in the app dropdown', async () => {
    getGroupDataRule.mockResolvedValue([
      {
        id: 7,
        name: '广州主机',
        app: 'cmdb',
        rules: { instances: { host_manage: { host: [{ id: '0', permission: ['View'] }] } } },
      },
      { id: 8, name: 'Ops 规则', app: 'opspilot', rules: {} },
    ]);
    render(
      <UserInstancePermissionTab
        selectedGroups={['10']}
        treeData={[{ key: '10', value: '10', title: 'OpsPilotGuest', children: [] }]}
        ruleAssignments={{}}
        canViewRules
        canAddRules
        canEditRules
        onReplaceApp={vi.fn()}
        onRemoveApp={vi.fn()}
        onApplyOrgRules={vi.fn()}
      />,
    );
    fireEvent.click(screen.getByText('system.user.form.pickExistingRule'));
    const dialog = await screen.findByRole('dialog');
    expect(within(dialog).getByText('system.permission.setDataPermission')).toBeTruthy();
    expect(within(dialog).queryByText('system.user.form.createRule')).toBeNull();
    expect(screen.queryByPlaceholderText('system.user.form.searchRule')).toBeNull();
    await screen.findAllByText('system.permission.fullPermission');
    const cmdbRow = within(dialog).getByText('CMDB').closest('tr');
    expect(cmdbRow).toBeTruthy();
    fireEvent.mouseDown(within(cmdbRow as HTMLElement).getByRole('combobox'));
    const dropdown = await waitFor(() => {
      const node = document.querySelector('.ant-select-dropdown:not(.ant-select-dropdown-hidden)');
      expect(node).toBeTruthy();
      return node as HTMLElement;
    });
    expect(within(dropdown).getByText('广州主机')).toBeTruthy();
    expect(within(dropdown).queryByText(/1 个类型，全部实例|ruleRangeSummary/)).toBeNull();
    expect(getAppModules).not.toHaveBeenCalled();
    expect(within(dropdown).queryByText('system.user.form.createRule')).toBeNull();
    fireEvent.click(within(dropdown).getByText('system.user.form.create'));
    await waitFor(() => {
      expect(screen.getByTestId('user-rule-form')).toBeTruthy();
    });
    expect(ruleForm.props.app).toBe('cmdb');
  });

  it('loads rules beyond the first page so an assigned rule keeps its name', async () => {
    getGroupDataRule.mockImplementation(({ params }: { params: { ids?: string } }) => {
      if (String(params.ids || '').split(',').includes('201')) {
        return Promise.resolve({
          count: 1,
          items: [{
            id: 201,
            name: '第201条规则',
            app: 'cmdb',
            rules: { 主机: [{ id: '1' }] },
          }],
        });
      }
      return Promise.resolve({ count: 0, items: [] });
    });
    render(
      <UserInstancePermissionTab
        selectedGroups={['10']}
        treeData={[{ key: '10', value: '10', title: '广州分公司', children: [] }]}
        ruleAssignments={{ 10: { cmdb: [201] } }}
        canViewRules
        canAddRules
        canEditRules
        onReplaceApp={vi.fn()}
        onRemoveApp={vi.fn()}
        onApplyOrgRules={vi.fn()}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText('第201条规则')).not.toBeNull();
    });
    expect(screen.queryByText('201')).toBeNull();
  });

  it('shows Agent range labels and hides zero-count modules', async () => {
    getAppModules.mockResolvedValue([
      { name: 'bot', display_name: 'Studio' },
      { name: 'skill', display_name: 'Agent' },
      { name: 'tools', display_name: 'Tool' },
    ]);
    getGroupDataRule.mockResolvedValue([
      {
        id: 9,
        name: '测试2',
        app: 'opspilot',
        rules: {
          bot: [{ id: '-1' }],
          skill: [{ id: 12, name: 'Kubernetes 数据汇总' }],
          tools: [{ id: '-1' }],
          llm_model: [{ id: '-1' }],
        },
      },
    ]);
    render(
      <UserInstancePermissionTab
        selectedGroups={['10']}
        treeData={[{ key: '10', value: '10', title: '默认', children: [] }]}
        ruleAssignments={{ 10: { opspilot: [9] } }}
        canViewRules
        canAddRules
        canEditRules
        onReplaceApp={vi.fn()}
        onRemoveApp={vi.fn()}
        onApplyOrgRules={vi.fn()}
      />,
    );
    await waitFor(() => {
      expect(screen.getByText(/1 个类型，1 个资源|ruleRangeSummary/)).not.toBeNull();
    });
    expect(screen.queryByText(/Studio/)).toBeNull();
    expect(screen.queryByText(/skill/)).toBeNull();
  });
});
