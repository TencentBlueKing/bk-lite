import React from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Form } from 'antd';
import type { FormInstance } from 'antd';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import IMNotificationSendModal from '../IMNotificationSendModal';

vi.mock('@/components/operate-modal', () => ({
  default: ({ open, children }: React.PropsWithChildren<{ open: boolean }>) => (
    open ? <div data-testid="im-send-modal">{children}</div> : null
  ),
}));

beforeAll(() => {
  class ResizeObserverStub {
    observe() {}
    unobserve() {}
    disconnect() {}
  }
  Object.defineProperty(window, 'ResizeObserver', { writable: true, value: ResizeObserverStub });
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

afterEach(() => {
  cleanup();
});

function visibleReceiverOptionTexts() {
  const dropdowns = [...document.querySelectorAll('.ant-select-dropdown')].filter(
    (node) => !node.classList.contains('ant-select-dropdown-hidden'),
  );
  const dropdown = dropdowns.at(-1);
  if (!dropdown) {
    return [];
  }
  return [...dropdown.querySelectorAll('.ant-select-item-option-content')].map(
    (node) => node.textContent || '',
  );
}

function receiverSearchInput() {
  const modal = screen.getByTestId('im-send-modal');
  const comboboxes = modal.querySelectorAll('.ant-select-selection-search-input');
  const input = comboboxes.item(1) as HTMLInputElement | null;
  if (!input) {
    throw new Error('receiver search input not found');
  }
  return input;
}

function SendModalHarness({
  formRef,
}: {
  formRef: { current: FormInstance | null };
}) {
  const [form] = Form.useForm();
  formRef.current = form;
  return (
    <IMNotificationSendModal
      open
      loading={false}
      form={form}
      channelOptions={[{ value: 1, label: 'WeCom' }]}
      receiverOptions={[
        { value: 42, label: '张嘉' },
        { value: 7, label: 'Alice' },
      ]}
      receiversLoading={false}
      selectedChannelId={1}
      t={(key) => key}
      onOk={() => undefined}
      onCancel={() => undefined}
      onChannelChange={() => undefined}
    />
  );
}

describe('IMNotificationSendModal receiver search', () => {
  it('filters by display name and keeps the selected value as the platform user id', async () => {
    const user = userEvent.setup();
    const formRef: { current: FormInstance | null } = { current: null };
    render(<SendModalHarness formRef={formRef} />);

    await user.click(receiverSearchInput());
    await waitFor(() => {
      expect(visibleReceiverOptionTexts()).toEqual(['张嘉', 'Alice']);
    });

    await user.type(receiverSearchInput(), '嘉');
    await waitFor(() => {
      expect(visibleReceiverOptionTexts()).toEqual(['张嘉']);
    });

    await user.clear(receiverSearchInput());
    await user.type(receiverSearchInput(), '张嘉');
    await waitFor(() => {
      expect(visibleReceiverOptionTexts()).toEqual(['张嘉']);
    });

    await user.clear(receiverSearchInput());
    await user.type(receiverSearchInput(), 'Alice');
    await waitFor(() => {
      expect(visibleReceiverOptionTexts()).toEqual(['Alice']);
    });

    await user.clear(receiverSearchInput());
    await user.type(receiverSearchInput(), '42');
    await waitFor(() => {
      expect(visibleReceiverOptionTexts()).toEqual(['张嘉']);
    });

    await user.click(
      await screen.findByText('张嘉', { selector: '.ant-select-item-option-content' }),
    );
    expect(formRef.current?.getFieldValue('user_ids')).toEqual([42]);
  });
});
