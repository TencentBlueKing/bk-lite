import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { Form } from 'antd';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';

import { PromqlQueryInput } from '@/app/ops-analysis/components/promqlQueryInput';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
  }),
}));

beforeAll(() => {
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    value: () => ({
      matches: false,
      media: '',
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false,
    }),
  });
});

afterEach(cleanup);

const Harness: React.FC = () => {
  const [form] = Form.useForm();
  const query = Form.useWatch(['params', 'query'], form);
  return (
    <Form form={form} initialValues={{ params: { query: [{ legend: '', query: 'up' }, { legend: '', query: 'down' }] } }}>
      <Form.Item name={['params', 'query']}>
        <PromqlQueryInput t={(key) => key} />
      </Form.Item>
      <output>{JSON.stringify(query ?? null)}</output>
    </Form>
  );
};

const SingleHarness: React.FC = () => {
  const [form] = Form.useForm();
  const query = Form.useWatch(['params', 'query'], form);
  return (
    <Form form={form} initialValues={{ params: { query: 'up' } }}>
      <Form.Item name={['params', 'query']}>
        <PromqlQueryInput t={(key) => key} />
      </Form.Item>
      <output>{JSON.stringify(query ?? null)}</output>
    </Form>
  );
};

describe('promql query input', () => {
  it('keeps the legend when only one query remains', () => {
    render(<Harness />);
    expect(screen.getAllByRole('textbox', { name: 'dashboard.promqlLegend' })).toHaveLength(2);
    fireEvent.click(screen.getAllByRole('button', { name: /common.delete/ })[0]);
    expect(screen.getAllByRole('textbox', { name: 'dashboard.promqlLegend' })).toHaveLength(1);
    expect(screen.getAllByRole('textbox')).toHaveLength(2);
    expect(screen.queryByRole('button', { name: /common.delete/ })).toBeNull();
    expect(document.querySelector('output')?.textContent).toBe('"down"');
  });

  it('shows the same legend and two-line statement for one query', () => {
    render(<SingleHarness />);
    const legend = screen.getByRole('textbox', { name: 'dashboard.promqlLegend' });
    const statement = legend.parentElement?.querySelector('textarea');
    expect(screen.queryByRole('button', { name: 'dashboard.promqlDrag' })).toBeNull();
    expect(legend.parentElement?.querySelector('button')).toBeNull();
    expect(statement).toHaveProperty('rows', 2);
    expect(statement?.getAttribute('placeholder')).toBe('common.inputTip');
    expect(screen.queryByText('dashboard.promqlHelp')).toBeNull();
    fireEvent.change(legend, { target: { value: '在线' } });
    expect(document.querySelector('output')?.textContent).toBe(
      JSON.stringify([{ legend: '在线', query: 'up' }]),
    );
  });

  it('puts a resizable two-line statement beside the legend', () => {
    render(<Harness />);
    const legend = screen.getAllByRole('textbox', { name: 'dashboard.promqlLegend' })[0];
    const row = legend.parentElement;
    const statement = row?.querySelector('textarea');
    expect(screen.getAllByRole('button', { name: 'dashboard.promqlDrag' })).toHaveLength(2);
    expect(screen.queryByRole('button', { name: 'dashboard.promqlMoveUp' })).toBeNull();
    expect(screen.queryByRole('button', { name: 'dashboard.promqlMoveDown' })).toBeNull();
    expect(row?.querySelectorAll('button').length).toBe(2);
    expect(statement).toHaveProperty('rows', 2);
    expect(statement?.getAttribute('placeholder')).toBe('common.inputTip');
    expect(row?.textContent).not.toContain('dashboard.promqlHelp');
  });
});
