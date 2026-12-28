import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Form } from 'antd';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { TargetFields, maskedFieldHandlers } from './debugToolCommon';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

beforeEach(() => {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }));
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it.each([
  ['port', 'CollectTool.port', 623],
  ['snmp_port', 'CollectTool.snmpPort', 161],
] as const)('validates target and submits the %s port field', async (portName, portLabel, port) => {
  const onFinish = vi.fn();
  render(
    <Form initialValues={{ [portName]: port, access_point_id: 'ap-1' }} onFinish={onFinish}>
      <TargetFields
        portName={portName}
        portLabel={portLabel}
        accessPointOptions={[{ value: 'ap-1', label: 'AP 1' }]}
      />
      <button type="submit">Run</button>
    </Form>,
  );

  expect(screen.getByText(portLabel)).toBeTruthy();
  fireEvent.change(screen.getByPlaceholderText('10.0.0.1'), { target: { value: '999.0.0.1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Run' }));
  await screen.findByText('common.inputMsgCollectTool.targetIp');
  expect(onFinish).not.toHaveBeenCalled();

  fireEvent.change(screen.getByPlaceholderText('10.0.0.1'), { target: { value: '10.0.0.1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Run' }));
  await waitFor(() => expect(onFinish).toHaveBeenCalledWith({
    target: '10.0.0.1',
    [portName]: port,
    access_point_id: 'ap-1',
  }));
});

it('clears only the masked sentinel and restores it after an empty prefilled blur', () => {
  const setFieldValue = vi.fn();
  const form = { setFieldValue } as unknown as Parameters<typeof maskedFieldHandlers>[0];
  const handlers = maskedFieldHandlers(form, true)('password');
  const event = (value: string) => ({ target: { value } }) as Parameters<typeof handlers.onFocus>[0];

  handlers.onFocus(event('••••••'));
  handlers.onFocus(event('secret'));
  handlers.onBlur(event('  '));
  handlers.onBlur(event('secret'));
  expect(setFieldValue.mock.calls).toEqual([
    ['password', ''],
    ['password', '••••••'],
  ]);

  setFieldValue.mockClear();
  maskedFieldHandlers(form, false)('password').onBlur(event(''));
  expect(setFieldValue).not.toHaveBeenCalled();
});
