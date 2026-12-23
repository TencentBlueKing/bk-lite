import { fireEvent, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { renderItsm } from '../test-utils';
import { IntegrationNodeSettings } from './integration-node-settings';

vi.mock('../api/useItsmApi', () => ({ useItsmApi: () => ({ ready: false }) }));

it('流程设计器保留通知渠道的具名变量和位置变量', () => {
  const onChange = vi.fn();
  const config = { integration_id: 1 };
  renderItsm(<IntegrationNodeSettings config={config} onChange={onChange} />);
  const editor = screen.getByRole('textbox', { name: '输入参数' });
  for (const template_params of [{ sn: '${ticket.sn}', title: '${form.title}' }, ['${form.title}', '${ticket.sn}']]) {
    const inputs = { channel_id: 1, channel_type: 'sms', content: '工单提醒', receivers: ['1'], template_params };
    fireEvent.change(editor, { target: { value: JSON.stringify(inputs) } });
    expect(onChange).toHaveBeenLastCalledWith({ ...config, inputs });
  }
});
