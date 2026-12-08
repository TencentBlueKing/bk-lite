import { readFileSync } from 'node:fs';
import path from 'node:path';

import React, { useEffect, useMemo, useRef } from 'react';
import { act, cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { Form, message } from 'antd';
import type { FormInstance } from 'antd';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { CloudRegionFormProvider } from '../cloudRegionFormContext';
import { useConfigRenderer } from '../useConfigRenderer';
import {
  useCloudRegionOptions,
  type CloudRegionProvider,
} from '../useQcloudRegionOptions';
import {
  EMPTY_PLUGIN_FORM_CACHE,
  nextCachedPluginForm,
} from '@/app/monitor/(pages)/integration/list/detail/configure/pluginFormCache';

const editorStats = vi.hoisted(() => ({ mounts: 0 }));
const regionApi = vi.hoisted(() => ({
  listQcloudRegions: vi.fn(),
  listAliyunRegions: vi.fn(),
}));

vi.mock('@/components/code-editor', async () => {
  const ReactModule = await import('react');
  function MockCodeEditor(props: {
    value?: string;
    onChange?: (value: string) => void;
  }) {
    ReactModule.useEffect(() => {
      editorStats.mounts += 1;
    }, []);
    return ReactModule.createElement('textarea', {
      'aria-label': 'script-editor',
      value: props.value ?? '',
      onChange: (event: { target: { value: string } }) => props.onChange?.(event.target.value),
    });
  }
  return { default: MockCodeEditor };
});

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (id: string, defaultMessage?: string, values?: Record<string, unknown>) => {
      const template = defaultMessage || id;
      if (!values) return template;
      return template.replace(/\{(\w+)\}/g, (_, key: string) => {
        const value = values[key];
        return value == null ? '' : String(value);
      });
    },
  }),
}));

vi.mock('@/app/monitor/api/integration', () => ({
  default: () => regionApi,
}));

vi.mock('@/components/group-tree-select', () => ({
  default: () => null,
}));

const QCLOUD_REGIONS = [
  { label: '华南地区(广州)', value: 'ap-guangzhou' },
  { label: '华东地区(上海)', value: 'ap-shanghai' },
];
const ALIYUN_REGIONS = [
  { label: '华东1(杭州)', value: 'cn-hangzhou' },
];

const REGION_FIELD = {
  name: 'region',
  label: '地域',
  type: 'select',
  required: true,
  widget_props: {
    show_refresh: true,
    mode: 'multiple',
  },
};

function installRegionApi() {
  regionApi.listQcloudRegions.mockResolvedValue(QCLOUD_REGIONS);
  regionApi.listAliyunRegions.mockResolvedValue(ALIYUN_REGIONS);
}

function StaleRefreshProbe({
  provider,
  onReady,
}: {
  provider: CloudRegionProvider;
  onReady: (refresh: () => Promise<unknown>, form: FormInstance) => void;
}) {
  const [form] = Form.useForm();
  const { refreshRegions } = useCloudRegionOptions({
    enabled: true,
    form,
    provider,
  });
  const published = useRef(false);
  useEffect(() => {
    if (published.current) return;
    published.current = true;
    onReady(refreshRegions, form);
  }, [form, onReady, refreshRegions]);
  return <Form form={form} />;
}

function CachedAccessForm({
  provider,
  trialRunTick,
}: {
  provider: CloudRegionProvider;
  trialRunTick: number;
}) {
  const [form] = Form.useForm();
  const { renderFormField } = useConfigRenderer();
  const region = useCloudRegionOptions({
    enabled: true,
    form,
    provider,
  });
  const cacheRef = useRef(EMPTY_PLUGIN_FORM_CACHE);
  const cloudRegionFormState = useMemo(
    () => ({
      regionOptions: region.regionOptions,
      loadingRegions: region.loadingRegions,
      refreshRegions: region.refreshRegions,
      multiple: region.multiple,
    }),
    [region.regionOptions, region.loadingRegions, region.refreshRegions, region.multiple]
  );
  const built = (
    <>
      {renderFormField(
        { name: 'username', label: provider === 'aliyun' ? 'AccessKey ID' : 'SecretId', type: 'input', required: true },
        'auto'
      )}
      {renderFormField(
        {
          name: 'ENV_PASSWORD',
          label: provider === 'aliyun' ? 'AccessKey Secret' : 'SecretKey',
          type: 'password',
          required: true,
        },
        'auto'
      )}
      {renderFormField(
        REGION_FIELD,
        'auto',
        { region_option: region.regionOptions },
        {
          region_option: {
            loading: region.loadingRegions,
            onRefresh: region.refreshRegions,
            multiple: region.multiple,
          },
        }
      )}
      {renderFormField(
        { name: 'script', label: '脚本', type: 'textarea' },
        'auto'
      )}
    </>
  );
  cacheRef.current = nextCachedPluginForm(
    cacheRef.current,
    'plugin-cloud',
    'plugin-cloud|script|fields|node-a',
    built
  );

  return (
    <Form form={form} initialValues={{ credential_source: 'inline' }}>
      <CloudRegionFormProvider value={cloudRegionFormState}>
        {cacheRef.current.items}
      </CloudRegionFormProvider>
      <span data-testid="trial-run-tick">{trialRunTick}</span>
    </Form>
  );
}

