import { act, cleanup, render, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

import { useAssetInstanceDeepLink } from '../assetInstanceDeepLink';

afterEach(() => {
  cleanup();
});

function Harness({
  action,
  rows,
  openConfig,
  openReassign,
}: {
  action: string;
  rows: Array<{ instance_id: string }>;
  openConfig: (row: { instance_id: string }) => void;
  openReassign: (row: { instance_id: string }) => void;
}) {
  useAssetInstanceDeepLink({
    instanceId: 'inst-1',
    instanceName: 'web',
    action,
    objectId: '12',
    objectsReady: true,
    loadRows: async () => rows,
    openConfig,
    openReassign,
  });
  return null;
}

describe('asset instance deep link', () => {
  it('action=reassign 只打开更换节点', async () => {
    const openConfig = vi.fn();
    const openReassign = vi.fn();
    render(
      <Harness
        action="reassign"
        rows={[{ instance_id: 'inst-1' }, { instance_id: 'inst-2' }]}
        openConfig={openConfig}
        openReassign={openReassign}
      />
    );

    await waitFor(() => expect(openReassign).toHaveBeenCalledTimes(1));
    expect(openReassign.mock.calls[0][0].instance_id).toBe('inst-1');
    expect(openConfig).not.toHaveBeenCalled();
  });

  it('只有 instance_id 时仍打开采集配置', async () => {
    const openConfig = vi.fn();
    const openReassign = vi.fn();
    render(
      <Harness
        action=""
        rows={[{ instance_id: 'inst-1' }]}
        openConfig={openConfig}
        openReassign={openReassign}
      />
    );

    await waitFor(() => expect(openConfig).toHaveBeenCalledTimes(1));
    expect(openConfig.mock.calls[0][0].instance_id).toBe('inst-1');
    expect(openReassign).not.toHaveBeenCalled();
  });

  it('对不上实例时两个抽屉都不打开', async () => {
    const openConfig = vi.fn();
    const openReassign = vi.fn();
    render(
      <Harness
        action="reassign"
        rows={[{ instance_id: 'other-1' }, { instance_id: 'other-2' }]}
        openConfig={openConfig}
        openReassign={openReassign}
      />
    );

    await act(async () => {
      await Promise.resolve();
      await Promise.resolve();
    });
    expect(openConfig).not.toHaveBeenCalled();
    expect(openReassign).not.toHaveBeenCalled();
  });
});
