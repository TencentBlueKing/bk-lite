// @vitest-environment jsdom

import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { DatasourceItem, InputOption, ParamItem } from '@/app/ops-analysis/types/dataSource';
import type { WidgetQuerySource } from '@/app/ops-analysis/composedLineBar/querySources';

const optionState = vi.hoisted(() => ({
  status: 'success' as 'idle' | 'loading' | 'success' | 'blocked' | 'error',
  options: [{ label: 'One', value: 'one' }, { label: 'Two', value: 'two' }] as InputOption[],
  runtime: {} as Record<string, unknown>,
}));

vi.mock('@/app/ops-analysis/hooks/useParamInputOptions', () => ({
  useParamInputOptions: (_config: unknown, _loader: unknown, runtime: Record<string, unknown>) => {
    optionState.runtime = runtime;
    return { status: optionState.status, options: optionState.options };
  },
}));

vi.mock('@/app/ops-analysis/components/componentParamSwitchControl', () => ({
  default: ({ value, onChange, options }: {
    value?: string | number | Array<string | number>;
    onChange: (value: string | number | Array<string | number>) => void;
    options: InputOption[];
  }) => <div data-testid="slot-control">
    <span>{JSON.stringify(value ?? null)}</span>
    {options.map((option) => <button key={String(option.value)} onClick={() => onChange(option.value)}>{option.label}</button>)}
  </div>,
}));

import ComposedSlotSwitch, { type ComposedSlotSwitchReport } from '../composedSlotSwitch';

const param = (value: ParamItem['value'] = 'one', multiple = false): ParamItem => ({
  name: 'room', alias_name: 'Room', type: 'string', filterType: 'params', value,
  inputConfig: {
    control: 'select', componentSwitch: true, multiple,
    optionsSource: { type: 'static', staticItems: optionState.options },
  },
});

const source = (id = 1, params: ParamItem[] = [param()]): WidgetQuerySource => ({
  slot: 0, chartType: 'line', dataSource: id, dataSourceParams: params,
});

const report = (spy: ReturnType<typeof vi.fn>): ComposedSlotSwitchReport | undefined =>
  spy.mock.calls.at(-1)?.[0] as ComposedSlotSwitchReport | undefined;

afterEach(() => {
  cleanup();
  optionState.status = 'success';
  optionState.options = [{ label: 'One', value: 'one' }, { label: 'Two', value: 'two' }];
  optionState.runtime = {};
});

describe('composed slot object switch', () => {
  const setup = (initialSource = source()) => {
    const target = document.createElement('div');
    document.body.appendChild(target);
    const onReport = vi.fn();
    const draw = (nextSource: WidgetQuerySource, dataSource?: DatasourceItem) => (
      <ComposedSlotSwitch
        source={nextSource} dataSource={dataSource} enabled reloadKey="board"
        knownDataSources={[]} portalTarget={target} onReport={onReport}
      />
    );
    const view = render(draw(initialSource));
    return {
      onReport,
      rerender: (nextSource: WidgetQuerySource, dataSource?: DatasourceItem) => view.rerender(draw(nextSource, dataSource)),
      dispose: () => target.remove(),
    };
  };

  it('shows saved selection in the portal and reports the picked value', async () => {
    const app = setup();
    expect(screen.getByTestId('slot-control').textContent).toContain('"one"');
    expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: { room: 'one' } });
    fireEvent.click(screen.getByRole('button', { name: 'Two' }));
    await waitFor(() => expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: { room: 'two' } }));
    expect(screen.getByTestId('slot-control').textContent).toContain('"two"');
    app.dispose();
  });

  it('resets a picked value when the source or saved value changes', async () => {
    const app = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Two' }));
    app.rerender(source(2, [param('one')]));
    await waitFor(() => expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: { room: 'one' } }));
    expect(screen.getByTestId('slot-control').textContent).toContain('"one"');
    app.rerender(source(2, [param('two')]));
    await waitFor(() => expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: { room: 'two' } }));
    app.dispose();
  });

  it('holds requests during loading, blocks invalid options, and recovers', async () => {
    optionState.status = 'loading';
    const app = setup();
    expect(report(app.onReport)).toEqual({ gate: 'pending', runtimeParams: {} });
    expect(screen.queryByTestId('slot-control')).toBeNull();
    optionState.status = 'success';
    app.rerender(source());
    await waitFor(() => expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: { room: 'one' } }));
    optionState.status = 'blocked';
    app.rerender(source());
    await waitFor(() => expect(report(app.onReport)).toEqual({ gate: 'blocked', runtimeParams: {} }));
    optionState.status = 'success';
    app.rerender(source());
    await waitFor(() => expect(report(app.onReport)).toEqual({ gate: 'blocked', runtimeParams: {} }));
    optionState.status = 'error';
    app.rerender(source());
    expect(report(app.onReport)).toEqual({ gate: 'blocked', runtimeParams: {} });
    optionState.status = 'success';
    app.rerender(source());
    fireEvent.click(screen.getByRole('button', { name: 'Two' }));
    await waitFor(() => expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: { room: 'two' } }));
    app.dispose();
  });

  it('reports ready without a switch parameter', () => {
    const app = setup(source(1, []));
    expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: {} });
    expect(optionState.runtime.enabled).toBe(false);
    expect(screen.queryByTestId('slot-control')).toBeNull();
    app.dispose();
  });

  it('retains the picked value through an option error', async () => {
    const app = setup();
    fireEvent.click(screen.getByRole('button', { name: 'Two' }));
    optionState.status = 'error';
    app.rerender(source());
    expect(report(app.onReport)).toEqual({ gate: 'blocked', runtimeParams: {} });
    optionState.status = 'success';
    app.rerender(source());
    await waitFor(() => expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: { room: 'two' } }));
    expect(screen.getByTestId('slot-control').textContent).toContain('"two"');
    app.dispose();
  });

  it('passes resolved upstream values to option loading', () => {
    const upstream = { ...param(), inputConfig: {
      control: 'select' as const, componentSwitch: true,
      optionsSource: {
        type: 'dynamic' as const, sourceId: 3, valueField: 'id', labelField: 'name',
        queryParams: { site: { ref: 'site' } },
      },
    } };
    const site: ParamItem = { name: 'site', alias_name: 'Site', type: 'string', filterType: 'params', value: 'A' };
    const app = setup(source(1, [upstream, site]));
    expect(optionState.runtime.resolvedQueryParams).toEqual({ site: 'A' });
    expect(optionState.runtime.optionsBlocked).toBe(false);
    app.rerender(source(1, [upstream, { ...site, value: null }]));
    expect(optionState.runtime.optionsBlocked).toBe(true);
    app.dispose();
  });

  it('keeps a valid multiple selection as a group', () => {
    const app = setup(source(1, [param(['one', 'two'], true)]));
    expect(report(app.onReport)).toEqual({ gate: 'ready', runtimeParams: { room: ['one', 'two'] } });
    expect(screen.getByTestId('slot-control').textContent).toContain('["one","two"]');
    app.dispose();
  });
});