function installJsdomAntdShims() {
  if (typeof window.matchMedia !== 'function') {
    Object.defineProperty(window, 'matchMedia', {
      writable: true,
      configurable: true,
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
  }
  if (typeof window.ResizeObserver !== 'function') {
    class ResizeObserverStub {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    Object.defineProperty(window, 'ResizeObserver', {
      writable: true,
      configurable: true,
      value: ResizeObserverStub,
    });
  }
}

describe('云地域刷新', () => {
  beforeEach(() => {
    installJsdomAntdShims();
    editorStats.mounts = 0;
    regionApi.listQcloudRegions.mockReset();
    regionApi.listAliyunRegions.mockReset();
    installRegionApi();
    vi.spyOn(message, 'warning').mockImplementation(() => ({}) as never);
    vi.spyOn(message, 'success').mockImplementation(() => ({}) as never);
    vi.spyOn(message, 'error').mockImplementation(() => ({}) as never);
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('缓存键命中时交还同一棵表单，插件切换才换掉', () => {
    const first = <span>form-a</span>;
    const cached = nextCachedPluginForm(EMPTY_PLUGIN_FORM_CACHE, 'plugin-a', 'key-a', first);
    const again = nextCachedPluginForm(cached, 'plugin-a', 'key-a', <span>form-b</span>);
    expect(again).toBe(cached);
    expect(again.items).toBe(first);

    const replaced = nextCachedPluginForm(again, 'plugin-a', 'key-b', <span>form-c</span>);
    expect(replaced.items).not.toBe(first);
    expect(nextCachedPluginForm(replaced, '', 'key-b', first)).toEqual(EMPTY_PLUGIN_FORM_CACHE);
  });

  it.each([
    {
      provider: 'qcloud' as const,
      username: 'AKIDcloudExample',
      password: 'qcloudSecretKeyExample',
      warning: '请先填写 SecretId 与 SecretKey，再获取地域',
    },
    {
      provider: 'aliyun' as const,
      username: 'LTAIcloudExample',
      password: 'aliyunSecretExample',
      warning: '请先填写 AccessKey ID 与 AccessKey Secret，再获取地域',
    },
  ])(
    '$provider 手动填写后，首次渲染抓住的刷新回调仍读取最新密钥',
    async ({ provider, username, password, warning }) => {
      const captured: {
        refresh?: () => Promise<unknown>;
        form?: FormInstance;
      } = {};
      const onReady = (refresh: () => Promise<unknown>, form: FormInstance) => {
        captured.refresh = refresh;
        captured.form = form;
      };
      render(<StaleRefreshProbe provider={provider} onReady={onReady} />);
      expect(captured.refresh).toBeTypeOf('function');

      await act(async () => {
        await captured.form?.setFieldsValue({
          username,
          ENV_PASSWORD: password,
          credential_source: 'inline',
        });
        await captured.refresh?.();
      });

      const api = provider === 'aliyun' ? regionApi.listAliyunRegions : regionApi.listQcloudRegions;
      const other = provider === 'aliyun' ? regionApi.listQcloudRegions : regionApi.listAliyunRegions;
      expect(api).toHaveBeenCalledWith({ username, password });
      expect(other).not.toHaveBeenCalled();
      expect(message.warning).not.toHaveBeenCalledWith(warning);

      api.mockClear();
      await act(async () => {
        await captured.form?.setFieldsValue({
          credential_source: 'vault',
          vault_credential_id: 'vault-9',
        });
        await captured.refresh?.();
      });
      expect(api).toHaveBeenCalledWith({ vault_credential_id: 'vault-9' });
      expect(message.warning).not.toHaveBeenCalled();
    }
  );

  it.each([
    {
      provider: 'qcloud' as const,
      idLabel: 'SecretId',
      secretLabel: 'SecretKey',
      username: 'AKIDcloudExample',
      password: 'qcloudSecretKeyExample',
      regionLabel: '华南地区(广州)',
      multiple: true,
    },
    {
      provider: 'aliyun' as const,
      idLabel: 'AccessKey ID',
      secretLabel: 'AccessKey Secret',
      username: 'LTAIcloudExample',
      password: 'aliyunSecretExample',
      regionLabel: '华东1(杭州)',
      multiple: false,
    },
  ])(
    '$provider 手动填写后点击刷新，下拉实时出现地域且不误报未填密钥',
    async ({ provider, idLabel, secretLabel, username, password, regionLabel, multiple }) => {
      const user = userEvent.setup();
      render(<CachedAccessForm provider={provider} trialRunTick={0} />);

      await user.type(screen.getByPlaceholderText(idLabel), username);
      await user.type(screen.getByPlaceholderText(secretLabel), password);
      await user.click(screen.getByRole('button', { name: '获取地域' }));

      const api = provider === 'aliyun' ? regionApi.listAliyunRegions : regionApi.listQcloudRegions;
      await waitFor(() => {
        expect(api).toHaveBeenCalledWith({ username, password });
      });
      expect(message.warning).not.toHaveBeenCalled();

      const combo = screen.getByRole('combobox');
      expect(combo.closest('.ant-select')?.className.includes('ant-select-multiple')).toBe(multiple);
      await user.click(combo);
      expect(await screen.findByText(regionLabel)).toBeTruthy();
    }
  );

  it('地域刷新和试运行重渲染都不重挂载、不清空脚本编辑器', async () => {
    const user = userEvent.setup();
    const view = render(<CachedAccessForm provider="qcloud" trialRunTick={0} />);
    const editor = screen.getByRole('textbox', { name: 'script-editor' }) as HTMLTextAreaElement;
    await user.type(editor, 'echo ok');
    expect(editor.value).toBe('echo ok');
    const mountsAfterEdit = editorStats.mounts;
    expect(mountsAfterEdit).toBeGreaterThan(0);

    await user.type(screen.getByPlaceholderText('SecretId'), 'AKIDcloudExample');
    await user.type(screen.getByPlaceholderText('SecretKey'), 'qcloudSecretKeyExample');
    await user.click(screen.getByRole('button', { name: '获取地域' }));
    await waitFor(() => {
      expect(regionApi.listQcloudRegions).toHaveBeenCalledWith({
        username: 'AKIDcloudExample',
        password: 'qcloudSecretKeyExample',
      });
    });

    expect(editorStats.mounts).toBe(mountsAfterEdit);
    expect((screen.getByRole('textbox', { name: 'script-editor' }) as HTMLTextAreaElement).value).toBe('echo ok');
    expect(message.warning).not.toHaveBeenCalled();

    view.rerender(<CachedAccessForm provider="qcloud" trialRunTick={1} />);
    expect(screen.getByTestId('trial-run-tick').textContent).toBe('1');
    expect(editorStats.mounts).toBe(mountsAfterEdit);
    expect((screen.getByRole('textbox', { name: 'script-editor' }) as HTMLTextAreaElement).value).toBe('echo ok');

    await user.click(screen.getByRole('combobox'));
    expect(await screen.findByText('华南地区(广州)')).toBeTruthy();
    expect(screen.getByRole('combobox').closest('.ant-select')?.className.includes('ant-select-multiple')).toBe(true);
  });

  it('接入页缓存键不含地域状态，并用 Provider 把最新地域下发给缓存表单', () => {
    const source = readFileSync(
      path.resolve(
        process.cwd(),
        'src/app/monitor/(pages)/integration/list/detail/configure/automatic.tsx'
      ),
      'utf8'
    );
    const cacheKey = source.match(/const pluginFormCacheKey = \[([\s\S]*?)\];/);
    expect(cacheKey?.[1] || '').not.toMatch(/regionOptions|loadingRegions|refreshRegions/);
    expect(source).toContain('nextCachedPluginForm');
    expect(source).toMatch(/<CloudRegionFormProvider[\s\S]*visibleFormItems[\s\S]*<\/CloudRegionFormProvider>/);
  });
});
