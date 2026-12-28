'use client';

import React, { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import axios from 'axios';
import dynamic from 'next/dynamic';
import { useScreenAwareRouter } from '@/console-layout';
import DOMPurify from 'dompurify';
import MarkdownIt from 'markdown-it';
import { Alert, Button, Card, Form, Input, InputRef, Modal, Select, Space, Spin, Tabs, Tag, Tooltip, Typography, message } from 'antd';
import { ArrowLeftOutlined, EyeOutlined, SaveOutlined } from '@ant-design/icons';
import { useSettingApi } from '@/app/alarm/api/settings';
import { useAlarmApi } from '@/app/alarm/api/alarms';
import { AlarmTableDataItem } from '@/app/alarm/types/alarms';
import { useCommon } from '@/app/alarm/context/common';
import { useUserInfoContext } from '@/context/userInfo';
import {
  NotificationTemplateContent,
  NotificationTemplateItem,
  NotificationTemplatePayload,
  NotificationTemplatePreview,
} from '@/app/alarm/types/settings';
import { useTranslation } from '@/utils/i18n';
import { HandledRequestError } from '@/utils/request';
import { channelOptionValue } from '@/app/alarm/utils/channelIdentity';
import { colorizeFeishuMarkdownPreview, FEISHU_MARKDOWN_PREVIEW_STYLE } from '@/app/alarm/utils/colorizeFeishuMarkdownPreview';
import { colorizeWecomMarkdownPreview, WECOM_MARKDOWN_PREVIEW_STYLE } from '@/app/alarm/utils/colorizeWecomMarkdownPreview';
import {
  contentTabKey,
  defaultParameterTemplates,
  getNotificationTemplateChannel,
  INSTANCE_BODY_DEFAULT,
  isInstanceChannel,
  isParameterTemplates,
  NOTIFICATION_TEMPLATE_CHANNELS,
  parameterTemplatesMatchChannel,
  rebuildParameterTemplates,
} from '@/app/alarm/utils/notificationTemplateChannels';
import {
  DEFAULT_ALERT_OPERATION_TEMPLATE_CONTENTS,
  insertAlertDetailExample,
  DEFAULT_NOTIFICATION_TEMPLATE_CONTENTS as DEFAULT_CONTENTS,
  formatLegacyAlertOperationContent,
} from '@/app/alarm/utils/defaultNotificationTemplateContents';
import { buildAlarmDetailTemplateHint } from '@/app/alarm/(pages)/alarms/alarmDetailLink';
import ChannelColorTip from './channelColorTip';
import EventBlockInsert, { EventBlockCatalog } from './eventBlockInsert';

const AceEditor = dynamic(
  async () => {
    const ace = await import('react-ace');
    await import('ace-builds/src-noconflict/mode-html');
    await import('ace-builds/src-noconflict/mode-markdown');
    await import('ace-builds/src-noconflict/mode-text');
    await import('ace-builds/src-noconflict/theme-github');
    return ace;
  },
  { ssr: false },
);
const markdown = new MarkdownIt({ html: false, linkify: false, breaks: true });

interface TemplateEditorProps {
  templateId?: string;
}

interface TemplateApiError {
  detail?: string;
  revision?: string;
  channel_id?: string;
  alert_id?: string;
  channel_type?: string;
  template_id?: string;
  receivers?: string;
  contents?: Array<{ detail?: string }>;
}

const SUBJECT_TEMPLATE_MAX_LENGTH = 200;

const getApiError = (error: unknown) => {
  if (axios.isAxiosError<TemplateApiError>(error)) return error.response;
  if (error instanceof HandledRequestError) {
    return {
      status: error.status,
      data: error.payload as TemplateApiError | undefined,
    };
  }
  return undefined;
};

export default function TemplateEditor({ templateId }: TemplateEditorProps) {
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const [form] = Form.useForm();
  const [messageApi, messageContextHolder] = message.useMessage();
  const api = useSettingApi();
  const { getAlarmList } = useAlarmApi();
  const { userList } = useCommon();
  const { username } = useUserInfoContext();
  const [loading, setLoading] = useState(!!templateId);
  const [detailReady, setDetailReady] = useState(!templateId);
  const [detailLoadFailed, setDetailLoadFailed] = useState(false);
  const [reloadToken, setReloadToken] = useState(0);
  const [saving, setSaving] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const [revision, setRevision] = useState(1);
  const [team, setTeam] = useState<number[]>([]);
  const [templateScope, setTemplateScope] = useState<NotificationTemplateItem['scope']>('single_alert');
  const [channelId, setChannelId] = useState<number>();
  const [activeChannel, setActiveChannel] = useState('email');
  const [contents, setContents] = useState<NotificationTemplateContent[]>([DEFAULT_CONTENTS[0]]);
  const [preview, setPreview] = useState<NotificationTemplatePreview>({ subject: '', body: '', missing_fields: [] });
  const [variables, setVariables] = useState<Array<{
    path: string;
    label: string;
    scopes?: NotificationTemplateItem['scope'][];
  }>>([]);
  const [eventBlock, setEventBlock] = useState<EventBlockCatalog | null>(null);
  const bodyEditorRef = useRef<{
      session: { insert: (position: { row: number; column: number }, text: string) => void };
      getCursorPosition: () => { row: number; column: number };
      focus: () => void;
        } | null>(null);
  const subjectInputRef = useRef<InputRef>(null);
  const subjectCaretRef = useRef<number | null>(null);
  const insertTargetRef = useRef<'subject' | 'body'>('body');
  const parameterFocusRef = useRef<string | number | null>(null);
  const [channels, setChannels] = useState<Array<{
    id: number;
    name: string;
    channel_type: string;
    team?: Array<number | string>;
    delivery?: string;
    parameter_mode?: 'named' | 'ordered';
    parameter_names?: string[];
    parameter_count?: number;
  }>>([]);
  const [testOpen, setTestOpen] = useState(false);
  const [testChannelId, setTestChannelId] = useState<string>();
  const [testAlertId, setTestAlertId] = useState<number>();
  const [testReceivers, setTestReceivers] = useState<string[]>(username ? [username] : []);
  const [testAlerts, setTestAlerts] = useState<AlarmTableDataItem[]>([]);
  const [testAlertsLoading, setTestAlertsLoading] = useState(false);
  const [testing, setTesting] = useState(false);
  const [alertDetailHint, setAlertDetailHint] = useState('');
  const previewSequence = useRef(0);

  useCurrentEffect(({ isCurrent }) => {
    const loadSupportingData = async () => {
      const [catalogResult, channelsResult] = await Promise.allSettled([
        api.getNotificationTemplateCatalog(),
        api.getChannelList({}),
      ]);
      if (!isCurrent()) return;
      if (catalogResult.status === 'fulfilled') {
        setVariables(catalogResult.value.variables || []);
        setEventBlock(catalogResult.value.event_block || null);
      }
      if (channelsResult.status === 'fulfilled') {
        setChannels(channelsResult.value || []);
      }
    };
    const loadDetail = async () => {
      if (!templateId) return;
      setLoading(true);
      setDetailReady(false);
      setDetailLoadFailed(false);
      try {
        const item: NotificationTemplateItem = await api.getNotificationTemplate(templateId);
        if (!isCurrent()) return;
        form.setFieldsValue({ name: item.name, description: item.description });
        setRevision(item.revision);
        setTeam(item.team);
        setTemplateScope(item.scope);
        setChannelId(item.channel_id || undefined);
        const loadedContents = item.scope === 'alert_operation'
          ? item.contents.map(formatLegacyAlertOperationContent)
          : item.contents;
        if (item.scope === 'alert_operation' && item.channel_id) {
          setTestChannelId(channelOptionValue({
            id: item.channel_id,
            channel_type: loadedContents[0]?.channel_type || 'email',
          }));
        }
        setContents(loadedContents);
        setActiveChannel(contentTabKey(loadedContents[0] || { channel_type: 'email' }));
        setDetailReady(true);
      } catch {
        if (!isCurrent()) return;
        setDetailLoadFailed(true);
        messageApi.error(t('common.loadFailed'));
      } finally {
        if (isCurrent()) setLoading(false);
      }
    };
    setAlertDetailHint(buildAlarmDetailTemplateHint(window.location.origin));
    void loadSupportingData();
    void loadDetail();
  }, [templateId, reloadToken]);

  const activeContent = useMemo(
    () => contents.find((item) => contentTabKey(item) === activeChannel) || DEFAULT_CONTENTS[0],
    [activeChannel, contents],
  );
  const activeInstanceChannel = channels.find((channel) => channel.id === activeContent.channel_id);
  const activeChannelConfig = activeContent.channel_id
    ? {
      key: contentTabKey(activeContent),
      labelKey: '',
      editorMode: 'text' as const,
      previewMode: 'text' as const,
      hasSubject: activeInstanceChannel?.delivery === 'generic_body',
    }
    : (getNotificationTemplateChannel(activeContent.channel_type) || {
      key: activeContent.channel_type,
      labelKey: '',
      editorMode: 'text' as const,
      previewMode: 'text' as const,
      hasSubject: false,
    });
  const isOperationTemplate = templateScope === 'alert_operation';
  const showAlertDetailHint = templateScope !== 'unassigned_summary';
  const visibleVariables = useMemo(
    () => variables.filter((variable) => !variable.scopes || variable.scopes.includes(templateScope)),
    [templateScope, variables],
  );
  const isParameterPage = Boolean(
    (activeContent.parameter_templates && 'mode' in activeContent.parameter_templates)
    || activeInstanceChannel?.delivery === 'template_params'
    || activeContent.channel_type === 'sms'
    || activeContent.channel_type === 'voice',
  );
  const parameterTemplates = isParameterTemplates(activeContent.parameter_templates)
    ? activeContent.parameter_templates
    : (isParameterPage && activeInstanceChannel ? defaultParameterTemplates(activeInstanceChannel) : undefined);
  const parameterMismatch = Boolean(
    activeInstanceChannel
    && parameterTemplates
    && !parameterTemplatesMatchChannel(parameterTemplates, activeInstanceChannel),
  );
  const usedVariablePaths = useMemo(() => {
    const parameterSource = parameterTemplates
      ? (Array.isArray(parameterTemplates.values)
        ? parameterTemplates.values.join('\n')
        : Object.values(parameterTemplates.values).join('\n'))
      : '';
    const source = `${activeContent.subject_template}\n${activeContent.body_template}\n${parameterSource}`;
    const paths = new Set<string>();
    for (const match of source.matchAll(/\{\{\s*([^{}@]+?)\s*\}\}/g)) {
      paths.add(match[1].trim());
    }
    return paths;
  }, [activeContent.body_template, activeContent.subject_template, parameterTemplates]);
  const operationChannels = useMemo(
    () => channels.filter((channel) => channel.channel_type !== 'im_notification'
      && (!channel.team
      || channel.team.some((channelTeam) => team.includes(Number(channelTeam))))),
    [channels, team],
  );
  const testChannelOptions = useMemo(
    () => channels
      .filter((channel) => isOperationTemplate
        ? channel.id === channelId
        : contents.some((content) => (
          content.channel_id ? content.channel_id === channel.id : content.channel_type === channel.channel_type
        )))
      .map((channel) => ({ label: channel.name, value: channelOptionValue(channel) })),
    [channelId, channels, contents, isOperationTemplate],
  );
  const channelVersionOptions = useMemo(() => {
    const selectable = NOTIFICATION_TEMPLATE_CHANNELS.map((channel) => ({
      value: channel.key,
      label: t(channel.labelKey),
    }));
    const instanceOptions = channels.filter(isInstanceChannel).map((channel) => ({
      value: `channel:${channel.id}`,
      label: channel.name,
    }));
    const retained = contents
      .filter((content) => !selectable.some((option) => option.value === contentTabKey(content))
        && !instanceOptions.some((option) => option.value === contentTabKey(content)))
      .map((content) => {
        const channel = getNotificationTemplateChannel(content.channel_type);
        return {
          value: contentTabKey(content),
          label: channel ? t(channel.labelKey) : content.channel_type,
        };
      });
    return [...selectable, ...instanceOptions, ...retained];
  }, [channels, contents, t]);
  const testReceiverOptions = useMemo(
    () => userList.map((user) => {
      const displayName = typeof user.display_name === 'string' ? user.display_name : '';
      return {
        label: displayName ? `${displayName} (${user.username})` : user.username,
        value: user.username,
      };
    }),
    [userList],
  );

  useEffect(() => {
    if (!username) return;
    setTestReceivers((current) => current.length > 0 ? current : [username]);
  }, [username]);

  useEffect(() => {
    if (!testOpen || testChannelOptions.length === 0) return;
    setTestChannelId((current) => {
      if (testChannelOptions.some((option) => option.value === current)) return current;
      const activeChannelKey = channels.find((channel) => (
        activeContent.channel_id ? channel.id === activeContent.channel_id : channel.channel_type === activeContent.channel_type
      ));
      const activeValue = activeChannelKey ? channelOptionValue(activeChannelKey) : undefined;
      return testChannelOptions.find((option) => option.value === activeValue)?.value
        || testChannelOptions[0].value;
    });
  }, [activeChannel, activeContent.channel_id, activeContent.channel_type, channels, testChannelOptions, testOpen]);

  const updateContent = (patch: Partial<NotificationTemplateContent>) => {
    setContents((current) => current.map((item) => contentTabKey(item) === activeChannel ? { ...item, ...patch } : item));
  };

  const insertIntoBody = (text: string) => {
    const editor = bodyEditorRef.current;
    if (!editor) {
      updateContent({ body_template: `${activeContent.body_template}${text}` });
      return;
    }
    editor.session.insert(editor.getCursorPosition(), text);
    editor.focus();
  };

  const insertVariable = (text: string) => {
    if (isParameterPage && parameterTemplates && parameterFocusRef.current != null) {
      const key = parameterFocusRef.current;
      if (parameterTemplates.mode === 'named' && !Array.isArray(parameterTemplates.values) && typeof key === 'string') {
        updateContent({
          parameter_templates: {
            mode: 'named',
            values: { ...parameterTemplates.values, [key]: `${parameterTemplates.values[key] || ''}${text}` },
          },
        });
        return;
      }
      if (parameterTemplates.mode === 'ordered' && Array.isArray(parameterTemplates.values) && typeof key === 'number') {
        const values = [...parameterTemplates.values];
        values[key] = `${values[key] || ''}${text}`;
        updateContent({ parameter_templates: { mode: 'ordered', values } });
        return;
      }
    }
    const input = subjectInputRef.current?.input;
    if (insertTargetRef.current !== 'subject' || !input) {
      insertIntoBody(text);
      return;
    }
    const start = input.selectionStart ?? activeContent.subject_template.length;
    const end = input.selectionEnd ?? start;
    const current = activeContent.subject_template;
    const next = `${current.slice(0, start)}${text}${current.slice(end)}`;
    if (next.length > SUBJECT_TEMPLATE_MAX_LENGTH) return;
    subjectCaretRef.current = start + text.length;
    updateContent({ subject_template: next });
  };

  useLayoutEffect(() => {
    const caret = subjectCaretRef.current;
    if (caret == null) return;
    subjectCaretRef.current = null;
    const input = subjectInputRef.current?.input;
    if (!input) return;
    input.focus();
    input.setSelectionRange(caret, caret);
  }, [activeContent.subject_template]);

  const applyEventBlock = (text: string) => {
    const body = activeContent.body_template;
    const matches = [...body.matchAll(/\{\{@\s*events\b[\s\S]*?@\}\}/g)];
    const last = matches.at(-1);
    if (last?.index === undefined) {
      insertIntoBody(text);
      return;
    }
    updateContent({
      body_template: `${body.slice(0, last.index)}${text}${body.slice(last.index + last[0].length)}`,
    });
  };

  const updateChannels = (selected: string[]) => {
    if (selected.length === 0) {
      messageApi.warning(t('settings.notificationTemplate.selectAtLeastOneChannel'));
      return;
    }
    setContents((current) => selected.map((key) => {
      const existing = current.find((item) => contentTabKey(item) === key);
      if (existing) return existing;
      if (key.startsWith('channel:')) {
        const channel = channels.find((item) => `channel:${item.id}` === key);
        if (!channel) {
          return { channel_type: key, subject_template: '', body_template: '' };
        }
        if (channel.delivery === 'template_params' || channel.channel_type === 'sms' || channel.channel_type === 'voice') {
          return {
            channel_type: channel.channel_type,
            channel_id: channel.id,
            subject_template: '',
            body_template: '',
            parameter_templates: defaultParameterTemplates(channel),
          };
        }
        return {
          channel_type: channel.channel_type,
          channel_id: channel.id,
          subject_template: '',
          body_template: INSTANCE_BODY_DEFAULT,
        };
      }
      return current.find((item) => item.channel_type === key)
        || DEFAULT_CONTENTS.find((item) => item.channel_type === key)
        || { channel_type: key, subject_template: '', body_template: '' };
    }));
    if (!selected.includes(activeChannel)) setActiveChannel(selected[0]);
  };

  const updateOperationChannel = (selectedChannelId: number) => {
    const channel = operationChannels.find((item) => item.id === selectedChannelId);
    if (!channel) return;
    const saved = contents.find((item) => (
      isInstanceChannel(channel) ? item.channel_id === channel.id : item.channel_type === channel.channel_type
    ));
    const fallback = DEFAULT_ALERT_OPERATION_TEMPLATE_CONTENTS.find((item) => item.channel_type === channel.channel_type);
    const nextContent = saved
      || (fallback
        ? {
          ...fallback,
          body_template: insertAlertDetailExample(
            fallback.body_template,
            window.location.origin,
            channel.channel_type === 'email',
          ),
        }
        : {
          channel_type: channel.channel_type,
          channel_id: isInstanceChannel(channel) ? channel.id : null,
          subject_template: '',
          body_template: channel.delivery === 'generic_body' ? INSTANCE_BODY_DEFAULT : '',
          ...(channel.delivery === 'template_params' || channel.channel_type === 'sms' || channel.channel_type === 'voice'
            ? { parameter_templates: defaultParameterTemplates(channel), body_template: '' }
            : {}),
        });
    setChannelId(selectedChannelId);
    setTestChannelId(channelOptionValue(channel));
    setContents([nextContent]);
    setActiveChannel(contentTabKey(nextContent));
  };

  const refreshPreview = async () => {
    if (!detailReady) return;
    const sequence = ++previewSequence.current;
    setPreviewing(true);
    try {
      const result = await api.previewNotificationTemplate({
        scope: templateScope,
        ...(isOperationTemplate ? { channel_id: channelId } : {}),
        channel_type: activeContent.channel_type,
        subject_template: activeContent.subject_template,
        body_template: activeContent.body_template,
        ...(parameterTemplates ? { parameter_templates: parameterTemplates } : {}),
      });
      if (sequence === previewSequence.current) setPreview(result);
    } catch (error: unknown) {
      if (sequence === previewSequence.current) {
        messageApi.error(getApiError(error)?.data?.detail || t('alarmCommon.operateFailed'));
      }
    } finally {
      if (sequence === previewSequence.current) setPreviewing(false);
    }
  };

  useEffect(() => {
    if (!detailReady) return;
    const timer = window.setTimeout(() => void refreshPreview(), 350);
    return () => {
      window.clearTimeout(timer);
      previewSequence.current += 1;
    };
  }, [activeChannel, activeContent.subject_template, activeContent.body_template, activeContent.parameter_templates, detailReady]);

  const save = async () => {
    if (!detailReady) return;
    const values = await form.validateFields();
    const mismatched = contents.some((content) => {
      if (!content.channel_id || !isParameterTemplates(content.parameter_templates)) {
        return false;
      }
      const channel = channels.find((item) => item.id === content.channel_id);
      return Boolean(channel && !parameterTemplatesMatchChannel(content.parameter_templates, channel));
    });
    if (mismatched) {
      messageApi.error(t('settings.notificationTemplate.parameterMismatch'));
      return;
    }
    setSaving(true);
    try {
      const payload: NotificationTemplatePayload = {
        ...values,
        ...(templateId ? { team } : {}),
        scope: templateScope,
        ...(isOperationTemplate ? { channel_id: channelId } : {}),
        revision,
        contents,
      };
      if (templateId) {
        await api.updateNotificationTemplate(templateId, payload);
      } else {
        await api.createNotificationTemplate(payload);
      }
      messageApi.success(t('settings.notificationTemplate.saveSuccess'));
      router.push('/alarm/settings/notificationTemplates');
    } catch (error: unknown) {
      const response = getApiError(error);
      if (response?.status === 409) {
        messageApi.error(response.data?.revision || t('alarmCommon.operateFailed'));
      } else {
        messageApi.error(
          response?.data?.contents?.[0]?.detail
          || response?.data?.detail
          || (error instanceof Error ? error.message : '')
          || t('alarmCommon.operateFailed'),
        );
      }
    } finally {
      setSaving(false);
    }
  };

  const previewBody = isParameterPage
    ? JSON.stringify(preview.template_params ?? {}, null, 2)
    : preview.body;
  const renderedPreview = activeChannelConfig.previewMode === 'html'
    ? DOMPurify.sanitize(previewBody)
    : activeChannelConfig.previewMode === 'markdown'
      ? DOMPurify.sanitize(markdown.render(previewBody))
      : `<pre>${markdown.utils.escapeHtml(previewBody)}</pre>`;
  const previewHtml = activeChannel === 'enterprise_wechat_bot'
    ? colorizeWecomMarkdownPreview(renderedPreview)
    : activeChannel === 'feishu_bot'
      ? colorizeFeishuMarkdownPreview(renderedPreview)
      : renderedPreview;
  const previewStyle = activeChannel === 'enterprise_wechat_bot'
    ? `<style>${WECOM_MARKDOWN_PREVIEW_STYLE}</style>`
    : activeChannel === 'feishu_bot'
      ? `<style>${FEISHU_MARKDOWN_PREVIEW_STYLE}</style>`
      : '';
  const previewDocument = `<!doctype html><html><head><meta charset="utf-8"><meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'">${previewStyle}</head><body>${previewHtml}</body></html>`;

  const openTestModal = async () => {
    const activeChannelItem = channels.find((channel) => (
      activeContent.channel_id ? channel.id === activeContent.channel_id : channel.channel_type === activeContent.channel_type
    ));
    const activeChannelKey = activeChannelItem ? channelOptionValue(activeChannelItem) : undefined;
    if (!testChannelOptions.some((option) => option.value === testChannelId)) {
      setTestChannelId(
        testChannelOptions.find((option) => option.value === activeChannelKey)?.value
        || testChannelOptions[0]?.value,
      );
    }
    setTestOpen(true);
    setTestAlertsLoading(true);
    try {
      const result = await getAlarmList({ page: 1, page_size: 50 });
      const items = result?.items || [];
      setTestAlerts(items);
      setTestAlertId((current) => items.some((item: AlarmTableDataItem) => item.id === current)
        ? current
        : undefined);
    } catch {
      setTestAlerts([]);
      messageApi.error(t('settings.notificationTemplate.testAlertLoadFailed'));
    } finally {
      setTestAlertsLoading(false);
    }
  };

  const testSend = async () => {
    if (!testChannelId || !testAlertId || testReceivers.length === 0) return;
    const selectedChannel = channels.find((channel) => channelOptionValue(channel) === testChannelId);
    const selectedContent = contents.find((content) => (
      selectedChannel && isInstanceChannel(selectedChannel)
        ? content.channel_id === selectedChannel.id
        : content.channel_type === selectedChannel?.channel_type
    ));
    if (!selectedChannel || !selectedContent) return;
    setTesting(true);
    try {
      await api.testSendDraftNotificationTemplate({
        ...(templateId ? { template_id: Number(templateId) } : {}),
        channel_id: selectedChannel.id,
        alert_id: testAlertId,
        receivers: testReceivers,
        scope: templateScope,
        channel_type: selectedChannel.channel_type,
        subject_template: selectedContent.subject_template,
        body_template: selectedContent.body_template,
        ...(selectedContent.parameter_templates && 'mode' in selectedContent.parameter_templates
          ? { parameter_templates: selectedContent.parameter_templates }
          : {}),
      });
      messageApi.success(t('settings.notificationTemplate.testSuccess'));
      setTestOpen(false);
    } catch (error: unknown) {
      const data = getApiError(error)?.data;
      messageApi.error(
        data?.alert_id
        || data?.receivers
        || data?.channel_id
        || data?.channel_type
        || data?.template_id
        || data?.detail
        || t('alarmCommon.operateFailed'),
      );
    } finally {
      setTesting(false);
    }
  };

  return (
    <>
      {messageContextHolder}
      <Spin spinning={loading}>
        <div className="flex min-h-[calc(100vh-160px)] flex-col gap-4 p-4">
          <div className="flex flex-col gap-3 lg:flex-row lg:items-start lg:justify-between">
            <div className="flex min-w-0 flex-wrap items-start gap-3">
              <Button
                icon={<ArrowLeftOutlined aria-hidden="true" />}
                aria-label={t('settings.notificationTemplate.backToTemplates')}
                onClick={() => router.push('/alarm/settings/notificationTemplates')}
              >
                {t('settings.notificationTemplate.backToTemplates')}
              </Button>
              <div className="min-w-0">
                <Space size={8} wrap>
                  <Typography.Title level={4} className="!mb-0">
                    {isOperationTemplate
                      ? t('settings.notificationTemplate.operationEditorTitle')
                      : templateId ? t('settings.notificationTemplate.editorTitle') : t('settings.notificationTemplate.createTitle')}
                  </Typography.Title>
                  {isOperationTemplate && (
                    <Tag color="blue">{t('settings.notificationTemplate.builtinTemplate')}</Tag>
                  )}
                </Space>
                {isOperationTemplate && (
                  <Typography.Text type="secondary" className="mt-1 block">
                    {t('settings.notificationTemplate.operationEditorDescription')}
                  </Typography.Text>
                )}
              </div>
            </div>
            <Space wrap>
              <Button disabled={!detailReady} onClick={() => void openTestModal()}>
                {t('settings.notificationTemplate.testSend')}
              </Button>
              <Button disabled={!detailReady} icon={<EyeOutlined />} loading={previewing} onClick={() => void refreshPreview()}>
                {t('settings.notificationTemplate.refreshPreview')}
              </Button>
              <Button disabled={!detailReady} type="primary" icon={<SaveOutlined />} loading={saving} onClick={() => void save()}>
                {t('common.save')}
              </Button>
            </Space>
          </div>

          {detailLoadFailed && (
            <Alert
              type="error"
              showIcon
              message={t('common.loadFailed')}
              action={<Button size="small" onClick={() => setReloadToken((value) => value + 1)}>{t('common.retry')}</Button>}
            />
          )}

          {detailReady && <>
          <Modal
            open={testOpen}
            title={t('settings.notificationTemplate.testSend')}
            okButtonProps={{
              loading: testing,
              disabled: !testChannelId || !testAlertId || testReceivers.length === 0,
            }}
            onOk={() => void testSend()}
            onCancel={() => setTestOpen(false)}
          >
            <div className="flex flex-col gap-4 py-3">
              <div className="flex flex-col gap-2">
                <Typography.Text strong>{t('settings.notificationTemplate.testAlert')}</Typography.Text>
                <Select
                  aria-label={t('settings.notificationTemplate.testAlert')}
                  showSearch
                  optionFilterProp="label"
                  loading={testAlertsLoading}
                  placeholder={t('settings.notificationTemplate.testAlertPlaceholder')}
                  value={testAlertId}
                  onChange={setTestAlertId}
                  options={testAlerts.map((alert) => ({
                    label: `[${alert.alert_id}] ${alert.title}${alert.resource_name ? ` · ${alert.resource_name}` : ''}`,
                    value: alert.id,
                  }))}
                  notFoundContent={testAlertsLoading
                    ? <Spin size="small" />
                    : t('settings.notificationTemplate.noTestAlerts')}
                />
                <Typography.Text type="secondary">
                  {t('settings.notificationTemplate.testAlertHint')}
                </Typography.Text>
              </div>
              <div className="flex flex-col gap-2">
                <Typography.Text strong>{t('settings.notificationTemplate.testReceivers')}</Typography.Text>
                <Select
                  aria-label={t('settings.notificationTemplate.testReceivers')}
                  mode="multiple"
                  showSearch
                  optionFilterProp="label"
                  maxTagCount="responsive"
                  placeholder={t('settings.notificationTemplate.testReceiversPlaceholder')}
                  value={testReceivers}
                  onChange={setTestReceivers}
                  options={testReceiverOptions}
                />
                <Typography.Text type="secondary">
                  {t('settings.notificationTemplate.testReceiversHint')}
                </Typography.Text>
              </div>
              <div className="flex flex-col gap-2">
                <Typography.Text strong>{t('settings.notificationTemplate.testChannel')}</Typography.Text>
              <Select
                aria-label={t('settings.notificationTemplate.testChannel')}
                placeholder={t('settings.notificationTemplate.testChannel')}
                value={testChannelId}
                disabled={isOperationTemplate}
                onChange={setTestChannelId}
                options={testChannelOptions}
              />
              <Typography.Text type="secondary">
                {t('settings.notificationTemplate.testTargetHint')}
              </Typography.Text>
              </div>
            </div>
          </Modal>

          <Card
            size="small"
            title={t(isOperationTemplate
              ? 'settings.notificationTemplate.notificationSettings'
              : 'settings.notificationTemplate.basicInfo')}
          >
            <Form form={form} layout="vertical">
              {isOperationTemplate ? (
                <>
                  <Form.Item name="name" hidden><Input /></Form.Item>
                  <Form.Item name="description" hidden><Input /></Form.Item>
                </>
              ) : (
                <div className="grid grid-cols-1 gap-x-4 lg:grid-cols-2">
                  <Form.Item name="name" label={t('settings.notificationTemplate.name')} rules={[{ required: true }]}>
                    <Input maxLength={100} />
                  </Form.Item>
                  <Form.Item name="description" label={t('settings.notificationTemplate.description')}>
                    <Input maxLength={500} />
                  </Form.Item>
                </div>
              )}
              {isOperationTemplate ? (
                <Form.Item
                  required
                  label={t('settings.notificationTemplate.operationChannel')}
                  className="!mb-3"
                >
                  <Select
                    className="w-full"
                    value={channelId}
                    placeholder={t('settings.notificationTemplate.operationChannelPlaceholder')}
                    options={operationChannels.map((channel) => ({ label: channel.name, value: channel.id }))}
                    onChange={updateOperationChannel}
                  />
                </Form.Item>
              ) : (
                <Form.Item label={t('settings.notificationTemplate.channels')} className="!mb-3">
                  <Select
                    mode="multiple"
                    className="w-full"
                    aria-label={t('settings.notificationTemplate.channels')}
                    value={contents.map((item) => contentTabKey(item))}
                    options={channelVersionOptions}
                    onChange={updateChannels}
                    virtual={false}
                  />
                </Form.Item>
              )}
              <Alert
                type="info"
                showIcon
                message={t(isOperationTemplate
                  ? 'settings.notificationTemplate.operationChannelHint'
                  : 'settings.notificationTemplate.channelVersionHint')}
              />
            </Form>
          </Card>

          <div className="grid min-h-0 flex-1 grid-cols-1 gap-4 xl:grid-cols-2">
            <Card className="min-h-0" styles={{ body: { height: '100%' } }}>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <Typography.Text strong>{t('settings.notificationTemplate.contentEditor')}</Typography.Text>
                <Space size={4}>
                  <Typography.Text type="secondary">
                    {t('settings.notificationTemplate.editingVersion')}：{activeInstanceChannel?.name || (activeChannelConfig.labelKey ? t(activeChannelConfig.labelKey) : activeContent.channel_type)}
                  </Typography.Text>
                  <Tag>
                    {activeChannelConfig.editorMode === 'html'
                      ? 'HTML'
                      : activeChannelConfig.editorMode === 'markdown'
                        ? 'Markdown'
                        : 'Text'}
                  </Tag>
                </Space>
              </div>
              {isOperationTemplate ? (
                <div className="my-3">
                  <Tag>{activeInstanceChannel?.name || (activeChannelConfig.labelKey ? t(activeChannelConfig.labelKey) : activeContent.channel_type)}</Tag>
                </div>
              ) : (
                <Tabs
                  activeKey={activeChannel}
                  onChange={setActiveChannel}
                  items={contents.map((content) => {
                    const instance = channels.find((channel) => channel.id === content.channel_id);
                    const channel = getNotificationTemplateChannel(content.channel_type);
                    return {
                      key: contentTabKey(content),
                      label: instance?.name || (channel ? t(channel.labelKey) : content.channel_type),
                    };
                  })}
                />
              )}
              <div className="mb-3 flex flex-wrap items-center gap-2">
                <Typography.Text type="secondary">{t('settings.notificationTemplate.variables')}：</Typography.Text>
                <ChannelColorTip channelType={activeContent.channel_type} onInsert={insertVariable} />
                {visibleVariables.map((variable) => {
                  const used = usedVariablePaths.has(variable.path);
                  return (
                    <Button
                      key={variable.path}
                      size="small"
                      type={used ? 'primary' : 'default'}
                      ghost={used}
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => insertVariable(`{{ ${variable.path} }}`)}
                    >
                      {variable.label}
                    </Button>
                  );
                })}
                {showAlertDetailHint && (
                  <Tooltip
                    title={alertDetailHint}
                    styles={{
                      root: { maxWidth: 520 },
                      body: { userSelect: 'text', whiteSpace: 'normal', wordBreak: 'break-all' },
                    }}
                  >
                    <Button
                      size="small"
                      onMouseDown={(event) => event.preventDefault()}
                      onClick={() => {
                        if (alertDetailHint) insertVariable(alertDetailHint);
                      }}
                    >
                      {t('settings.notificationTemplate.alertDetailLinkHint')}
                    </Button>
                  </Tooltip>
                )}
                {eventBlock && (
                  <EventBlockInsert
                    catalog={eventBlock}
                    source={activeContent.body_template}
                    onApply={applyEventBlock}
                  />
                )}
              </div>
              {isParameterPage ? (
                <div className="flex flex-col gap-3">
                  <Typography.Text type="secondary">{t('settings.notificationTemplate.parameterHint')}</Typography.Text>
                  {parameterMismatch && (
                    <Alert
                      type="warning"
                      showIcon
                      message={t('settings.notificationTemplate.parameterMismatch')}
                      action={(
                        <Button
                          size="small"
                          onClick={() => {
                            if (!activeInstanceChannel || !parameterTemplates) return;
                            updateContent({
                              parameter_templates: rebuildParameterTemplates(parameterTemplates, activeInstanceChannel),
                            });
                          }}
                        >
                          {t('settings.notificationTemplate.regenerateParameters')}
                        </Button>
                      )}
                    />
                  )}
                  {parameterTemplates?.mode === 'named' && !Array.isArray(parameterTemplates.values)
                    ? Object.entries(parameterTemplates.values).map(([name, value]) => (
                      <div key={name}>
                        <Typography.Text>{name}</Typography.Text>
                        <Input
                          className="mt-1"
                          aria-label={name}
                          value={value}
                          onFocus={() => {
                            parameterFocusRef.current = name;
                          }}
                          onChange={(event) => updateContent({
                            parameter_templates: {
                              mode: 'named',
                              values: { ...parameterTemplates.values, [name]: event.target.value },
                            },
                          })}
                        />
                      </div>
                    ))
                    : (Array.isArray(parameterTemplates?.values) ? parameterTemplates.values : []).map((value, index) => (
                      <div key={index}>
                        <Typography.Text>
                          {t('settings.notificationTemplate.parameterSlot', undefined, { index: index + 1 })}
                        </Typography.Text>
                        <Input
                          className="mt-1"
                          aria-label={t('settings.notificationTemplate.parameterSlot', undefined, { index: index + 1 })}
                          value={value}
                          onFocus={() => {
                            parameterFocusRef.current = index;
                          }}
                          onChange={(event) => {
                            const values = [...(parameterTemplates?.values as string[] || [])];
                            values[index] = event.target.value;
                            updateContent({ parameter_templates: { mode: 'ordered', values } });
                          }}
                        />
                      </div>
                    ))}
                </div>
              ) : (
                <>
                  {activeChannelConfig.hasSubject && (
                    <div className="mb-3">
                      <Typography.Text>{t('settings.notificationTemplate.subject')}</Typography.Text>
                      <Input
                        ref={subjectInputRef}
                        className="mt-1"
                        value={activeContent.subject_template}
                        maxLength={SUBJECT_TEMPLATE_MAX_LENGTH}
                        onFocus={() => {
                          insertTargetRef.current = 'subject';
                        }}
                        onChange={(event) => updateContent({ subject_template: event.target.value })}
                      />
                    </div>
                  )}
                  <Typography.Text>{t('settings.notificationTemplate.body')}</Typography.Text>
                  <AceEditor
                    onLoad={(editor) => {
                      bodyEditorRef.current = editor;
                    }}
                    className="mt-1 overflow-hidden rounded border border-[var(--color-border-2)]"
                    mode={activeChannelConfig.editorMode}
                    theme="github"
                    width="100%"
                    height="clamp(360px, calc(100vh - 570px), 640px)"
                    value={activeContent.body_template}
                    onFocus={() => {
                      insertTargetRef.current = 'body';
                    }}
                    onChange={(value) => updateContent({ body_template: value })}
                    wrapEnabled
                    setOptions={{ showPrintMargin: false, useWorker: false, tabSize: 2 }}
                  />
                </>
              )}
            </Card>

            <Card
              title={t('settings.notificationTemplate.preview')}
              className="min-h-0"
              extra={<Tag>{activeChannelConfig.editorMode === 'html' ? 'HTML' : activeChannelConfig.editorMode === 'markdown' ? 'Markdown' : 'Text'}</Tag>}
            >
              {preview.subject && <Typography.Title level={5}>{preview.subject}</Typography.Title>}
              {preview.missing_fields.length > 0 && (
                <Alert
                  className="mb-3"
                  type="warning"
                  showIcon
                  message={`${t('settings.notificationTemplate.missing')}：${preview.missing_fields.join(', ')}`}
                />
              )}
              <iframe
                title={t('settings.notificationTemplate.preview')}
                sandbox=""
                referrerPolicy="no-referrer"
                srcDoc={previewDocument}
                className="h-[calc(100vh-380px)] min-h-[520px] max-h-[800px] w-full rounded border border-[var(--color-border-2)] bg-[var(--color-bg-1)]"
              />
            </Card>
          </div>
          </>}
        </div>
      </Spin>
    </>
  );
}
