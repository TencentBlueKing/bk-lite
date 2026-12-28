import React, { useState } from 'react';
import { cleanup, render, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from 'vitest';
import GrantDialog from '../grantDialog';
import { buildPermissionCatalog } from '@/app/system-manager/utils/permissionTreeUtils';
import type { ResourceGrant } from '@/app/system-manager/utils/grantEditor';
import type { DataPermission, PaginationInfo } from '@/app/system-manager/types/permission';

const getAppData = vi.hoisted(() => vi.fn());

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, fallback?: string, values?: Record<string, string | number>) => {
      if (key === 'system.permission.selectedCount') {
        return `已选 ${values?.count ?? ''}`;
      }
      if (key === 'system.permission.selectedOnlyCount') {
        return `仅看已选（${values?.count ?? ''}）`;
      }
      return key;
    },
  }),
}));

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getAppData: (...args: unknown[]) => getAppData(...args),
  }),
}));

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, 'ResizeObserver', { writable: true, value: ResizeObserverStub });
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

const pageOne: DataPermission[] = [
  { id: 'A', name: '服务器 A', view: true, operate: false },
  { id: 'B', name: '服务器 B', view: true, operate: false },
];
const pageTwo: DataPermission[] = [
  { id: 'C', name: '服务器 C', view: true, operate: false },
  { id: 'D', name: '服务器 D', view: true, operate: false },
];

function Harness({
  onConfirm,
}: {
  onConfirm: (grant: ResourceGrant) => void;
}) {
  const [page, setPage] = useState(1);
  const rows = page === 1 ? pageOne : pageTwo;
  const pagination: PaginationInfo = { current: page, pageSize: 2, total: 4 };
  return (
    <GrantDialog
      open
      title="主机"
      module="instances"
      grant={{ key: 'g1', scope: 'specific', permission: 'view', instances: [] }}
      loading={false}
      rows={rows}
      pagination={pagination}
      serverSearch
      onTableChange={(next) => setPage(next.current || 1)}
      onCancel={() => undefined}
      onConfirm={onConfirm}
    />
  );
}

