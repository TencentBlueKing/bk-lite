import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Form, Input } from 'antd';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import React, { useEffect } from 'react';
import type { DatasourceItem } from '@/app/ops-analysis/types/dataSource';
import { buildChartRoleFields } from '../chartRoleFieldsSection';
import { LineBarOverlayFields, numericSettingsLabelKey } from '../lineBarOverlayFields';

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

afterEach(cleanup);

const options = [
  { label: 'created', value: 'created' },
  { label: 'desk (工位)', value: 'desk' },
  { label: 'defect', value: 'defect' },
];

const source = { id: 1 } as DatasourceItem;

const toggle = () => screen.getByTestId('line-bar-overlay');

const expanded = () => toggle().getAttribute('aria-expanded') === 'true';

describe('LineBarOverlayFields', () => {
  it('keeps overlay out of the shared role builder and starts collapsed', () => {
    expect(buildChartRoleFields('line', (key) => key, false).map((role) => role.name)).toEqual([
      'dimensionField',
      'valueFields',
      'seriesField',
    ]);
    render(
      <Form>
        <LineBarOverlayFields
          t={(key) => key}
          chartType="line"
          selectedDataSource={source}
          options={options}
        />
      </Form>,
    );
    expect(screen.getByText('dashboard.overlayBarTitle')).toBeTruthy();
    expect(expanded()).toBe(false);
    expect(screen.getByTestId('line-bar-overlay-chevron').className).toContain('-rotate-90');
    expect(screen.getByTestId('line-bar-overlay-summary').textContent).toBe('');
    expect(screen.getByTestId('line-bar-overlay-body').hidden).toBe(true);
    expect(screen.queryByText('dashboard.overlayRightAxis')).toBeNull();
    expect(screen.queryByText('dashboard.stackBars')).toBeNull();
    expect(screen.queryByRole('button', { name: /overlaySettings/ })).toBeNull();
    expect(document.querySelector('.rounded-xl')).toBeNull();

    fireEvent.click(toggle());
    expect(expanded()).toBe(true);
    expect(screen.getByTestId('line-bar-overlay-chevron').className).not.toContain('-rotate-90');
    expect(screen.getByTestId('line-bar-overlay-summary', { hidden: true }).hidden).toBe(true);
    expect(screen.getByText('dashboard.lineBarValueFields')).toBeTruthy();
    expect(screen.getByText('dashboard.lineBarSeriesField')).toBeTruthy();
    expect(screen.queryByText('dashboard.lineBarCategoryField')).toBeNull();
    expect(screen.queryByText('dashboard.overlayRightAxis')).toBeNull();
  });

  it('shows the line title on a bar and reveals the right axis only after a field is chosen', async () => {
    let formApi: ReturnType<typeof Form.useForm>[0] | undefined;
    const Ready = () => {
      const [form] = Form.useForm();
      useEffect(() => {
        formApi = form;
      }, [form]);
      return (
        <Form form={form} initialValues={{ valueFields: ['created'] }}>
          <LineBarOverlayFields
            t={(key) => key}
            chartType="bar"
            selectedDataSource={source}
            options={options}
          />
        </Form>
      );
    };
    render(<Ready />);
    expect(screen.getByText('dashboard.overlayLineTitle')).toBeTruthy();
    expect(expanded()).toBe(false);
    fireEvent.click(toggle());
    expect(screen.getByText('dashboard.lineBarValueFields')).toBeTruthy();
    expect(screen.getByText('dashboard.lineBarSeriesField')).toBeTruthy();
    expect(screen.queryByText('dashboard.overlayRightAxis')).toBeNull();
    expect(screen.queryByText('dashboard.stackBars')).toBeNull();

    await act(async () => {
      formApi?.setFieldValue('overlayFields', ['desk']);
    });
    await waitFor(() => {
      expect(screen.getByText('dashboard.overlayRightAxis')).toBeTruthy();
    });
    expect(expanded()).toBe(true);
    expect(screen.queryByText('dashboard.stackBars')).toBeNull();
    expect(screen.queryByText('topology.nodeConfig.unit')).toBeNull();

    await act(async () => {
      formApi?.setFieldValue('overlayRightAxis', true);
    });
    await waitFor(() => {
      expect(screen.getByText('dashboard.rightAxisNumericSettings')).toBeTruthy();
    });
    expect(screen.getByText('topology.nodeConfig.unit')).toBeTruthy();
    expect(screen.getAllByText('topology.nodeConfig.customSuffix').length).toBeGreaterThan(0);
    expect(document.querySelector('.grid-cols-2')).toBeTruthy();

    await act(async () => {
      formApi?.setFieldValue('overlayUnitId', 'none');
    });
    await waitFor(() => {
      expect(screen.queryByText('topology.nodeConfig.customSuffix')).toBeNull();
    });

    await act(async () => {
      formApi?.setFieldValue('overlayRightAxis', false);
    });
    await waitFor(() => {
      expect(screen.queryByText('dashboard.rightAxisNumericSettings')).toBeNull();
    });
    expect(screen.queryByText('topology.nodeConfig.unit')).toBeNull();
  });

  it('stays collapsed until the user opens it, then keeps that choice while editing', async () => {
    let formApi: ReturnType<typeof Form.useForm>[0] | undefined;
    const Ready = ({ token }: { token: string }) => {
      const [form] = Form.useForm();
      useEffect(() => {
        formApi = form;
      }, [form]);
      return (
        <Form
          form={form}
          initialValues={{ overlayFields: ['desk', 'defect'], overlayRightAxis: true }}
        >
          <LineBarOverlayFields
            t={(key) => key}
            chartType="line"
            selectedDataSource={source}
            options={options}
            resetToken={token}
          />
        </Form>
      );
    };
    const view = render(<Ready token="open-a" />);
    expect(expanded()).toBe(false);
    expect(screen.getByTestId('line-bar-overlay-body').hidden).toBe(true);
    expect(screen.getByTestId('line-bar-overlay-summary').textContent).toBe('工位 · defect');
    expect(screen.getByText('dashboard.overlayRightAxis').closest('[hidden]')).toBe(
      screen.getByTestId('line-bar-overlay-body'),
    );
    expect(screen.getByText('dashboard.stackBars').closest('[hidden]')).toBe(
      screen.getByTestId('line-bar-overlay-body'),
    );
    expect(screen.queryByText('未配置')).toBeNull();

    fireEvent.click(toggle());
    expect(screen.getByText('desk (工位)')).toBeTruthy();
    expect(document.querySelector('.ant-switch-checked')).toBeTruthy();
    expect(screen.getByText('dashboard.overlayRightAxis')).toBeTruthy();
    expect(screen.getByText('dashboard.stackBars')).toBeTruthy();
    expect(screen.getByText('dashboard.sortByValue')).toBeTruthy();
    expect(screen.getByText('dashboard.displayCount')).toBeTruthy();
    const count = screen.getByPlaceholderText('dashboard.displayCountPlaceholder');
    const barRow = count.closest('.grid');
    expect(barRow?.className).toContain('grid-cols-4');
    expect(barRow?.className).toContain('[&_.ant-form-item]:!mb-0');
    expect(count.closest('.ant-form-item')?.className).toContain('col-span-2');
    expect(screen.getByText('dashboard.sortByValue').closest('.ant-form-item')?.className).toContain('col-span-1');
    expect(screen.getByText('dashboard.stackBars').closest('.ant-form-item')?.className).toContain('col-span-1');
    expect(screen.getByLabelText('dashboard.chartDisplayTimeIgnored')).toBeTruthy();
    expect(count.closest('[data-testid="line-bar-overlay-body"]')).toBeTruthy();
    expect(barRow?.parentElement?.className).toContain('border-t');
    expect(barRow?.closest('.rounded-xl')).toBeNull();
    expect(screen.getByText('dashboard.rightAxisNumericSettings')).toBeTruthy();
    expect(screen.getByTestId('line-bar-overlay-body').className).toContain('pl-5');

    await act(async () => {
      formApi?.setFieldValue('overlayFields', ['defect']);
    });
    expect(expanded()).toBe(true);
    expect(screen.getByText('dashboard.overlayRightAxis')).toBeTruthy();

    fireEvent.click(toggle());
    expect(expanded()).toBe(false);
    expect(screen.getByTestId('line-bar-overlay-summary').textContent).toBe('defect');

    fireEvent.click(toggle());
    view.rerender(<Ready token="open-b" />);
    expect(expanded()).toBe(false);
    expect(screen.getByTestId('line-bar-overlay-summary').textContent).toBe('defect');
  });

  it('names the shared numeric settings by whether the right axis is on', () => {
    expect(numericSettingsLabelKey('line', false)).toBe('dashboard.numericSettings');
    expect(numericSettingsLabelKey('bar', false)).toBe('dashboard.numericSettings');
    expect(numericSettingsLabelKey('line', true)).toBe('dashboard.leftAxisNumericSettings');
    expect(numericSettingsLabelKey('bar', true)).toBe('dashboard.leftAxisNumericSettings');
    expect(numericSettingsLabelKey('pie', true)).toBe('dashboard.numericSettings');
  });

  it('keeps the overlay when the main chart uses a series field', async () => {
    let formApi: ReturnType<typeof Form.useForm>[0] | undefined;
    const Ready = () => {
      const [form] = Form.useForm();
      useEffect(() => {
        formApi = form;
      }, [form]);
      return (
        <Form
          form={form}
          initialValues={{
            dimensionField: 'month',
            seriesField: 'stage',
            overlayFields: ['desk'],
            overlaySeriesField: 'created',
            overlayRightAxis: true,
            overlayUnit: '次',
          }}
        >
          <Form.Item name="seriesField" hidden>
            <Input />
          </Form.Item>
          <LineBarOverlayFields
            t={(key) => key}
            chartType="line"
            selectedDataSource={source}
            options={options}
          />
        </Form>
      );
    };
    render(<Ready />);
    expect(formApi?.getFieldValue('overlayFields')).toEqual(['desk']);
    expect(formApi?.getFieldValue('overlaySeriesField')).toBe('created');
    expect(formApi?.getFieldValue('overlayRightAxis')).toBe(true);
    expect(formApi?.getFieldValue('overlayUnit')).toBe('次');
    expect(screen.getByTestId('line-bar-overlay-summary').textContent).toBe('工位 · created');
    await act(async () => {
      formApi?.setFieldValue('seriesField', 'defect');
    });
    expect(formApi?.getFieldValue('overlayFields')).toEqual(['desk']);
    expect(document.querySelector('.ant-select-disabled')).toBeNull();
  });

  it('opens a collapsed overlay and scrolls to a right-axis field that failed validation', async () => {
    let formApi: ReturnType<typeof Form.useForm>[0] | undefined;
    const Ready = () => {
      const [form] = Form.useForm();
      useEffect(() => {
        formApi = form;
      }, [form]);
      return (
        <Form
          form={form}
          initialValues={{
            overlayFields: ['desk'],
            overlayRightAxis: true,
          }}
        >
          <LineBarOverlayFields
            t={(key) => key}
            chartType="line"
            selectedDataSource={source}
            options={options}
          />
        </Form>
      );
    };
    render(<Ready />);
    expect(expanded()).toBe(false);
    const scroll = vi.spyOn(formApi!, 'scrollToField');
    await act(async () => {
      formApi?.setFields([{
        name: 'overlayConversionFactor',
        errors: ['bad'],
      }]);
    });
    await waitFor(() => {
      expect(expanded()).toBe(true);
    });
    expect(scroll).toHaveBeenCalledWith('overlayConversionFactor', { block: 'center' });
    expect(screen.getByText('dashboard.rightAxisNumericSettings')).toBeTruthy();
  });
});
