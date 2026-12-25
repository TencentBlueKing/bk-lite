export interface NotificationTemplateChannelFormat {
  key: string;
  labelKey: string;
  editorMode: 'html' | 'markdown' | 'text';
  previewMode: 'html' | 'markdown' | 'text';
  hasSubject: boolean;
}

export const NOTIFICATION_TEMPLATE_CHANNELS: NotificationTemplateChannelFormat[] = [
  { key: 'email', labelKey: 'settings.notificationTemplate.email', editorMode: 'html', previewMode: 'html', hasSubject: true },
  { key: 'enterprise_wechat_bot', labelKey: 'settings.notificationTemplate.wecom', editorMode: 'markdown', previewMode: 'markdown', hasSubject: false },
  { key: 'dingtalk_bot', labelKey: 'settings.notificationTemplate.dingtalk', editorMode: 'markdown', previewMode: 'markdown', hasSubject: true },
  { key: 'feishu_bot', labelKey: 'settings.notificationTemplate.feishu', editorMode: 'markdown', previewMode: 'markdown', hasSubject: true },
  { key: 'teams_bot', labelKey: 'settings.notificationTemplate.teams', editorMode: 'text', previewMode: 'text', hasSubject: false },
  { key: 'im_notification', labelKey: 'settings.notificationTemplate.imNotification', editorMode: 'markdown', previewMode: 'markdown', hasSubject: true },
  { key: 'custom_webhook', labelKey: 'settings.notificationTemplate.webhook', editorMode: 'text', previewMode: 'text', hasSubject: false },
  { key: 'nats', labelKey: 'settings.notificationTemplate.opspilot', editorMode: 'text', previewMode: 'text', hasSubject: false },
];

export const INSTANCE_BODY_DEFAULT = '[{{ notification.scene_name }}][{{ alert.level }}] {{ alert.title }}\n资源：{{ alert.resource_name }}（{{ alert.resource_type }}）\n内容：{{ alert.content }}\n时间：{{ alert.created_at }}\n告警 ID：{{ alert.alert_id }}';

export const contentTabKey = (content: { channel_type: string; channel_id?: number | null }) => (
  content.channel_id ? `channel:${content.channel_id}` : content.channel_type
);

export const isInstanceChannel = (channel: { delivery?: string; channel_type?: string }) => (
  channel.delivery === 'generic_body'
  || channel.delivery === 'template_params'
  || channel.channel_type === 'sms'
  || channel.channel_type === 'voice'
);

export const defaultParameterTemplates = (channel: {
  parameter_mode?: 'named' | 'ordered';
  parameter_names?: string[];
  parameter_count?: number;
}) => {
  const mode = channel.parameter_mode || 'ordered';
  const values = mode === 'named'
    ? Object.fromEntries((channel.parameter_names || []).map((name) => [name, '{{ alert.title }}']))
    : Array.from({ length: channel.parameter_count || 0 }, () => '{{ alert.title }}');
  return { mode, values };
};

export const isParameterTemplates = (
  templates: { mode?: string; values?: Record<string, string> | string[] } | Record<string, never> | undefined,
): templates is { mode: 'named' | 'ordered'; values: Record<string, string> | string[] } => (
  Boolean(templates && 'mode' in templates && (templates.mode === 'named' || templates.mode === 'ordered') && 'values' in templates)
);

export const parameterTemplatesMatchChannel = (
  templates: { mode?: string; values?: Record<string, string> | string[] } | Record<string, never> | undefined,
  channel: {
    parameter_mode?: 'named' | 'ordered';
    parameter_names?: string[];
    parameter_count?: number;
  },
) => {
  if (!isParameterTemplates(templates)) return false;
  const mode = channel.parameter_mode || 'ordered';
  if (templates.mode !== mode) return false;
  if (mode === 'named') {
    if (Array.isArray(templates.values)) return false;
    const names = channel.parameter_names || [];
    const keys = Object.keys(templates.values);
    return keys.length === names.length && names.every((name) => name in templates.values);
  }
  return Array.isArray(templates.values) && templates.values.length === (channel.parameter_count || 0);
};

export const rebuildParameterTemplates = (
  saved: { mode: 'named' | 'ordered'; values: Record<string, string> | string[] } | undefined,
  channel: {
    parameter_mode?: 'named' | 'ordered';
    parameter_names?: string[];
    parameter_count?: number;
  },
) => {
  const next = defaultParameterTemplates(channel);
  if (!saved || saved.mode !== next.mode) return next;
  if (next.mode === 'named' && !Array.isArray(next.values) && !Array.isArray(saved.values)) {
    return {
      mode: 'named' as const,
      values: Object.fromEntries(
        Object.keys(next.values).map((name) => [name, saved.values[name] ?? next.values[name]]),
      ),
    };
  }
  if (next.mode === 'ordered' && Array.isArray(next.values) && Array.isArray(saved.values)) {
    return {
      mode: 'ordered' as const,
      values: next.values.map((fallback, index) => saved.values[index] ?? fallback),
    };
  }
  return next;
};

// 通知渠道页已经不能新建 enterprise_wechat。保留格式只为打开历史模板内容。
const LEGACY_NOTIFICATION_TEMPLATE_CHANNELS: NotificationTemplateChannelFormat[] = [
  { key: 'enterprise_wechat', labelKey: 'settings.notificationTemplate.wecomApp', editorMode: 'text', previewMode: 'text', hasSubject: false },
  { key: 'generic_text', labelKey: 'settings.notificationTemplate.genericText', editorMode: 'text', previewMode: 'text', hasSubject: false },
];

export const getNotificationTemplateChannel = (channelType: string) => (
  NOTIFICATION_TEMPLATE_CHANNELS.find((item) => item.key === channelType)
  || LEGACY_NOTIFICATION_TEMPLATE_CHANNELS.find((item) => item.key === channelType)
);