describe('GrantDialog', () => {
  afterEach(() => {
    cleanup();
    vi.clearAllMocks();
  });

  beforeEach(() => {
    getAppData.mockResolvedValue({ count: 0, items: [] });
  });

  it('keeps per-row permissions independent across pages', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const { getByRole, getByText, queryByRole } = render(<Harness onConfirm={onConfirm} />);
    expect(getByRole('radio', { name: 'system.permission.specificInstances' })).toBeTruthy();
    expect(queryByRole('radio', { name: 'system.permission.viewOnly' })).toBeNull();
    expect(getByRole('button', { name: /system.permission.batchApplySet/ })).toBeTruthy();

    const rowChecks = () => getByRole('dialog').querySelectorAll('tbody input.ant-checkbox-input');
    await user.click(rowChecks()[0] as HTMLInputElement);
    await user.click(getByRole('listitem', { name: '2' }));
    await waitFor(() => {
      expect(getByText('服务器 C')).toBeTruthy();
    });
    await user.click(rowChecks()[0] as HTMLInputElement);
    expect(getByText('仅看已选（2）')).toBeTruthy();

    await user.click(getByRole('button', { name: 'system.permission.confirmGrant' }));
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({
      instances: [
        { id: 'A', name: '服务器 A', ip: undefined, permission: 'view' },
        { id: 'C', name: '服务器 C', ip: undefined, permission: 'view' },
      ],
    }));
  }, 15000);

  it('restores the full list after clearing search in selected-only view', async () => {
    const user = userEvent.setup();
    const queries: Array<string | undefined> = [];
    const { getByRole, getByPlaceholderText, getByText } = render(
      <GrantDialog
        open
        title="主机"
        module="instances"
        grant={{
          key: 'g1',
          scope: 'specific',
          permission: 'view',
          instances: [
            { id: 'A', name: '服务器 A' },
            { id: 'C', name: '服务器 C' },
          ],
        }}
        loading={false}
        rows={[{ id: 'A', name: '服务器 A', view: true, operate: false }]}
        pagination={{ current: 1, pageSize: 2, total: 1, query: '服务器 A' }}
        serverSearch
        onTableChange={(next) => queries.push(next.query)}
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    );

    await user.click(getByRole('checkbox', { name: '仅看已选（2）' }));
    await user.clear(getByPlaceholderText('system.permission.searchInstance'));
    expect(getByText('服务器 C')).toBeTruthy();
    await user.click(getByRole('checkbox', { name: '仅看已选（2）' }));
    expect(queries.at(-1)).toBe('');
  }, 15000);

  it('does not change the saved grant when the dialog is cancelled', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const onCancel = vi.fn();
    const { getByRole } = render(
      <GrantDialog
        open
        title="主机"
        module="instances"
        grant={{
          key: 'g1',
          scope: 'specific',
          permission: 'view',
          instances: [{ id: 'A', name: '服务器 A' }],
        }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={onCancel}
        onConfirm={onConfirm}
      />,
    );

    await user.click(getByRole('button', { name: 'common.cancel' }));
    expect(onCancel).toHaveBeenCalled();
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it('keeps scope and resources hidden until a type is selected', async () => {
    const user = userEvent.setup();
    function AddingHarness() {
      const [typeKey, setTypeKey] = useState<string | undefined>();
      const selected = typeKey === 'instances:host'
        ? { module: 'instances', subModule: 'host' }
        : typeKey === 'model:biz'
          ? { module: 'model', subModule: 'biz' }
          : undefined;
      return (
        <GrantDialog
          open
          title="添加授权"
          adding
          module={selected?.module}
          subModule={selected?.subModule}
          selectedTypeKey={typeKey}
          catalog={buildPermissionCatalog(['instances', 'model', 'bot'], {
            instances: { name: 'instances', display_name: '资产实例', children: [{ name: 'host', display_name: 'Host' }] },
            model: { name: 'model', display_name: '资产模型', children: [{ name: 'biz', display_name: '业务' }] },
            bot: { name: 'bot', display_name: '工作台' },
          })}
          onTypeChange={(key) => setTypeKey(key || undefined)}
          grant={{ key: 'g1', scope: 'all', permission: 'view', instances: [] }}
          loading={false}
          rows={pageOne}
          pagination={{ current: 1, pageSize: 2, total: 2 }}
          onTableChange={() => undefined}
          onCancel={() => undefined}
          onConfirm={() => undefined}
        />
      );
    }
    const { getByRole, queryByRole, getAllByRole, findByText, getByText } = render(<AddingHarness />);
    expect(queryByRole('radio', { name: 'system.permission.specificInstances' })).toBeNull();
    expect(getByText('system.permission.selectGrantObject', { selector: '.ant-select-selection-placeholder' })).toBeTruthy();
    expect(getByRole('button', { name: 'system.permission.confirmGrant' })).toHaveProperty('disabled', true);
    expect(getByRole('dialog').querySelector('.min-h-\\[520px\\]')).toBeTruthy();
    await user.click(getAllByRole('combobox')[0]);
    await user.click(await findByText('工作台'));
    expect(getAllByRole('combobox')).toHaveLength(1);
    expect(getByRole('button', { name: 'system.permission.confirmGrant' })).toHaveProperty('disabled', false);
    await user.click(getAllByRole('combobox')[0]);
    await user.click(await findByText('资产实例'));
    expect(getByRole('button', { name: 'system.permission.confirmGrant' })).toHaveProperty('disabled', true);
    await user.click(getAllByRole('combobox')[1]);
    await user.click(await findByText('Host'));
    expect(getByRole('radio', { name: 'system.permission.allInstances' })).toHaveProperty('checked', true);
    expect(queryByRole('radio', { name: 'system.permission.viewOnly' })).toBeTruthy();
    expect(getByRole('dialog').querySelector('.min-h-\\[240px\\]')).toBeNull();
    expect(getByRole('button', { name: 'system.permission.confirmGrant' })).toHaveProperty('disabled', false);
  }, 15000);

  it('lists grant types without a tree indent', async () => {
    const user = userEvent.setup();
    const { getAllByRole, findByText } = render(
      <GrantDialog
        open
        title="添加授权"
        adding
        catalog={buildPermissionCatalog(['instances'], {
          instances: { name: 'instances', display_name: '资产实例', children: [
            { name: 'bmc', display_name: '服务器BMC' },
            { name: 'storwize', display_name: 'IBM Storwize' },
          ] },
        })}
        grant={{ key: 'g1', scope: 'specific', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    );

    await user.click(getAllByRole('combobox')[0]);
    expect(await findByText('服务器BMC')).toBeTruthy();
    expect(document.querySelector('.ant-select-tree')).toBeNull();
    expect(document.querySelector('.ant-select-tree-switcher')).toBeNull();
    expect(document.querySelector('.ant-select-item-option-content')?.textContent).toBe('服务器BMC');
  });

  it('lets each selected instance keep its own permission', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    const { getByRole, getAllByRole, findByText } = render(
      <GrantDialog
        open
        title="主机"
        module="instances"
        grant={{ key: 'g1', scope: 'specific', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={onConfirm}
      />,
    );

    const rowChecks = () => getByRole('dialog').querySelectorAll('tbody input.ant-checkbox-input');
    await user.click(rowChecks()[0] as HTMLInputElement);
    await user.click(rowChecks()[1] as HTMLInputElement);
    const permissionSelects = getAllByRole('combobox');
    await user.click(permissionSelects[0]);
    await user.click(await findByText('system.permission.viewAndOperate'));
    await user.click(getByRole('button', { name: 'system.permission.confirmGrant' }));
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({
      instances: [
        { id: 'A', name: '服务器 A', ip: undefined, permission: 'operate' },
        { id: 'B', name: '服务器 B', ip: undefined, permission: 'view' },
      ],
    }));
  }, 15000);

  it('shows permission controls without selecting a row, and ignores unchecked permission on confirm', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const onConfirm = vi.fn();
    const { getByRole, getAllByRole, queryByText, findByText } = render(
      <GrantDialog
        open
        title="主机"
        module="instances"
        grant={{ key: 'g1', scope: 'specific', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={onConfirm}
      />,
    );

    expect(queryByText('system.permission.configuredPermission')).toBeNull();
    expect(queryByText('system.permission.configuredNone')).toBeNull();
    expect(queryByText(/system.permission.authorizedOnlyCount/)).toBeNull();
    expect(getByRole('checkbox', { name: '仅看已选（0）' })).toBeTruthy();
    const toolbar = getByRole('dialog').querySelector('.justify-start.gap-2');
    expect(toolbar).toBeTruthy();
    const toolbarText = toolbar?.textContent || '';
    expect(toolbarText.indexOf('system.permission.batchApplySet')).toBeGreaterThan(-1);
    expect(toolbarText.indexOf('仅看已选（0）')).toBeGreaterThan(toolbarText.indexOf('system.permission.batchApplySet'));

    const permissionSelects = getAllByRole('combobox');
    expect(permissionSelects.length).toBeGreaterThanOrEqual(2);
    await user.click(permissionSelects[0]);
    await user.click(await findByText('system.permission.viewAndOperate'));

    const rowChecks = () => getByRole('dialog').querySelectorAll('tbody input.ant-checkbox-input');
    await user.click(rowChecks()[1] as HTMLInputElement);
    await user.click(getByRole('button', { name: 'system.permission.confirmGrant' }));
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({
      instances: [
        { id: 'B', name: '服务器 B', ip: undefined, permission: 'view' },
      ],
    }));
  }, 15000);

  it('clears selected instances from the grant draft', async () => {
    const user = userEvent.setup({ pointerEventsCheck: 0 });
    const onConfirm = vi.fn();
    const { getByRole } = render(
      <GrantDialog
        open
        title="主机"
        module="instances"
        grant={{ key: 'g1', scope: 'specific', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={onConfirm}
      />,
    );

    const rowChecks = () => getByRole('dialog').querySelectorAll('tbody input.ant-checkbox-input');
    await user.click(rowChecks()[0] as HTMLInputElement);
    await user.click(rowChecks()[1] as HTMLInputElement);
    expect(getByRole('checkbox', { name: '仅看已选（2）' })).toBeTruthy();

    await user.click(getByRole('button', { name: 'system.permission.clearSelected' }));
    expect(getByRole('checkbox', { name: '仅看已选（0）' })).toBeTruthy();
    expect((rowChecks()[0] as HTMLInputElement).checked).toBe(false);
    expect((rowChecks()[1] as HTMLInputElement).checked).toBe(false);

    await user.click(getByRole('button', { name: 'system.permission.confirmGrant' }));
    expect(onConfirm).not.toHaveBeenCalled();
  }, 15000);

  it('shows grant object and resource type as disabled selects when editing', () => {
    const { getAllByRole, getByText, queryByDisplayValue } = render(
      <GrantDialog
        open
        title="编辑授权"
        module="instances"
        selectedTypeKey="instances:aliyun_ecs"
        catalog={buildPermissionCatalog(['instances', 'model'], {
          instances: {
            name: 'instances',
            display_name: '资产实例',
            children: [{ name: 'aliyun_ecs', display_name: '阿里云ECS' }],
          },
          model: {
            name: 'model',
            display_name: '资产模型',
            children: [{ name: 'biz', display_name: '业务' }],
          },
        })}
        grant={{ key: 'g1', scope: 'specific', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    );

    expect(getByText('system.permission.grantObject')).toBeTruthy();
    expect(getByText('system.permission.resourceTypeField')).toBeTruthy();
    expect(queryByDisplayValue('资产实例 · 阿里云ECS')).toBeNull();
    const typeFields = getByText('system.permission.grantObject').parentElement?.parentElement;
    expect(typeFields?.querySelectorAll('.ant-select-disabled').length).toBe(2);
    const typeComboboxes = typeFields?.querySelectorAll('[role="combobox"]') ?? [];
    expect(typeComboboxes).toHaveLength(2);
    expect((typeComboboxes[0] as HTMLElement).closest('.ant-select-disabled')).toBeTruthy();
    expect((typeComboboxes[1] as HTMLElement).closest('.ant-select-disabled')).toBeTruthy();
    expect((typeComboboxes[0] as HTMLElement).closest('.ant-select')?.textContent).toContain('资产实例');
    expect((typeComboboxes[1] as HTMLElement).closest('.ant-select')?.textContent).toContain('阿里云ECS');
    expect(getAllByRole('combobox').length).toBeGreaterThan(typeComboboxes.length);
  });

  it('hides the resource table when all instances are selected', async () => {
    const user = userEvent.setup();
    const { getByRole, queryByPlaceholderText } = render(
      <GrantDialog
        open
        title="添加授权范围"
        module="instances"
        grant={{ key: 'g1', scope: 'specific', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    );

    expect(queryByPlaceholderText('system.permission.searchInstance')).toBeTruthy();
    await user.click(getByRole('radio', { name: 'system.permission.allInstances' }));
    expect(queryByPlaceholderText('system.permission.searchInstance')).toBeNull();
    expect(getByRole('radio', { name: 'system.permission.viewOnly' })).toBeTruthy();
  }, 15000);

  it('hides condition scope for non-CMDB apps', () => {
    const { queryByRole } = render(
      <GrantDialog
        open
        title="策略"
        clientId="monitor"
        module="policy"
        grant={{ key: 'g1', scope: 'specific', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    );
    expect(queryByRole('radio', { name: 'system.permission.conditionGrant' })).toBeNull();
  });

  it('saves a condition grant and previews hits without writing them into the rule', async () => {
    const user = userEvent.setup();
    const onConfirm = vi.fn();
    getAppData.mockImplementation(async ({ params }: { params: Record<string, unknown> }) => {
      if (params.need === 'attrs') {
        return { count: 1, items: [{ attr_id: 'os_type', attr_name: 'OS', attr_type: 'str', is_required: false, editable: true, option: [] }] };
      }
      expect(params.query_list).toBe(JSON.stringify([{ field: 'os_type', type: 'str=', value: 'Linux' }]));
      return { count: 1, items: [{ id: 'hit-1', name: 'linux-01', ip: '10.0.0.1' }] };
    });
    const { getByRole, findByText } = render(
      <GrantDialog
        open
        title="主机"
        clientId="cmdb"
        module="instances"
        subModule="host"
        formGroupId="1"
        grant={{ key: 'g1', scope: 'all', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={onConfirm}
      />,
    );

    expect(getByRole('radio', { name: 'system.permission.conditionGrant' })).toBeTruthy();
    await user.click(getByRole('radio', { name: 'system.permission.conditionGrant' }));
    const valueInput = document.querySelector('input.ant-input') as HTMLInputElement;
    await user.clear(valueInput);
    await user.type(valueInput, 'Linux');
    expect(await findByText('linux-01')).toBeTruthy();
    await user.click(getByRole('button', { name: 'system.permission.confirmGrant' }));
    expect(onConfirm).toHaveBeenCalledWith(expect.objectContaining({
      scope: 'condition',
      instances: [],
      query_list: [{ field: 'os_type', type: 'str=', value: 'Linux' }],
    }));
  }, 15000);

  it('hides CMDB display fields from the condition field list', async () => {
    const user = userEvent.setup();
    getAppData.mockImplementation(async ({ params }: { params: Record<string, unknown> }) => {
      if (params.need === 'attrs') {
        return {
          count: 3,
          items: [
            { attr_id: 'inst_name', attr_name: '实例名', attr_type: 'str', is_required: false, editable: true, option: [] },
            { attr_id: 'zombie_whitelist', attr_name: '僵尸机白名单', attr_type: 'enum', is_required: false, editable: true, option: [] },
            { attr_id: 'zombie_whitelist_display', attr_name: '僵尸机白名单', attr_type: 'str', is_required: false, editable: false, option: [], is_display_field: true },
          ],
        };
      }
      return { count: 0, items: [] };
    });
    const { getByRole, getByText, findByText, queryAllByRole } = render(
      <GrantDialog
        open
        title="主机"
        clientId="cmdb"
        module="instances"
        subModule="host"
        formGroupId="1"
        grant={{ key: 'g1', scope: 'all', permission: 'view', instances: [] }}
        loading={false}
        rows={pageOne}
        pagination={{ current: 1, pageSize: 2, total: 2 }}
        onTableChange={() => undefined}
        onCancel={() => undefined}
        onConfirm={() => undefined}
      />,
    );

    await user.click(getByRole('radio', { name: 'system.permission.conditionGrant' }));
    expect(await findByText('实例名')).toBeTruthy();
    await user.click(getByText('实例名'));
    await waitFor(() => {
      expect(queryAllByRole('option', { name: '僵尸机白名单' })).toHaveLength(1);
    });
    expect(queryAllByRole('option', { name: '实例名' })).toHaveLength(1);
  }, 15000);
});
