import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Form } from 'antd';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { SingleValueSettingsSection } from '../singleValueSettingsSection';
import { GaugeSettingsSection } from '../widgetConfig/sections/gaugeSettingsSection';

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
  }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it.each([
  { kind: 'single', message: 'topology.nodeConfig.selectAtLeastOneField' },
  { kind: 'gauge', message: 'topology.nodeConfig.selectDisplayField' },
])('$kind keeps its required-field message and accepts count without a field', async ({ kind, message }) => {
  const Settings = kind === 'single' ? SingleValueSettingsSection : GaugeSettingsSection;
  const save = vi.fn();
  const noop = () => undefined;
  render(
    <Form onFinish={save}>
      <Settings
        t={(key) => key}
        selectedDataSource={{ id: 1 }}
        singleValueTreeData={[]}
        selectedFields={[]}
        loadingSingleValueData={false}
        thresholdColors={[]}
        onFetchSingleValueDataFields={noop}
        onSingleValueFieldChange={noop}
        onThresholdChange={noop}
        onThresholdBlur={noop}
        onAddThreshold={noop}
        onRemoveThreshold={noop}
        compareAvailable
      />
      <button type="submit">save</button>
    </Form>,
  );
  const submit = screen.getByRole('button', { name: 'save' });
  fireEvent.click(submit);
  expect(await screen.findByText(message)).toBeTruthy();
  expect(save).not.toHaveBeenCalled();

  fireEvent.mouseDown(screen.getByLabelText('dashboard.calcMethod'));
  fireEvent.click(await screen.findByText('dashboard.calcCount'));
  fireEvent.click(submit);
  await waitFor(() => expect(save).toHaveBeenCalledWith(
    expect.objectContaining({ scalarCalcMethod: 'count' }),
  ));
});
