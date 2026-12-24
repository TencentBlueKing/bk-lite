import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import TemplateEditor from '../templateEditor';

const api = vi.hoisted(() => ({
  getNotificationTemplateCatalog: vi.fn(),
  getChannelList: vi.fn(),
  getNotificationTemplate: vi.fn(),
  previewNotificationTemplate: vi.fn(),
  createNotificationTemplate: vi.fn(),
  updateNotificationTemplate: vi.fn(),
  testSendNotificationTemplate: vi.fn(),
  testSendDraftNotificationTemplate: vi.fn(),
}));

vi.mock('@/app/alarm/api/settings', () => ({ useSettingApi: () => api }));
vi.mock('@/app/alarm/api/alarms', () => ({ useAlarmApi: () => ({ getAlarmList: vi.fn() }) }));
vi.mock('@/app/alarm/context/common', () => ({ useCommon: () => ({ userList: [] }) }));
vi.mock('@/context/userInfo', () => ({ useUserInfoContext: () => ({ username: 'admin' }) }));
vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({
    t: (key: string, _defaultMessage?: string, values?: { index?: number }) => (
      values?.index ? `${key}:${values.index}` : key
    ),
  }),
}));
vi.mock('next/navigation', () => ({
  useRouter: () => ({ push: vi.fn() }),
  useSearchParams: () => new URLSearchParams(),
}));
vi.mock('next/dynamic', () => ({
  default: () => function Editor({ value }: { value: string }) {
    return <textarea aria-label="template-editor" value={value} readOnly />;
  },
}));

beforeEach(() => {
  window.matchMedia = vi.fn().mockReturnValue({
    matches: false,
    addListener: vi.fn(),
    removeListener: vi.fn(),
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
  });
  api.getNotificationTemplateCatalog.mockResolvedValue({ variables: [] });
  api.previewNotificationTemplate.mockResolvedValue({ subject: '', body: '', missing_fields: [] });
  api.createNotificationTemplate.mockResolvedValue({});
});

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

const openChannelSelect = async () => {
  fireEvent.mouseDown(await screen.findByRole('combobox', { name: 'settings.notificationTemplate.channels' }));
};

