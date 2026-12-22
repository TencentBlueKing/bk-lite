import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import TriggerTypeConfig from '../triggerTypeConfig';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const props = {
  modelFields: [
    { id: 'inst_name', name: 'Name', type: 'str' },
    { id: 'ip', name: 'IP', type: 'str' },
  ],
  relatedModels: [{ id: 'host', name: 'Host' }, { id: 'disk', name: 'Disk' }],
  relationFieldsByModel: {
    host: [{ id: 'ip', name: 'IP', type: 'str' }, { id: 'os', name: 'OS', type: 'str' }],
    disk: [{ id: 'size', name: 'Size', type: 'int' }],
  },
  dateFields: [],
};

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

describe('CMDB subscription triggers', () => {
  it('excludes internal fields from lifecycle defaults', () => {
    const onChange = vi.fn();
    render(<TriggerTypeConfig {...props} value={[]} triggerConfig={{}} onChange={onChange} />);
    fireEvent.click(screen.getByText('subscription.triggerTypeInstanceAdded'));
    expect(onChange).toHaveBeenCalledWith(['instance_added'], { attribute_change: { fields: ['ip'] } });
  });

  it.each([false, true])('updates the first relation and preserves other models (multiple=%s)', async (multiple) => {
    vi.stubGlobal('ResizeObserver', class {
      observe() {}
      unobserve() {}
      disconnect() {}
    });
    const onChange = vi.fn();
    const host = { related_model: 'host', fields: ['ip'] };
    const disk = { related_model: 'disk', fields: ['size'] };
    const relation = multiple ? { related_models: [host, disk] } : host;
    render(
      <TriggerTypeConfig
        {...props}
        value={['relation_change']}
        triggerConfig={{ relation_change: relation }}
        onChange={onChange}
      />,
    );
    fireEvent.mouseDown(screen.getAllByRole('combobox')[1]);
    for (const [action, fields] of [['selectAll', ['ip', 'os']], ['deselectAll', []]] as const) {
      fireEvent.click(await screen.findByText(`common.${action}`));
      const updated = { related_model: 'host', fields };
      expect(onChange).toHaveBeenLastCalledWith(['relation_change'], {
        relation_change: { ...updated, related_models: multiple ? [updated, disk] : [updated] },
      });
    }
  });
});
