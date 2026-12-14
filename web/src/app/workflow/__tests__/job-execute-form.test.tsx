import './test-mocks';

import { App } from 'antd';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { IntlProvider } from 'react-intl';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { JobExecuteForm } from '../components/job-execute-form';
import { WORKFLOW_REFERENCE_MIME } from '../components/schema-node-form';
import type { DataReferenceOption } from '../lib/data-references';

vi.mock('@/utils/request', () => ({
  default: () => ({ get: vi.fn().mockResolvedValue({ items: [] }), post: vi.fn(), put: vi.fn(), del: vi.fn() }),
}));

describe('作业执行脚本本地暂存', () => {
  afterEach(cleanup);
  beforeAll(() => {
    Object.defineProperty(window, 'matchMedia', {
      configurable: true,
      value: vi.fn().mockImplementation(() => ({
        matches: false,
        addListener: vi.fn(),
        removeListener: vi.fn(),
        addEventListener: vi.fn(),
        removeEventListener: vi.fn(),
        dispatchEvent: vi.fn(),
      })),
    });
  });

  it('切换脚本类型时本地暂存，写回节点的只有当前类型', () => {
    let value: Record<string, unknown> = {
      script_type: 'shell',
      script_content: 'echo hello',
      targets: [],
    };
    const onChange = vi.fn((next: Record<string, unknown>) => {
      value = next;
      rerender(<IntlProvider locale="zh-CN" messages={{}}><App><JobExecuteForm
        value={value}
        references={[]}
        readOnly={false}
        onChange={onChange}
      /></App></IntlProvider>);
    });

    const { rerender } = render(<IntlProvider locale="zh-CN" messages={{}}><App><JobExecuteForm
      value={value}
      references={[]}
      readOnly={false}
      onChange={onChange}
    /></App></IntlProvider>);

    const editor = screen.getByLabelText('script-editor-shell');
    expect(editor).toHaveProperty('value', 'echo hello');
    fireEvent.change(editor, { target: { value: 'echo hello#edited' } });
    expect(value).toEqual(expect.objectContaining({ script_type: 'shell', script_content: 'echo hello#edited' }));

    fireEvent.click(screen.getByRole('button', { name: 'powershell' }));
    expect(value).toEqual(expect.objectContaining({ script_type: 'powershell', script_content: expect.stringContaining('$envName = $args[0]') }));
    expect(screen.getByTestId('script-editor-lang').textContent).toBe('powershell');

    fireEvent.change(screen.getByLabelText('script-editor-powershell'), { target: { value: 'Write-Host ok' } });
    expect(value).toEqual(expect.objectContaining({ script_type: 'powershell', script_content: 'Write-Host ok' }));

    fireEvent.click(screen.getByRole('button', { name: 'shell' }));
    expect(value).toEqual(expect.objectContaining({ script_type: 'shell', script_content: 'echo hello#edited' }));
    expect(screen.getByLabelText('script-editor-shell')).toHaveProperty('value', 'echo hello#edited');
    expect(screen.getByRole('button', { name: '脚本输出说明' })).not.toBeNull();
  });

  it('新建节点的四种脚本带上作业平台临时输入的默认底稿', () => {
    let value: Record<string, unknown> = { script_type: 'shell', script_content: '', targets: [] };
    const onChange = vi.fn((next: Record<string, unknown>) => {
      value = next;
    });
    render(<IntlProvider locale="zh-CN" messages={{}}><App><JobExecuteForm
      value={value}
      references={[]}
      readOnly={false}
      onChange={onChange}
    /></App></IntlProvider>);

    expect(screen.getByLabelText('script-editor-shell')).toHaveProperty('value', expect.stringContaining('在此处编写脚本逻辑'));
    expect(value.script_content).toEqual(expect.stringContaining('job_success() {'));
    expect(value.script_content).toContain('# env_name="$1"');

    fireEvent.click(screen.getByRole('button', { name: 'bat' }));
    expect(value.script_content).toContain('REM 示例：依次填写 prod 和 7，用 %~1 读取 prod，用 %~2 读取 7。');
    fireEvent.click(screen.getByRole('button', { name: 'python' }));
    expect(value.script_content).toContain('# env_name, days = sys.argv[1], sys.argv[2]');
    fireEvent.click(screen.getByRole('button', { name: 'powershell' }));
    expect(value.script_content).toContain('# $days = $args[1]');
    fireEvent.click(screen.getByRole('button', { name: 'shell' }));
    expect(value.script_content).toEqual(expect.stringContaining('# ---------- 结束 ----------'));
  });

  it('参数区可以修改节点名称', () => {
    const onNodeTitleChange = vi.fn();
    render(<IntlProvider locale="zh-CN" messages={{}}><App><JobExecuteForm
      value={{ script_type: 'shell', script_content: '', targets: [] }}
      references={[]}
      nodeTitle="作业执行"
      readOnly={false}
      onChange={vi.fn()}
      onNodeTitleChange={onNodeTitleChange}
    /></App></IntlProvider>);

    fireEvent.change(screen.getByDisplayValue('作业执行'), { target: { value: '巡检脚本' } });
    expect(onNodeTitleChange).toHaveBeenCalledWith('巡检脚本');
  });

  const messageReference: DataReferenceOption = {
    label: '事件触发器（NATS） · 告警/输入内容', value: '${workflow.input.message}', type: 'string', source: '触发输入', sourceKind: 'trigger',
  };

  const arrayReference: DataReferenceOption = {
    label: '触发输入 · 用户', value: '${workflow.input.user_ids}', type: 'array', source: '触发输入', sourceKind: 'trigger',
  };

  function dragData(expression: string) {
    return {
      dropEffect: 'none',
      effectAllowed: 'copy',
      types: [WORKFLOW_REFERENCE_MIME, 'text/plain'],
      getData: (format: string) => [WORKFLOW_REFERENCE_MIME, 'text/plain'].includes(format) ? expression : '',
    };
  }

  function renderWithBindings(inputs: Record<string, unknown>, references = [messageReference, arrayReference]) {
    let value = inputs;
    const form = () => <IntlProvider locale="zh-CN" messages={{}}><App><JobExecuteForm
      value={value}
      references={references}
      readOnly={false}
      onChange={onChange}
    /></App></IntlProvider>;
    const onChange = vi.fn((next: Record<string, unknown>) => {
      value = next;
      rerender(form());
    });
    const { rerender } = render(form());
    return { onChange, getValue: () => value };
  }

  it('沿用旧参数的空格分词，编辑脚本保留存量格式，改参数时保留空值与换行', async () => {
    const { getValue } = renderWithBindings({
      script_type: 'shell',
      script_content: 'echo hello',
      execution_params: 'a b',
      targets: [],
    });
    expect(screen.getByRole('textbox', { name: '参数 1' })).toHaveProperty('value', 'a');
    expect(screen.getByRole('textbox', { name: '参数 2' })).toHaveProperty('value', 'b');
    const paramsItem = screen.getByRole('group', { name: '执行参数' }).closest('.ant-form-item');
    const paramsHelp = paramsItem?.querySelector('[aria-label="question-circle"]');
    expect(paramsHelp).not.toBeNull();
    await userEvent.hover(paramsHelp!);
    expect((await screen.findByRole('tooltip')).textContent).toContain('可手填或拖入上游字段');

    fireEvent.change(screen.getByLabelText('script-editor-shell'), { target: { value: 'echo revised' } });
    expect(getValue()).toHaveProperty('execution_params', 'a b');
    expect(getValue()).not.toHaveProperty('execution_param_bindings');

    fireEvent.click(screen.getByRole('button', { name: '添加参数' }));
    fireEvent.change(screen.getByRole('textbox', { name: '参数 2' }), { target: { value: ' two words\n line two ' } });
    expect(getValue()).not.toHaveProperty('execution_params');
    expect(getValue().execution_param_bindings).toEqual([
      { kind: 'literal', value: 'a' },
      { kind: 'literal', value: ' two words\n line two ' },
      { kind: 'literal', value: '' },
    ]);
  });

  it('向执行参数重复拖入同一数组字段，各保留一个位置，并拒绝敏感来源和无效路径', () => {
    const sensitive = { ...messageReference, sensitive: true };
    const filteredPath = { ...arrayReference, value: '${agent.output.users[*]}' };
    const { getValue, onChange } = renderWithBindings({
      script_type: 'shell',
      script_content: 'echo hello',
      execution_params: 'a',
      targets: [],
    }, [sensitive, arrayReference, filteredPath]);
    const area = screen.getByRole('group', { name: '执行参数' });
    fireEvent.drop(area, { dataTransfer: dragData(arrayReference.value) });
    fireEvent.drop(area, { dataTransfer: dragData(arrayReference.value) });
    fireEvent.drop(area, { dataTransfer: dragData(sensitive.value) });
    fireEvent.drop(area, { dataTransfer: dragData(filteredPath.value) });

    expect(onChange).toHaveBeenCalledTimes(2);
    expect(getValue()).not.toHaveProperty('execution_params');
    expect(getValue().execution_param_bindings).toEqual([
      { kind: 'literal', value: 'a' },
      { kind: 'reference', expression: arrayReference.value },
      { kind: 'reference', expression: arrayReference.value },
    ]);
  });

  it('拖入脚本时一次写回取参表达式及绑定，清空靠前参数时保持位置', () => {
    const { getValue, onChange } = renderWithBindings({
      script_type: 'shell',
      script_content: 'value=\nexit 0',
      execution_params: 'prod',
      targets: [],
    });
    const editor = screen.getByLabelText('script-editor-shell');
    if (!(editor instanceof HTMLTextAreaElement)) throw new Error('Script editor text area is missing');
    editor.setSelectionRange(6, 6);
    fireEvent.drop(editor, { dataTransfer: dragData(messageReference.value) });

    expect(onChange).toHaveBeenCalledTimes(1);
    expect(getValue()).toMatchObject({
      script_content: 'value="$2"\nexit 0',
      execution_param_bindings: [
        { kind: 'literal', value: 'prod' },
        { kind: 'reference', expression: messageReference.value },
      ],
    });
    expect(getValue()).not.toHaveProperty('execution_params');
    editor.setSelectionRange(10, 10);
    fireEvent.drop(editor, { dataTransfer: dragData(messageReference.value) });
    expect(onChange).toHaveBeenCalledTimes(2);
    expect(getValue().script_content).toBe('value="$2""$2"\nexit 0');
    expect(getValue().execution_param_bindings).toHaveLength(2);
    expect(screen.queryByRole('button', { name: '删除参数 2' })).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: '清空参数 1，保留位置' }));
    expect(getValue().execution_param_bindings).toEqual([
      { kind: 'literal', value: '' },
      { kind: 'reference', expression: messageReference.value },
    ]);
  });

  it('Bat 的第十项不会插入脚本或迁移原参数', () => {
    const { getValue, onChange } = renderWithBindings({
      script_type: 'bat',
      script_content: '@echo off',
      execution_params: '1 2 3 4 5 6 7 8 9',
    });
    fireEvent.drop(screen.getByLabelText('script-editor-bat'), { dataTransfer: dragData(messageReference.value) });
    expect(onChange).not.toHaveBeenCalled();
    expect(getValue().execution_params).toBe('1 2 3 4 5 6 7 8 9');
  });

  it.each([
    { lang: 'python', prefix: 'value = ', token: "__import__('sys').argv[1]" },
    { lang: 'powershell', prefix: '$value = ', token: '$args[0]' },
    { lang: 'bat', prefix: 'set value=', token: '"%~1"' },
  ])('$lang 插入该语言读取第一个位置参数的语法', ({ lang, prefix, token }) => {
    const { getValue } = renderWithBindings({ script_type: lang, script_content: prefix });
    const editor = screen.getByLabelText(`script-editor-${lang}`);
    if (!(editor instanceof HTMLTextAreaElement)) throw new Error('Script editor text area is missing');
    editor.setSelectionRange(prefix.length, prefix.length);
    fireEvent.drop(editor, { dataTransfer: dragData(messageReference.value) });

    expect(getValue()).toMatchObject({
      script_content: prefix + token,
      execution_param_bindings: [{ kind: 'reference', expression: messageReference.value }],
    });
  });

  it('随脚本语言切换复制当前位置的取值表达式，复制不会修改配置', async () => {
    userEvent.setup();
    const { getValue, onChange } = renderWithBindings({
      script_type: 'shell',
      script_content: 'echo ok',
      execution_param_bindings: [{ kind: 'reference', expression: messageReference.value }],
    });
    const expressions = [
      ['shell', '$1'],
      ['powershell', '$args[0]'],
      ['python', "__import__('sys').argv[1]"],
      ['bat', '%~1'],
    ];

    for (const [lang, expression] of expressions) {
      if (getValue().script_type !== lang) fireEvent.click(screen.getByRole('button', { name: lang }));
      const saved = getValue();
      onChange.mockClear();
      await act(async () => {
        fireEvent.click(screen.getByRole('button', { name: '复制参数 1 的取值表达式' }));
      });
      expect(await navigator.clipboard.readText()).toBe(expression);
      expect(onChange).not.toHaveBeenCalled();
      expect(getValue()).toBe(saved);
    }
  });

  it('只读时可复制 Shell 的第十项，Bat 的第十项禁用复制', async () => {
    userEvent.setup();
    const onChange = vi.fn();
    const stored = 'one two three four five six seven eight nine ten';
    const form = (lang: 'shell' | 'bat') => (
      <IntlProvider locale="zh-CN" messages={{}}><App><JobExecuteForm
        value={{ script_type: lang, script_content: 'echo ok', execution_params: stored }}
        references={[]}
        readOnly
        onChange={onChange}
      /></App></IntlProvider>
    );
    const { rerender } = render(form('shell'));
    const buttonOptions = { name: '复制参数 10 的取值表达式' };
    await act(async () => {
      fireEvent.click(screen.getByRole('button', buttonOptions));
    });
    expect(await navigator.clipboard.readText()).toBe('${10}');
    expect(onChange).not.toHaveBeenCalled();

    rerender(form('bat'));
    const unsupported = screen.getByRole('button', buttonOptions);
    expect(unsupported).toHaveProperty('disabled', true);
    fireEvent.click(unsupported);
    expect(await navigator.clipboard.readText()).toBe('${10}');
    expect(onChange).not.toHaveBeenCalled();
  });

  it('已有字面数据维持 JSON 类型，其他参数可继续追加', () => {
    const bindings = [{ kind: 'literal', value: [0, false, null] }];
    const { getValue } = renderWithBindings({ script_content: 'echo hello', execution_param_bindings: bindings });
    expect(screen.getByRole('textbox', { name: '参数 1' })).toHaveProperty('value', '[0,false,null]');
    fireEvent.click(screen.getByRole('button', { name: '添加参数' }));
    expect(getValue().execution_param_bindings).toEqual([...bindings, { kind: 'literal', value: '' }]);
  });

  it('超限存量参数可从末尾删减，达标后才保存为绑定列表', () => {
    const params = Array.from({ length: 52 }, (_, index) => String(index));
    const { getValue, onChange } = renderWithBindings({ script_content: 'echo ok', execution_params: params.join(' ') });
    fireEvent.change(screen.getByRole('textbox', { name: '参数 2' }), { target: { value: 'changed' } });
    expect(onChange).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: '删除参数 52' }));
    expect(getValue()).toHaveProperty('execution_params', params.slice(0, 51).join(' '));
    expect(getValue()).not.toHaveProperty('execution_param_bindings');
    fireEvent.click(screen.getByRole('button', { name: '删除参数 51' }));
    expect(getValue()).not.toHaveProperty('execution_params');
    expect(getValue().execution_param_bindings).toHaveLength(50);
  });
});
