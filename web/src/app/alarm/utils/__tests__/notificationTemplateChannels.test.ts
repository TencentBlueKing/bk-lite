import { describe, expect, it } from 'vitest';
import {
  getNotificationTemplateChannel,
  NOTIFICATION_TEMPLATE_CHANNELS,
  parameterTemplatesMatchChannel,
  rebuildParameterTemplates,
} from '../notificationTemplateChannels';

describe('notification template channel formats', () => {
  it('maps each supported channel to exactly one editor format', () => {
    const keys = NOTIFICATION_TEMPLATE_CHANNELS.map((item) => item.key);

    expect(new Set(keys).size).toBe(keys.length);
    expect(keys).not.toContain('enterprise_wechat');
    expect(getNotificationTemplateChannel('email')).toMatchObject({ editorMode: 'html', hasSubject: true });
    expect(getNotificationTemplateChannel('enterprise_wechat')).toMatchObject({
      editorMode: 'text',
      hasSubject: false,
      labelKey: 'settings.notificationTemplate.wecomApp',
    });
    expect(getNotificationTemplateChannel('enterprise_wechat_bot')).toMatchObject({
      editorMode: 'markdown',
      hasSubject: false,
    });
    expect(getNotificationTemplateChannel('dingtalk_bot')?.editorMode).toBe('markdown');
    expect(getNotificationTemplateChannel('feishu_bot')?.editorMode).toBe('markdown');
    expect(getNotificationTemplateChannel('teams_bot')).toMatchObject({
      editorMode: 'text',
      hasSubject: false,
      labelKey: 'settings.notificationTemplate.teams',
    });
    expect(getNotificationTemplateChannel('im_notification')).toMatchObject({
      editorMode: 'markdown',
      hasSubject: true,
    });
    expect(getNotificationTemplateChannel('custom_webhook')?.editorMode).toBe('text');
    expect(getNotificationTemplateChannel('nats')?.editorMode).toBe('text');
    expect(NOTIFICATION_TEMPLATE_CHANNELS.map((item) => item.key)).not.toContain('generic_text');
    expect(getNotificationTemplateChannel('generic_text')).toMatchObject({
      editorMode: 'text',
      hasSubject: false,
      labelKey: 'settings.notificationTemplate.genericText',
    });
  });

  it('重新生成时保留还能对上的旧值，新增项默认填告警标题', () => {
    const saved = {
      mode: 'named' as const,
      values: {
        scene: '{{ alert.title }}',
        level: '{{ alert.level }}',
        target: '{{ alert.resource_name }}',
      },
    };
    const channel = {
      parameter_mode: 'named' as const,
      parameter_names: ['scene', 'level', 'host'],
    };

    expect(parameterTemplatesMatchChannel(saved, channel)).toBe(false);
    expect(rebuildParameterTemplates(saved, channel)).toEqual({
      mode: 'named',
      values: {
        scene: '{{ alert.title }}',
        level: '{{ alert.level }}',
        host: '{{ alert.title }}',
      },
    });
  });

  it('模式从具名改成顺序时整表按新声明重生成', () => {
    const saved = {
      mode: 'named' as const,
      values: { scene: '{{ alert.title }}', level: '{{ alert.level }}' },
    };
    const channel = {
      parameter_mode: 'ordered' as const,
      parameter_count: 3,
    };

    expect(parameterTemplatesMatchChannel(saved, channel)).toBe(false);
    expect(rebuildParameterTemplates(saved, channel)).toEqual({
      mode: 'ordered',
      values: ['{{ alert.title }}', '{{ alert.title }}', '{{ alert.title }}'],
    });
  });
});
