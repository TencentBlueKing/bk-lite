import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import { Form } from 'antd';
import { afterEach, beforeAll, describe, expect, it } from 'vitest';
import React, { useEffect } from 'react';
import { ValueFormatConfigSection } from '../value-format-config-section';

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

const Harness = ({
  onReady,
}: {
  onReady?: (form: ReturnType<typeof Form.useForm>[0]) => void;
}) => {
  const [form] = Form.useForm();
  useEffect(() => {
    onReady?.(form);
  }, [form, onReady]);
  return (
    <Form form={form} layout="vertical">
      <ValueFormatConfigSection t={(key) => key} />
    </Form>
  );
};

const suffixCount = () => screen.getAllByText('topology.nodeConfig.customSuffix').length;

describe('ValueFormatConfigSection', () => {
  it('shows the custom suffix whenever unitId is empty, including the custom option', async () => {
    let formApi: ReturnType<typeof Form.useForm>[0] | undefined;
    render(<Harness onReady={(form) => { formApi = form; }} />);
    expect(suffixCount()).toBeGreaterThan(0);

    await act(async () => {
      formApi?.setFieldValue('unitId', '');
    });
    await waitFor(() => {
      expect(suffixCount()).toBeGreaterThan(0);
    });

    await act(async () => {
      formApi?.setFieldValue('unitId', 'ms');
    });
    await waitFor(() => {
      expect(screen.queryByText('topology.nodeConfig.customSuffix')).toBeNull();
    });

    await act(async () => {
      formApi?.setFieldValue('unitId', 'none');
    });
    await waitFor(() => {
      expect(screen.queryByText('topology.nodeConfig.customSuffix')).toBeNull();
    });
  });
});
