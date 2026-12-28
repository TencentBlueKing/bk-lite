import { fireEvent, render, screen } from '@testing-library/react';
import { Form, type FormInstance } from 'antd';
import { createRef } from 'react';
import { IntlProvider } from 'react-intl';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { FormConfig } from '@/app/mlops/types/algorithmConfig';
import { AlgorithmFieldRenderer } from '../AlgorithmFieldRenderer';
import FormPreview from '../algorithm-config/FormPreview';

const config: FormConfig = {
  groups: {
    hyperparams: [{
      title: '基本参数',
      fields: [{ type: 'switch', name: 'enable', label: '启用', defaultValue: true }],
    }],
    preprocessing: [{
      title: '预处理',
      fields: [{
        type: 'inputNumber', name: ['scale', 'size'], label: '尺寸', defaultValue: 5,
        dependencies: [['enable'], ['scale', 'active']], layout: 'horizontal',
      }],
    }],
  },
};

describe('算法表单与配置预览', () => {
  beforeEach(() => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addListener() {}, removeListener() {} }));
  });
  afterEach(() => { vi.unstubAllGlobals(); });

  it('训练表单按全部依赖显示分组，保持嵌套值与开关绑定', () => {
    const form = createRef<FormInstance>();
    const training = (active: boolean) => (
      <IntlProvider locale="zh">
        <Form ref={form}>
          <AlgorithmFieldRenderer config={config} formValues={{ enable: true, scale: { active } }} />
        </Form>
      </IntlProvider>
    );
    const { rerender } = render(training(false));
    expect(screen.queryByText('预处理')).toBeNull();
    rerender(training(true));
    expect(screen.getByText('预处理')).toBeTruthy();
    expect(form.current?.getFieldsValue()).toEqual({ enable: true, scale: { size: 5 } });
    fireEvent.click(screen.getByRole('switch'));
    expect(form.current?.getFieldValue('enable')).toBe(false);
  });

  it('预览忽略依赖，空配置显示编辑提示', () => {
    const preview = (formConfig: FormConfig) => (
      <IntlProvider locale="zh" messages={{ 'algorithmConfig.editJsonConfigHint': '请编辑配置' }}>
        <FormPreview formConfig={formConfig} />
      </IntlProvider>
    );
    const { rerender } = render(preview(config));
    expect(screen.getByText('尺寸')).toBeTruthy();
    rerender(preview({ groups: { hyperparams: [] } }));
    expect(screen.getByText('请编辑配置')).toBeTruthy();
  });
});
