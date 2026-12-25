import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { Form, Select } from 'antd';
import { afterEach, expect, it, vi } from 'vitest';
import { cloudRegionOptions } from '../cloudRegionOptions';

afterEach(() => { vi.unstubAllGlobals(); });

it('submits the numeric zero when a user selects the default region', async () => {
  vi.stubGlobal('matchMedia', () => ({ matches: false, addListener: vi.fn(), removeListener: vi.fn() }));
  const onFinish = vi.fn();
  const regions = [{ proxy_id: '0', proxy_name: 'default' }, { proxy_id: '1', proxy_name: 'other' }];
  render(
    <Form onFinish={onFinish}>
      <Form.Item name="cloud"><Select showSearch>{cloudRegionOptions(regions)}</Select></Form.Item>
      <button type="submit">Apply</button>
    </Form>,
  );

  fireEvent.mouseDown(screen.getByRole('combobox'));
  fireEvent.click(await screen.findByText('default', { selector: '.ant-select-item-option-content' }));
  fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
  await waitFor(() => expect(onFinish).toHaveBeenCalledWith({ cloud: 0 }));
});
