import { Form, Input } from 'antd';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { required } from '../formRules';

describe('required', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('每个字段保留独立规则，区分默认消息和自定义空消息', () => {
    expect(required()).toStrictEqual([{ required: true }]);
    expect(required()[0]).not.toBe(required()[0]);
    expect(required('')).toStrictEqual([{ required: true, message: '' }]);
  });

  it('原生表单展示字段错误，填入有效值后按原名称提交', async () => {
    vi.stubGlobal('matchMedia', () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }));
    const submit = vi.fn();
    render(
      <Form onFinish={submit}>
        <Form.Item name="title" label="标题" rules={required('请输入标题')}>
          <Input />
        </Form.Item>
        <button type="submit">保存</button>
      </Form>
    );
    const button = screen.getByRole('button', { name: '保存' });
    fireEvent.click(button);
    expect(await screen.findByText('请输入标题')).toBeTruthy();
    expect(submit).not.toHaveBeenCalled();
    fireEvent.change(screen.getByLabelText('标题'), { target: { value: '测试' } });
    fireEvent.click(button);
    await waitFor(() => expect(submit).toHaveBeenCalledWith({ title: '测试' }));
  });
});