describe('通知模板按渠道实例出页', () => {
  it('渠道列表有渠道 A 和渠道 B 时，编辑器按名称出现这两页', async () => {
    api.getChannelList.mockResolvedValue([
      { id: 5, name: '团队邮件【Email】', channel_type: 'email', delivery: 'dedicated_body' },
      { id: 11, name: '渠道 A', channel_type: 'acme_hook', delivery: 'generic_body' },
    ]);
    const view = render(<TemplateEditor />);
    await openChannelSelect();
    expect(await screen.findByText('渠道 A')).toBeTruthy();
    expect(screen.queryByText('渠道 B')).toBeNull();
    view.unmount();

    api.getChannelList.mockResolvedValue([
      { id: 5, name: '团队邮件【Email】', channel_type: 'email', delivery: 'dedicated_body' },
      { id: 11, name: '渠道 A', channel_type: 'acme_hook', delivery: 'generic_body' },
      { id: 12, name: '渠道 B', channel_type: 'acme_hook', delivery: 'generic_body' },
    ]);
    render(<TemplateEditor />);
    await openChannelSelect();
    expect(await screen.findByText('渠道 A')).toBeTruthy();
    expect(screen.getByText('渠道 B')).toBeTruthy();
  });

  it('两条短信和两条语音按渠道名称分成独立页', async () => {
    api.getChannelList.mockResolvedValue([
      { id: 21, name: '短信甲', channel_type: 'sms', delivery: 'template_params', parameter_mode: 'named', parameter_names: ['title'] },
      { id: 22, name: '短信乙', channel_type: 'sms', delivery: 'template_params', parameter_mode: 'ordered', parameter_count: 3 },
      { id: 31, name: '语音甲', channel_type: 'voice', delivery: 'template_params', parameter_mode: 'named', parameter_names: ['code'] },
      { id: 32, name: '语音乙', channel_type: 'voice', delivery: 'template_params', parameter_mode: 'ordered', parameter_count: 2 },
    ]);
    render(<TemplateEditor />);
    await openChannelSelect();
    await waitFor(() => {
      const labels = Array.from(document.querySelectorAll('.ant-select-item-option-content')).map((node) => node.textContent);
      expect(labels).toEqual(expect.arrayContaining(['短信甲', '短信乙', '语音甲', '语音乙']));
    });
  });

  it('页面没有其他正文渠道，也没有参考渠道下拉', async () => {
    api.getChannelList.mockResolvedValue([
      { id: 11, name: '渠道 A', channel_type: 'acme_hook', delivery: 'generic_body' },
      { id: 21, name: '短信甲', channel_type: 'sms', delivery: 'template_params', parameter_mode: 'named', parameter_names: ['title'] },
    ]);
    render(<TemplateEditor />);
    await openChannelSelect();
    expect(screen.queryByText('settings.notificationTemplate.genericText')).toBeNull();
    expect(screen.queryByText('参考渠道')).toBeNull();
    expect(screen.queryByLabelText('参考渠道')).toBeNull();
  });

  it('没有短信渠道时不出现短信页，邮件页仍在', async () => {
    api.getChannelList.mockResolvedValue([
      { id: 5, name: '团队邮件【Email】', channel_type: 'email', delivery: 'dedicated_body' },
    ]);
    render(<TemplateEditor />);
    await openChannelSelect();
    expect((await screen.findAllByText('settings.notificationTemplate.email')).length).toBeGreaterThan(0);
    expect(screen.queryByText('短信甲')).toBeNull();
    expect(screen.queryByText('sms')).toBeNull();
  });

  it('短信页按声明生成输入，保存请求带渠道实例 ID 和变量表', async () => {
    api.getChannelList.mockResolvedValue([
      { id: 5, name: '团队邮件【Email】', channel_type: 'email', delivery: 'dedicated_body' },
      { id: 21, name: '短信甲', channel_type: 'sms', delivery: 'template_params', parameter_mode: 'named', parameter_names: ['title', 'level'] },
    ]);
    render(<TemplateEditor />);
    await openChannelSelect();
    fireEvent.click(await screen.findByText('短信甲'));
    fireEvent.click(await screen.findByRole('tab', { name: '短信甲' }));

    expect(await screen.findByLabelText('title')).toBeTruthy();
    expect(screen.getByLabelText('level')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('title'), { target: { value: '{{ alert.title }}' } });

    fireEvent.change(screen.getByLabelText('settings.notificationTemplate.name'), {
      target: { value: '短信模板' },
    });
    fireEvent.click(screen.getByRole('button', { name: /common.save/ }));

    await waitFor(() => expect(api.createNotificationTemplate).toHaveBeenCalled());
    const payload = api.createNotificationTemplate.mock.calls[0][0];
    const sms = payload.contents.find((item: { channel_id?: number }) => item.channel_id === 21);
    expect(sms.parameter_templates).toEqual({
      mode: 'named',
      values: { title: '{{ alert.title }}', level: '{{ alert.title }}' },
    });
  });

  it('已保存变量表与渠道声明不一致时显示旧表并提示，重新生成后才能保存', async () => {
    api.getChannelList.mockResolvedValue([
      { id: 21, name: '短信甲', channel_type: 'sms', delivery: 'template_params', parameter_mode: 'named', parameter_names: ['scene', 'level', 'host'] },
    ]);
    api.getNotificationTemplate.mockResolvedValue({
      id: 13,
      name: '短信旧表',
      description: '',
      team: [1],
      scope: 'single_alert',
      is_global: false,
      is_builtin: false,
      assignment_count: 0,
      revision: 1,
      contents: [{
        channel_type: 'sms',
        channel_id: 21,
        subject_template: '',
        body_template: '',
        parameter_templates: {
          mode: 'named',
          values: {
            scene: '{{ alert.title }}',
            level: '{{ alert.level }}',
            target: '{{ alert.resource_name }}',
          },
        },
      }],
      updated_at: '2026-12-23T00:00:00Z',
    });
    api.updateNotificationTemplate.mockResolvedValue({});

    render(<TemplateEditor templateId="13" />);

    expect(await screen.findByDisplayValue('短信旧表')).toBeTruthy();
    fireEvent.click(await screen.findByRole('tab', { name: '短信甲' }));

    expect(await screen.findByLabelText('scene')).toHaveProperty('value', '{{ alert.title }}');
    expect(screen.getByLabelText('level')).toHaveProperty('value', '{{ alert.level }}');
    expect(screen.getByLabelText('target')).toHaveProperty('value', '{{ alert.resource_name }}');
    expect(screen.getByText('settings.notificationTemplate.parameterMismatch')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'settings.notificationTemplate.regenerateParameters' })).toBeTruthy();

    fireEvent.click(screen.getByRole('button', { name: /common.save/ }));
    await waitFor(() => expect(api.updateNotificationTemplate).not.toHaveBeenCalled());

    fireEvent.click(screen.getByRole('button', { name: 'settings.notificationTemplate.regenerateParameters' }));
    expect(await screen.findByLabelText('scene')).toHaveProperty('value', '{{ alert.title }}');
    expect(screen.getByLabelText('level')).toHaveProperty('value', '{{ alert.level }}');
    expect(screen.getByLabelText('host')).toHaveProperty('value', '{{ alert.title }}');
    expect(screen.queryByLabelText('target')).toBeNull();
    expect(screen.queryByRole('button', { name: 'settings.notificationTemplate.regenerateParameters' })).toBeNull();

    fireEvent.click(screen.getByRole('button', { name: /common.save/ }));
    await waitFor(() => expect(api.updateNotificationTemplate).toHaveBeenCalled());
    const payload = api.updateNotificationTemplate.mock.calls[0][1];
    expect(payload.contents[0].parameter_templates).toEqual({
      mode: 'named',
      values: { scene: '{{ alert.title }}', level: '{{ alert.level }}', host: '{{ alert.title }}' },
    });
  });

  it('腾讯云短信页按声明槽位出参数输入', async () => {
    api.getChannelList.mockResolvedValue([
      { id: 22, name: '短信乙', channel_type: 'sms', delivery: 'template_params', parameter_mode: 'ordered', parameter_count: 3 },
    ]);
    render(<TemplateEditor />);
    await openChannelSelect();
    fireEvent.click(await screen.findByText('短信乙'));
    fireEvent.click(await screen.findByRole('tab', { name: '短信乙' }));

    expect(await screen.findByLabelText('settings.notificationTemplate.parameterSlot:1')).toBeTruthy();
    expect(screen.getByLabelText('settings.notificationTemplate.parameterSlot:2')).toBeTruthy();
    expect(screen.getByLabelText('settings.notificationTemplate.parameterSlot:3')).toBeTruthy();
  });

  it('渠道已不在当前列表时不提示重新生成', async () => {
    api.getChannelList.mockResolvedValue([]);
    api.getNotificationTemplate.mockResolvedValue({
      id: 11,
      name: '已删除短信模板',
      description: '',
      team: [1],
      scope: 'single_alert',
      is_global: false,
      is_builtin: false,
      assignment_count: 0,
      revision: 1,
      contents: [{
        channel_type: 'sms',
        channel_id: 21,
        subject_template: '',
        body_template: '',
        parameter_templates: {
          mode: 'named',
          values: { scene: '{{ alert.title }}', target: '{{ alert.resource_name }}' },
        },
      }],
      updated_at: '2026-12-23T00:00:00Z',
    });

    render(<TemplateEditor templateId="11" />);

    expect(await screen.findByDisplayValue('已删除短信模板')).toBeTruthy();
    expect(await screen.findByLabelText('scene')).toHaveProperty('value', '{{ alert.title }}');
    expect(screen.getByLabelText('target')).toHaveProperty('value', '{{ alert.resource_name }}');
    expect(screen.queryByText('settings.notificationTemplate.parameterMismatch')).toBeNull();
    expect(screen.queryByRole('button', { name: 'settings.notificationTemplate.regenerateParameters' })).toBeNull();
  });
});
