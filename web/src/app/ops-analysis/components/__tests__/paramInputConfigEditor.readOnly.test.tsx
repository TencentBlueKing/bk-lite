import React from 'react';
import { cleanup, render, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { ParamInputConfigEditor } from '@/app/ops-analysis/components/paramInputConfigEditor';

const { getDataSourceList, getSourceDataByApiId, resolveOptionSource } = vi.hoisted(() => ({
  getDataSourceList: vi.fn(),
  getSourceDataByApiId: vi.fn(),
  resolveOptionSource: vi.fn(async () => undefined),
}));

vi.mock('@/app/ops-analysis/api/dataSource', () => ({
  useDataSourceApi: () => ({
    getDataSourceList,
    getSourceDataByApiId,
    resolveOptionSource,
  }),
}));

vi.mock('@/utils/i18n', () => {
  const t = (key: string) => {
    const text: Record<string, string> = {
      'paramInput.title': '参数输入配置',
      'paramInput.multiple': '多选',
      'paramInput.dynamic.preview': '预览',
      'paramInput.dynamic.source': '数据源',
      'paramInput.dynamic.valueField': '值字段',
      'paramInput.dynamic.labelField': '展示字段',
      'paramInput.dynamic.queryParamValue': '填写固定值',
      'paramInput.controlType': '控件类型',
      'paramInput.source.static': '自定义选项',
      'paramInput.source.dynamic': '数据源选项',
      'paramInput.static.drag': '拖动排序',
      'paramInput.static.add': '添加选项',
      'paramInput.static.remove': '删除选项',
      'common.close': '关闭',
      'common.refresh': '刷新',
      'common.confirm': '确认',
      'common.cancel': '取消',
      'dashboard.componentSwitch': '组件内切换',
    };
    return text[key] || key;
  };
  return { useTranslation: () => ({ t }) };
});

beforeAll(() => {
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

const monitorSource = {
  id: 21,
  name: '监控对象列表（选项）',
  rest_api: 'monitor/list_monitor_object_options',
  params: [
    { name: 'organization', type: 'string', alias_name: '组织', value: null },
  ],
  field_schema: [
    { key: 'id', title: '监控对象 ID', value_type: 'string' },
    { key: 'display_name', title: '展示名', value_type: 'string' },
  ],
};

const dynamicValue = {
  control: 'select' as const,
  multiple: false,
  optionsSource: {
    type: 'dynamic' as const,
    sourceId: 21,
    valueField: 'id',
    labelField: 'display_name',
    queryParams: { organization: '1' },
  },
};

const staticValue = {
  control: 'select' as const,
  multiple: true,
  optionsSource: {
    type: 'static' as const,
    staticItems: [
      { label: '已上线', value: 'up' },
      { label: '已下线', value: 'down' },
    ],
  },
};

const isDisabled = (element: HTMLElement) => (
  (element as HTMLButtonElement | HTMLInputElement).disabled === true
  || element.getAttribute('aria-disabled') === 'true'
);

describe('builtin datasource param input config read only', () => {
  afterEach(() => {
    cleanup();
    getDataSourceList.mockReset();
    getSourceDataByApiId.mockReset();
    resolveOptionSource.mockReset();
    resolveOptionSource.mockImplementation(async () => undefined);
  });

  const renderDynamic = (readOnly: boolean) => {
    getDataSourceList.mockResolvedValue([monitorSource]);
    getSourceDataByApiId.mockResolvedValue({ data: { items: [] } });
    const onCancel = vi.fn();
    const onConfirm = vi.fn();
    render(
      <ParamInputConfigEditor
        open
        readOnly={readOnly}
        onCancel={onCancel}
        onConfirm={onConfirm}
        value={dynamicValue}
      />,
    );
    return { onCancel, onConfirm };
  };

  it('disables the multiple switch, preview button and other editors, and still closes', async () => {
    const user = userEvent.setup();
    const { onCancel, onConfirm } = renderDynamic(true);
    const dialog = await screen.findByRole('dialog');

    expect(isDisabled(within(dialog).getByRole('switch', { name: '多选' }))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('button', { name: '预览' }))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('combobox', { name: '控件类型' }))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('radio', { name: '自定义选项' }))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('radio', { name: '数据源选项' }))).toBe(true);
    expect(isDisabled(within(dialog).getByPlaceholderText('填写固定值'))).toBe(true);

    await user.click(within(dialog).getByRole('switch', { name: '多选' }));
    expect(within(dialog).getByRole('switch', { name: '多选' }).getAttribute('aria-checked')).toBe('false');
    const previewCalls = getSourceDataByApiId.mock.calls.length;
    await user.click(within(dialog).getByRole('button', { name: '预览' }));
    expect(getSourceDataByApiId).toHaveBeenCalledTimes(previewCalls);
    const sourceItem = within(dialog).getByText('数据源').closest('.ant-form-item') as HTMLElement;
    expect(sourceItem.querySelector('.ant-select-disabled')).not.toBeNull();

    const close = within(dialog).getByRole('button', { name: /关\s*闭/ });
    expect(isDisabled(close)).toBe(false);
    await user.click(close);
    expect(onCancel).toHaveBeenCalledTimes(1);
    expect(onConfirm).not.toHaveBeenCalled();
  });

  it('keeps the same controls editable for a user-defined datasource', async () => {
    renderDynamic(false);
    const dialog = await screen.findByRole('dialog');

    expect(isDisabled(within(dialog).getByRole('switch', { name: '多选' }))).toBe(false);
    expect(isDisabled(within(dialog).getByRole('button', { name: '预览' }))).toBe(false);
    expect(isDisabled(within(dialog).getByRole('combobox', { name: '控件类型' }))).toBe(false);
    expect(isDisabled(within(dialog).getByRole('radio', { name: '数据源选项' }))).toBe(false);
    expect(isDisabled(within(dialog).getByPlaceholderText('填写固定值'))).toBe(false);
    const sourceItem = within(dialog).getByText('数据源').closest('.ant-form-item') as HTMLElement;
    expect(sourceItem.querySelector('.ant-select-disabled')).toBeNull();
    expect(within(dialog).getByRole('button', { name: /确\s*认/ })).toBeTruthy();
  });

  it('disables static option editing and dragging while read only', () => {
    render(
      <ParamInputConfigEditor
        open
        readOnly
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        value={staticValue}
      />,
    );
    const dialog = screen.getByRole('dialog');
    const handle = within(dialog).getAllByLabelText('拖动排序')[0];

    expect(handle.getAttribute('aria-disabled')).toBe('true');
    expect(handle.className).not.toContain('cursor-grab');
    expect(isDisabled(within(dialog).getByDisplayValue('已上线'))).toBe(true);
    expect(isDisabled(within(dialog).getByDisplayValue('up'))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('button', { name: '添加选项' }))).toBe(true);
    expect(isDisabled(within(dialog).getAllByRole('button', { name: '删除选项' })[0])).toBe(true);
    expect(isDisabled(within(dialog).getByRole('switch', { name: '多选' }))).toBe(true);
  });

  it('keeps static option editing available when the dialog is editable', () => {
    render(
      <ParamInputConfigEditor
        open
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        value={staticValue}
      />,
    );
    const dialog = screen.getByRole('dialog');
    const handle = within(dialog).getAllByLabelText('拖动排序')[0];

    expect(handle.getAttribute('aria-disabled')).not.toBe('true');
    expect(handle.className).toContain('cursor-grab');
    expect(isDisabled(within(dialog).getByDisplayValue('已上线'))).toBe(false);
    expect(isDisabled(within(dialog).getByRole('button', { name: '添加选项' }))).toBe(false);
    expect(isDisabled(within(dialog).getAllByRole('button', { name: '删除选项' })[0])).toBe(false);
    expect(isDisabled(within(dialog).getByRole('switch', { name: '多选' }))).toBe(false);
  });

  it('disables the component switch in read only and leaves it usable when editable', () => {
    const { unmount } = render(
      <ParamInputConfigEditor
        open
        readOnly
        componentSwitchEnabled
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        value={staticValue}
      />,
    );
    expect(isDisabled(screen.getByRole('switch', { name: '组件内切换' }))).toBe(true);
    unmount();

    render(
      <ParamInputConfigEditor
        open
        componentSwitchEnabled
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        value={staticValue}
      />,
    );
    expect(isDisabled(screen.getByRole('switch', { name: '组件内切换' }))).toBe(false);
  });

  it('disables condition-field add and delete buttons while read only', () => {
    render(
      <ParamInputConfigEditor
        open
        readOnly
        variant="conditionFields"
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        value={{
          control: 'conditionFilter',
          fields: {
            kind: 'static',
            items: [
              {
                value: 'status',
                label: '状态',
                valueType: 'enum',
                options: [{ value: '1', label: '已上线' }],
              },
            ],
          },
        }}
      />,
    );
    const dialog = screen.getByRole('dialog');
    expect(isDisabled(within(dialog).getByRole('button', { name: /addField/ }))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('button', { name: 'paramInput.conditionFields.deleteField' }))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('button', { name: /addOption/ }))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('button', { name: 'paramInput.conditionFields.deleteOption' }))).toBe(true);
    expect(isDisabled(within(dialog).getByDisplayValue('状态'))).toBe(true);
    expect(isDisabled(within(dialog).getByRole('button', { name: /关\s*闭/ }))).toBe(false);
  });

  it('disables the data-variable refresh button while read only and keeps it usable when editable', () => {
    const variable = {
      id: 'org',
      name: '组织',
      dataSourceId: 1,
      valueField: 'id',
      params: {},
    };
    const { unmount } = render(
      <ParamInputConfigEditor
        open
        readOnly
        dataVariables={[variable]}
        onCreateDataVariable={vi.fn()}
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        value={{ control: 'dataVariable', dataVariableId: 'org' }}
      />,
    );
    expect(isDisabled(screen.getByRole('button', { name: '刷新' }))).toBe(true);
    expect(screen.getAllByRole('combobox').every((box) => isDisabled(box))).toBe(true);
    unmount();

    render(
      <ParamInputConfigEditor
        open
        dataVariables={[variable]}
        onCreateDataVariable={vi.fn()}
        onCancel={vi.fn()}
        onConfirm={vi.fn()}
        value={{ control: 'dataVariable', dataVariableId: 'org' }}
      />,
    );
    expect(isDisabled(screen.getByRole('button', { name: '刷新' }))).toBe(false);
  });
});
