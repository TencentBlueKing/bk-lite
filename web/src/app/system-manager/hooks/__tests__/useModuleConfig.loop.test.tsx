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

const translation = vi.hoisted(() => ({
  locale: 'zh-Hans',
}));

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string) => key,
    locale: translation.locale,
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
    translation.locale = 'zh-Hans';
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

  it('reloads the previous app catalog after a failed switch', async () => {
    getAppModules.mockImplementation(({ params }: { params: { app: string } }) => {
      if (params.app === 'cmdb') {
        return Promise.resolve([{ name: 'model', display_name: '模型' }]);
      }
      return Promise.reject(new Error('catalog failed'));
    });

    function CatalogProbe({ app }: { app: string }) {
      const { fetchAppModules, moduleConfigLoading, moduleConfigs } = useModuleConfig({ clientId: app });
      useEffect(() => {
        void fetchAppModules();
      }, [fetchAppModules]);
      return (
        <div>
          {moduleConfigLoading ? 'loading' : moduleConfigs.map((item) => item.display_name).join(',')}
        </div>
      );
    }

    const view = render(<CatalogProbe app="cmdb" />);
    await waitFor(() => {
      expect(view.getByText('模型')).toBeTruthy();
    });

    view.rerender(<CatalogProbe app="ops-analysis" />);
    await waitFor(() => {
      expect(getAppModules).toHaveBeenCalledWith({ params: { app: 'ops-analysis' } });
    });
    await waitFor(() => {
      expect(view.queryByText('loading')).toBeNull();
    });

    view.rerender(<CatalogProbe app="cmdb" />);
    await waitFor(() => {
      expect(view.getByText('模型')).toBeTruthy();
    });
  });

  it('refetches the catalog after the locale changes', async () => {
    getAppModules.mockImplementation(() => Promise.resolve([
      { name: 'host', display_name: translation.locale === 'en' ? 'Host' : '主机' },
    ]));

    function CatalogProbe() {
      const { fetchAppModules, moduleConfigs } = useModuleConfig({ clientId: 'cmdb' });
      useEffect(() => {
        void fetchAppModules();
      }, [fetchAppModules]);
      return <div>{moduleConfigs.map((item) => item.display_name).join(',')}</div>;
    }

    const view = render(<CatalogProbe />);
    await waitFor(() => {
      expect(view.getByText('主机')).toBeTruthy();
    });

    translation.locale = 'en';
    view.rerender(<CatalogProbe />);
    await waitFor(() => {
      expect(view.getByText('Host')).toBeTruthy();
    });
    expect(getAppModules).toHaveBeenCalledTimes(2);
  });
});
