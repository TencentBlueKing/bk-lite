// @vitest-environment jsdom

import { useEffect } from 'react';
import { render, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { useModuleConfig } from '../useDataManagement';

const getAppModules = vi.hoisted(() => vi.fn());

vi.mock('@/app/system-manager/api/application', () => ({
  useRoleApi: () => ({
    getAppModules: (...args: unknown[]) => getAppModules(...args),
  }),
}));

function OpenRuleForm({ app }: { app: string }) {
  const { fetchAppModules } = useModuleConfig({ clientId: app });
  useEffect(() => {
    if (app) {
      void fetchAppModules();
    }
  }, [app, fetchAppModules]);
  return null;
}

describe('useModuleConfig while a rule form stays open', () => {
  beforeEach(() => {
    getAppModules.mockReset();
    getAppModules.mockResolvedValue([
      { name: 'Studio', display_name: 'Studio' },
    ]);
  });

  it('asks for app modules once', async () => {
    render(<OpenRuleForm app="opspilot" />);

    await waitFor(() => {
      expect(getAppModules).toHaveBeenCalledTimes(1);
    });
    await new Promise((resolve) => {
      setTimeout(resolve, 30);
    });

    expect(getAppModules).toHaveBeenCalledTimes(1);
    expect(getAppModules).toHaveBeenCalledWith({ params: { app: 'opspilot' } });
  });
});
