import React from 'react';
import { act, cleanup, render } from '@testing-library/react';
import { Form, type FormInstance } from 'antd';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { useDockerVectorFormItems } from '../dockerVectorFormItems';
import { useFileVectorFormItems } from '../fileVectorFormItems';
import { useFlowsPacketbeatFormItems } from '../flowsPacketbeatFormItems';
import { useHttpPacketbeatFormItems } from '../httpPacketbeatFormItems';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/components/permission', () => ({ default: () => null }));

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({
    matches: false, addListener: vi.fn(), removeListener: vi.fn(),
    addEventListener: vi.fn(), removeEventListener: vi.fn()
  }));
  vi.stubGlobal('ResizeObserver', class {
    observe() {}
    unobserve() {}
    disconnect() {}
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function mount(useItems: typeof useFileVectorFormItems) {
  const ref = React.createRef<FormInstance>();
  function Configuration() {
    const { getCommonFormItems } = useItems();
    return (
      <Form ref={ref} initialValues={{ ports: ['80'] }}>
        {getCommonFormItems({ disabledFormItems: { multiline_start_pattern: true } })}
      </Form>
    );
  }
  const view = render(<Configuration />);
  return { form: ref.current!, view };
}

describe('采集器表单', () => {
  it.each([
    ['Docker', useDockerVectorFormItems, '^[^\\s]'],
    ['File', useFileVectorFormItems, '^\\d{4}-\\d{2}-\\d{2}']
  ] as const)('按采集源展示多行起始表达式和禁用状态 %s', (_, useItems, placeholder) => {
    const { form, view } = mount(useItems);
    expect(view.queryByPlaceholderText(placeholder)).toBeNull();
    act(() => form.setFieldValue(['multiline', 'enabled'], true));
    expect(view.getByPlaceholderText(placeholder).hasAttribute('disabled')).toBe(true);
    act(() => form.setFieldValue(['multiline', 'enabled'], false));
    expect(view.queryByPlaceholderText(placeholder)).toBeNull();
  });

  it.each([
    ['HTTP', useHttpPacketbeatFormItems, false],
    ['Flows', useFlowsPacketbeatFormItems, true]
  ] as const)('仅流量采集允许关闭 HTTP 时跳过端口校验 %s', async (_, useItems, optional) => {
    const { form } = mount(useItems);
    await act(async () => {
      form.setFieldsValue({ enable_http: false, ports: [] });
      const validate = () => form.validateFields(['ports']);
      const required = { errorFields: [{ name: ['ports'], errors: ['common.required'] }] };
      if (optional) await expect(validate()).resolves.toEqual({ ports: [] });
      else await expect(validate()).rejects.toMatchObject(required);
      form.setFieldValue('enable_http', true);
      await expect(validate()).rejects.toMatchObject(required);
      form.setFieldValue('ports', ['65536']);
      await expect(validate()).rejects.toMatchObject({
        errorFields: [{ name: ['ports'], errors: ['log.integration.httpPortsInvalid'] }]
      });
      form.setFieldValue('ports', ['80', '443']);
      await expect(validate()).resolves.toEqual({ ports: ['80', '443'] });
    });
  });
});
