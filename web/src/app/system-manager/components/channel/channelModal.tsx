'use client';
import React, { useState, useEffect, useRef } from 'react';
import { useSearchParams } from 'next/navigation';
import { Button, Divider, Form, message, Select, Spin } from 'antd';
import { ExportOutlined, ReloadOutlined } from '@ant-design/icons';
import { useTranslation } from '@/utils/i18n';
import DynamicForm from '@/components/dynamic-form';
import OperateModal from '@/components/operate-modal'
import { NotificationChannelPack, useChannelApi } from '@/app/system-manager/api/channel';
import { useNatsChannelExtension } from '@/app/system-manager/hooks/useNatsChannelExtension';
import { ChannelType } from '@/app/system-manager/types/channel';
import NotificationTagSelect, { NotificationTagOption } from '@/app/system-manager/components/channel/NotificationTagSelect';
import CloudParameterList from '@/app/system-manager/components/channel/cloudParameterList';

interface ChannelModalProps {
  visible: boolean;
  onClose: () => void;
  type: 'add' | 'edit';
  channelId: string | null;
  onSuccess: () => void;
}

const WEBHOOK_SUB_TYPES: ChannelType[] = ['enterprise_wechat_bot', 'feishu_bot', 'dingtalk_bot', 'teams_bot', 'custom_webhook'];
const BUILTIN_CHANNEL_TYPES = new Set<string>([
  'email',
  'enterprise_wechat',
  'enterprise_wechat_bot',
  'nats',
  'feishu_bot',
  'dingtalk_bot',
  'teams_bot',
  'custom_webhook',
  'sms',
  'voice',
]);

const packControlType = (field: NotificationChannelPack['instance_template'][number]) => {
  if (field.secret || field.field_type === 'password') {
    return 'editablePwd';
  }
  if (field.field_type === 'textarea') {
    return 'textarea';
  }
  if (field.field_type === 'number') {
    return 'inputNumber';
  }
  if (field.field_type === 'boolean') {
    return 'switch';
  }
  if (field.field_type === 'select') {
    return 'select';
  }
  return 'input';
};

const GROUP_BOT_PROVIDER: Partial<Record<ChannelType, string>> = {
  enterprise_wechat_bot: 'wecom',
  feishu_bot: 'feishu',
  dingtalk_bot: 'dingtalk',
  teams_bot: 'teams',
};

interface AccountAssociationOption {
  id: number;
  name: string;
  integration_instance_id: number;
  integration_instance_name: string;
}

function AccountAssociationField({
  value,
  onChange,
  options,
  loading,
  onRefresh,
  onManage,
  placeholder,
  manageLabel,
}: {
  value?: number | null;
  onChange?: (value: number | null) => void;
  options: AccountAssociationOption[];
  loading?: boolean;
  onRefresh?: () => void;
  onManage?: () => void;
  placeholder?: string;
  manageLabel?: string;
}) {
  return (
    <div className="flex items-start gap-2">
      <Select
        className="min-w-0 flex-1"
        allowClear
        placeholder={placeholder}
        value={value ?? undefined}
        options={options.map((item) => ({
          value: item.id,
          label: `${item.name}（${item.integration_instance_name}）`,
        }))}
        onChange={(next) => onChange?.(next ?? null)}
        dropdownRender={(menu) => (
          <>
            {menu}
            <Divider style={{ margin: '8px 0' }} />
            <div className="px-2 pb-1">
              <Button
                type="link"
                size="small"
                icon={<ExportOutlined />}
                onMouseDown={(event) => event.preventDefault()}
                onClick={onManage}
              >
                {manageLabel}
              </Button>
            </div>
          </>
        )}
      />
      <Button icon={<ReloadOutlined />} loading={loading} onClick={onRefresh} />
    </div>
  );
}

const isWebhookSubType = (ct: string): boolean => WEBHOOK_SUB_TYPES.includes(ct as ChannelType);

/** 邮件通道 config 的稳定字段集；避免关闭认证保存后缺 smtp_user 导致编辑再开启时无法渲染。 */
const ensureEmailConfig = (config: Record<string, unknown> = {}): Record<string, unknown> => ({
  smtp_server: '',
  port: '',
  smtp_auth_enabled: true,
  smtp_user: '',
  smtp_pwd: '',
  smtp_usessl: false,
  smtp_usetls: false,
  mail_sender: '',
  ...config,
});

const cloudDefaultConfig = () => ({
  provider: 'tencent',
  secret_id: '',
  secret_key: '',
  sdk_app_id: '',
  sign_name: '',
  template_id: '',
  access_key_id: '',
  access_key_secret: '',
  template_code: '',
  called_show_number: '',
  parameters: [],
});

const getDefaultConfig = (st: ChannelType): Record<string, unknown> => {
  switch (st) {
    case 'feishu_bot':
    case 'dingtalk_bot':
      return { webhook_url: '', sign_secret: '' };
    case 'teams_bot':
      return { webhook_url: '' };
    case 'custom_webhook':
      return { webhook_url: '', request_method: 'POST', headers: '', body_template: '' };
    case 'enterprise_wechat_bot':
    default:
      return { webhook_url: '' };
  }
};

const getMergedConfig = (st: ChannelType, serverConfig: Record<string, unknown>): Record<string, unknown> => {
  const defaults = getDefaultConfig(st);
  if (st === 'nats') {
    return {
      ...serverConfig,
      supports_notify_person: serverConfig.supports_notify_person === true,
    };
  }
  return { ...defaults, ...serverConfig };
};

const ChannelModal: React.FC<ChannelModalProps> = ({
  visible,
  onClose,
  type,
  channelId,
  onSuccess,
}) => {
  const { t } = useTranslation();
  const [form] = Form.useForm();
  const searchParams = useSearchParams();
  const channelType = (searchParams?.get('id') || 'email') as ChannelType;
  const {
    addChannel,
    updateChannel,
    getChannelDetail,
    testChannel,
    getNotificationTagCatalog,
    getGroupAccountAssociationOptions,
    getNotificationChannelPacks,
  } = useChannelApi();
  const natsExtension = useNatsChannelExtension();
  const [loading, setLoading] = useState<boolean>(false);
  const [confirmLoading, setConfirmLoading] = useState<boolean>(false);
  const [testLoading, setTestLoading] = useState<boolean>(false);
  const [channelData, setChannelData] = useState<any>({ config: {} });
  const [originalSmtpPwd, setOriginalSmtpPwd] = useState<string | undefined>(undefined);
  const [originalWebhookUrl, setOriginalWebhookUrl] = useState<string | undefined>(undefined);
  const [originalSignSecret, setOriginalSignSecret] = useState<string | undefined>(undefined);
  const [subType, setSubType] = useState<ChannelType>('enterprise_wechat_bot');
  const [pendingFormFill, setPendingFormFill] = useState<Record<string, unknown> | null>(null);
  const [tagOptions, setTagOptions] = useState<NotificationTagOption[]>([]);
  const [associationOptions, setAssociationOptions] = useState<AccountAssociationOption[]>([]);
  const [refreshingAssociations, setRefreshingAssociations] = useState(false);
  const isFillingForm = useRef<boolean>(false);

  const isWebhookChannel = channelType === 'enterprise_wechat_bot';
  const isCloudChannel = channelType === 'sms' || channelType === 'voice';
  const isPackChannel = !BUILTIN_CHANNEL_TYPES.has(channelType);
  const [packManifest, setPackManifest] = useState<NotificationChannelPack | null>(null);

  const watchedSubType = Form.useWatch('sub_type', form);
  const watchedNatsMode = Form.useWatch('nats_mode', form);
  const watchedSmtpAuthEnabled = Form.useWatch('smtp_auth_enabled', form);
  const watchedProvider = Form.useWatch('provider', form);
  const watchedParameters = Form.useWatch('parameters', form);
  useEffect(() => {
    if (!isWebhookChannel || !watchedSubType || isFillingForm.current) return;
    if (watchedSubType as ChannelType !== subType) {
      const newSt = watchedSubType as ChannelType;
      setSubType(newSt);
      const newConfig = getDefaultConfig(newSt);
      setChannelData((prev: any) => ({
        ...prev,
        channel_type: newSt,
        config: newConfig,
      }));
      const basicValues = form.getFieldsValue(['name', 'description', 'team']);
      form.setFieldsValue({ ...basicValues, sub_type: newSt, account_association: null, ...newConfig });
    }
  }, [watchedSubType]);

  const fetchChannelDetail = async (id: string) => {
    setLoading(true);
    try {
      const data = await getChannelDetail(id);
      setOriginalSmtpPwd(data.config?.smtp_pwd);
      setOriginalWebhookUrl(data.config?.webhook_url);
      setOriginalSignSecret(data.config?.sign_secret);
      const actualType = data.channel_type as ChannelType;
      const resolvedSubType = (isWebhookChannel && isWebhookSubType(actualType))
        ? actualType
        : 'enterprise_wechat_bot';
      if (isWebhookChannel) {
        setSubType(resolvedSubType);
      }
      const mergedConfig = isWebhookChannel
        ? getMergedConfig(resolvedSubType, data.config || {})
        : actualType === 'nats'
          ? natsExtension?.mergeConfig(data.config || {}) || getMergedConfig(actualType, data.config || {})
          : (actualType === 'email' || channelType === 'email')
            ? ensureEmailConfig(data.config || {})
            : data.config;
      const enrichedData = { ...data, config: mergedConfig };
      setChannelData(enrichedData);
      const formValues: Record<string, unknown> = {
        name: data.name,
        description: data.description,
        team: data.team,
        tag: Array.isArray(data.tag) ? data.tag : [],
        account_association: data.account_association ?? null,
        ...mergedConfig,
      };
      if (isWebhookChannel) {
        formValues.sub_type = resolvedSubType;
      }
      setPendingFormFill(formValues);
    } catch {
      message.error(t('common.fetchFailed'));
    } finally {
      setLoading(false);
    }
  };

  // Deferred form fill: runs after channelData update causes formFields recompute and field registration
  useEffect(() => {
    if (!pendingFormFill) return;
    isFillingForm.current = true;
    requestAnimationFrame(() => {
      form.setFieldsValue(pendingFormFill);
      setPendingFormFill(null);
      requestAnimationFrame(() => {
        isFillingForm.current = false;
      });
    });
  }, [pendingFormFill, form]);

  useEffect(() => {
    if (!visible) return;
    form.resetFields();
    setPendingFormFill(null);
    isFillingForm.current = false;
    setOriginalSmtpPwd(undefined);
    setOriginalWebhookUrl(undefined);
    setOriginalSignSecret(undefined);
    const defaultSubType: ChannelType = 'enterprise_wechat_bot';
    if (isWebhookChannel) {
      setSubType(defaultSubType);
    }
    getNotificationTagCatalog()
      .then((rows) => setTagOptions(Array.isArray(rows) ? rows : []))
      .catch(() => setTagOptions([]));
    if (type === 'edit' && channelId) {
      fetchChannelDetail(channelId);
    } else {
      setChannelData({
        name: '',
        channel_type: isWebhookChannel ? defaultSubType : channelType,
        description: '',
        config: isPackChannel ? {} : channelType === 'email' ? ensureEmailConfig() : isCloudChannel ? cloudDefaultConfig() : channelType === 'nats' ? {
          ...(natsExtension?.buildInitialConfig() || {
            nats_mode: 'request_reply',
            namespace: '',
            method_name: '',
            timeout: 60,
            supports_notify_person: true,
          }),
        } : getDefaultConfig(defaultSubType),
      });
    }
  }, [type, channelId, visible]);

  useEffect(() => {
    if (!visible || !isPackChannel) {
      setPackManifest(null);
      return;
    }
    let cancelled = false;
    getNotificationChannelPacks()
      .then((packs) => {
        if (!cancelled) {
          setPackManifest(packs.find((pack) => pack.key === channelType) || null);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setPackManifest(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [visible, isPackChannel, channelType]);

  const savedCloudParameters = Array.isArray(channelData.config?.parameters) ? channelData.config.parameters : [];
  const savedCloudProvider = channelData.config?.provider === 'aliyun' ? 'aliyun' : 'tencent';
  const formParameterCount = Array.isArray(watchedParameters) ? watchedParameters.length : 0;

  useEffect(() => {
    if (!visible || !isPackChannel || !packManifest || type !== 'add') {
      return;
    }
    const config: Record<string, unknown> = {};
    packManifest.instance_template.forEach((field) => {
      config[field.key] = field.default ?? '';
    });
    if (packManifest.delivery === 'template') {
      config.parameters = [];
    }
    setChannelData({
      name: '',
      channel_type: channelType,
      description: '',
      config,
    });
  }, [visible, isPackChannel, packManifest, type, channelType]);

  useEffect(() => {
    if (!visible || !isWebhookChannel || !GROUP_BOT_PROVIDER[subType]) {
      setAssociationOptions([]);
      return;
    }
    let cancelled = false;
    getGroupAccountAssociationOptions(subType)
      .then((rows) => {
        if (!cancelled) {
          setAssociationOptions(Array.isArray(rows) ? rows : []);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setAssociationOptions([]);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [visible, isWebhookChannel, subType]);

  const refreshAssociationOptions = async () => {
    if (!GROUP_BOT_PROVIDER[subType]) {
      return;
    }
    setRefreshingAssociations(true);
    try {
      const rows = await getGroupAccountAssociationOptions(subType);
      const nextOptions = Array.isArray(rows) ? rows : [];
      setAssociationOptions(nextOptions);
      const current = form.getFieldValue('account_association');
      if (current && !nextOptions.some((item) => item.id === current)) {
        form.setFieldValue('account_association', null);
      }
    } finally {
      setRefreshingAssociations(false);
    }
  };

  const openAssociationManager = () => {
    const params = new URLSearchParams({ tab: 'account_association' });
    const selected = form.getFieldValue('account_association');
    const selectedOption = associationOptions.find((item) => item.id === selected);
    if (selectedOption?.integration_instance_id) {
      params.set('instanceId', String(selectedOption.integration_instance_id));
    } else {
      const provider = GROUP_BOT_PROVIDER[subType];
      if (provider) {
        params.set('provider', provider);
      }
    }
    window.open(`/system-manager/user/user-sync?${params.toString()}`, '_blank', 'noopener,noreferrer');
  };

  const handleOk = async () => {
    try {
      setConfirmLoading(true);
      if (isPackChannel && !packManifest) {
        message.error(t('system.channel.settings.packNotLoaded'));
        return;
      }
      const values = await form.validateFields();
      const payload = buildChannelPayload(values);

      if (type === 'add') {
        await addChannel(payload);
      } else if (type === 'edit' && channelId) {
        await updateChannel({ id: channelId, ...payload });
      }
      message.success(t('common.saveSuccess'));
      onSuccess();
      onClose();
    } catch (error: any) {
      if (error.errorFields && error.errorFields.length) {
        const firstFieldErrorMessage = error.errorFields[0].errors[0];
        message.error(firstFieldErrorMessage || t('common.valFailed'));
      } else {
        message.error(t('common.saveFailed'));
      }
    } finally {
      setConfirmLoading(false);
    }
  };

  const buildChannelPayload = (values: Record<string, any>, options?: { preserveEncryptedFields?: boolean }) => {
    const {
      name, description, team, tag, account_association: accountAssociation,
      smtp_pwd, webhook_url, sign_secret,
      request_method, headers, body_template,
      ...config
    } = values;

    delete config.sub_type;
    const finalConfig: Record<string, unknown> = channelType === 'nats' && natsExtension
      ? natsExtension.normalizeConfig(config)
      : { ...config };

    const preserveEncryptedFields = options?.preserveEncryptedFields ?? false;

    if (smtp_pwd !== undefined && (preserveEncryptedFields || smtp_pwd !== originalSmtpPwd)) {
      finalConfig.smtp_pwd = smtp_pwd;
    }
    if (webhook_url !== undefined && (preserveEncryptedFields || webhook_url !== originalWebhookUrl)) {
      finalConfig.webhook_url = webhook_url;
    }
    if (sign_secret !== undefined && (preserveEncryptedFields || sign_secret !== originalSignSecret)) {
      finalConfig.sign_secret = sign_secret;
    }
    if (request_method !== undefined) {
      finalConfig.request_method = request_method;
    }
    if (headers !== undefined) {
      finalConfig.headers = headers;
    }
    if (body_template !== undefined) {
      finalConfig.body_template = body_template;
    }
    delete finalConfig.test_title;
    delete finalConfig.test_content;
    if (isCloudChannel) {
      const provider = finalConfig.provider === 'aliyun' ? 'aliyun' : 'tencent';
      const keep = new Set(['provider', 'parameters', provider === 'tencent' ? 'secret_id' : 'access_key_id', provider === 'tencent' ? 'secret_key' : 'access_key_secret']);
      if (provider === 'tencent') {
        keep.add('sdk_app_id');
        keep.add('template_id');
      } else {
        keep.add('template_code');
      }
      if (channelType === 'sms') keep.add('sign_name');
      if (channelType === 'voice' && provider === 'aliyun') keep.add('called_show_number');
      Object.keys(finalConfig).forEach((key) => {
        if (!keep.has(key)) delete finalConfig[key];
      });
      if (Array.isArray(finalConfig.parameters)) {
        finalConfig.parameters = finalConfig.parameters.map((item) => ({
          name: provider === 'aliyun' ? String(item?.name || '').trim() : '',
          test_value: String(item?.test_value || '').trim(),
        }));
      }
    }
    if (isPackChannel && packManifest) {
      const keep = new Set(packManifest.instance_template.map((field) => field.key));
      if (packManifest.delivery === 'template') {
        keep.add('parameters');
      }
      Object.keys(finalConfig).forEach((key) => {
        if (!keep.has(key)) delete finalConfig[key];
      });
      if (packManifest.delivery === 'template' && Array.isArray(finalConfig.parameters)) {
        const named = packManifest.parameter_mode === 'named';
        finalConfig.parameters = finalConfig.parameters.map((item) => ({
          name: named ? String(item?.name || '').trim() : '',
          test_value: String(item?.test_value || '').trim(),
        }));
      }
    }

    const webhookType = (values.sub_type || subType) as ChannelType;
    return {
      channel_type: isWebhookChannel ? webhookType : channelType,
      name,
      description,
      team,
      tag: Array.isArray(tag) ? tag : [],
      account_association: GROUP_BOT_PROVIDER[isWebhookChannel ? webhookType : channelType]
        ? (accountAssociation ?? null)
        : null,
      config: finalConfig,
    };
  };

  const handleTest = async () => {
    try {
      setTestLoading(true);
      if (isCloudChannel || isPackChannel) {
        if (type !== 'edit' || !channelId) {
          message.warning(t('system.channel.settings.cloudTestSaveFirst'));
          return;
        }
        let templateParams: Record<string, string> | string[] | undefined;
        if (isCloudChannel && savedCloudParameters.length > 0) {
          const formRows = Array.isArray(watchedParameters) ? watchedParameters : [];
          const formNames = formRows.map((item: { name?: string }) => String(item?.name || '').trim());
          const savedNames = savedCloudParameters.map((item: { name?: string }) => String(item?.name || '').trim());
          const formTestValues = formRows.map((item: { test_value?: string }) => String(item?.test_value || '').trim());
          if (formNames.length !== savedNames.length || formNames.some((name, index) => name !== savedNames[index])) {
            message.warning(t('system.channel.settings.cloudTestSaveFirst'));
            return;
          }
          if (formTestValues.length !== savedCloudParameters.length || formTestValues.some((item) => !item)) {
            message.warning(t('system.channel.settings.cloudTestParamsRequired'));
            return;
          }
          templateParams = savedCloudProvider === 'aliyun'
            ? Object.fromEntries(savedNames.map((name, index) => [name, formTestValues[index]]))
            : formTestValues;
        }
        await testChannel({
          channel_id: channelId,
          channel_type: channelType,
          ...(templateParams === undefined ? {} : { template_params: templateParams }),
        });
        message.success(t('system.channel.settings.testSuccess'));
        return;
      }
      const values = await form.validateFields();
      const payload = buildChannelPayload(values, { preserveEncryptedFields: true });
      if (
        channelType === 'nats'
        && natsExtension?.usesEnterpriseTestEndpoint(payload.config as Record<string, unknown>)
      ) {
        await natsExtension.testChannel(payload);
      } else {
        await testChannel(payload);
      }
      message.success(t('system.channel.settings.testSuccess'));
    } catch {
      // Form validation renders next to fields; request failures are shown by the global interceptor.
    } finally {
      setTestLoading(false);
    }
  };

  const handleCancel = () => {
    onClose();
  };

  const getFieldType = (key: string): string => {
    if (['smtp_usessl', 'smtp_usetls', 'smtp_auth_enabled', 'supports_notify_person'].includes(key)) {
      return 'switch';
    }
    if (['smtp_pwd', 'webhook_url', 'sign_secret'].includes(key)) {
      return 'editablePwd';
    }
    if (key === 'timeout') {
      return 'inputNumber';
    }
    if (key === 'request_method') {
      return 'select';
    }
    if (['body_template', 'headers'].includes(key)) {
      return 'textarea';
    }
    return 'input';
  };

  const formFields = React.useMemo(() => {
    if (!channelData.config) return [];

    const basicFields: any[] = [
      {
        name: 'name',
        type: 'input',
        label: t('common.name'),
        placeholder: `${t('common.inputMsg')}${t('common.name')}`,
        rules: [{ required: true, message: `${t('common.inputMsg')}${t('common.name')}` }],
      },
      {
        name: 'description',
        type: 'textarea',
        label: t('system.channel.settings.description'),
        placeholder: `${t('common.inputMsg')}${t('system.channel.settings.description')}`,
        rows: 4,
        rules: [{ required: true, message: `${t('common.inputMsg')}${t('system.channel.settings.description')}` }],
      },
      {
        name: 'team',
        type: 'groupTreeSelect',
        label: t('common.organization'),
        placeholder: `${t('common.selectMsg')}${t('common.organization')}`,
        rules: [{ required: true, message: `${t('common.selectMsg')}${t('common.organization')}` }],
      },
      {
        name: 'tag',
        type: 'notificationTag',
        label: t('system.channel.settings.tag'),
        component: (
          <NotificationTagSelect
            options={tagOptions}
            placeholder={`${t('common.selectMsg')}${t('system.channel.settings.tag')}`}
          />
        ),
      },
    ];

    if (isWebhookChannel) {
      basicFields.push({
        name: 'sub_type',
        type: 'select',
        label: t('system.channel.settings.sub_type'),
        placeholder: `${t('common.selectMsg')}${t('system.channel.settings.sub_type')}`,
        rules: [{ required: true, message: `${t('common.selectMsg')}${t('system.channel.settings.sub_type')}` }],
        options: [
          { value: 'enterprise_wechat_bot', label: t('system.channel.settings.subTypeEnterpriseWechat') },
          { value: 'feishu_bot', label: t('system.channel.settings.subTypeFeishu') },
          { value: 'dingtalk_bot', label: t('system.channel.settings.subTypeDingtalk') },
          { value: 'teams_bot', label: t('system.channel.settings.subTypeTeams') },
          { value: 'custom_webhook', label: t('system.channel.settings.subTypeCustom') },
        ],
      });
    }

    if (isWebhookChannel && GROUP_BOT_PROVIDER[subType]) {
      basicFields.push({
        name: 'account_association',
        type: 'accountAssociation',
        label: t('system.channel.settings.accountAssociation', '账号关联'),
        tooltip: t(
          'system.channel.settings.accountAssociationTooltip',
          '发送时按该账号关联的匹配规则，以平台账号字段确定被提及用户的 IM 账号。',
        ),
        component: (
          <AccountAssociationField
            options={associationOptions}
            loading={refreshingAssociations}
            onRefresh={refreshAssociationOptions}
            onManage={openAssociationManager}
            placeholder={t('system.channel.settings.accountAssociationPlaceholder', '选择账号关联')}
            manageLabel={t('system.channel.settings.manageAccountAssociation', '管理账号关联')}
          />
        ),
      });
    }

    const smtpAuthEnabled = watchedSmtpAuthEnabled !== false;
    const configSource = channelType === 'email'
      ? ensureEmailConfig(channelData.config)
      : channelData.config;
    const configFields = Object.keys(configSource)
      .filter((key) => {
        if (channelType === 'nats') {
          const visibleKeys = natsExtension?.getVisibleConfigKeys(watchedNatsMode);
          return visibleKeys ? visibleKeys.includes(key) : !['nats_mode', 'subject_key'].includes(key);
        }
        return smtpAuthEnabled || !['smtp_user', 'smtp_pwd'].includes(key);
      })
      .map((key) => {
        const nonRequiredKeys = ['smtp_usessl', 'smtp_usetls', 'smtp_auth_enabled', 'sign_secret', 'headers', 'supports_notify_person'];
        const fieldDef: Record<string, unknown> = {
          name: key,
          type: getFieldType(key),
          label: t(`system.channel.settings.${key}`),
          placeholder: `${t('common.inputMsg')}${t(`system.channel.settings.${key}`)}`,
          initialValue: ['smtp_usessl', 'smtp_usetls'].includes(key)
            ? false
            : key === 'smtp_auth_enabled'
              ? true
              : undefined,
          rules: [{ required: !nonRequiredKeys.includes(key), message: `${t('common.inputMsg')}${t(`system.channel.settings.${key}`)}` }],
        };

        if (key === 'request_method') {
          fieldDef.options = [
            { value: 'POST', label: 'POST' },
            { value: 'GET', label: 'GET' },
          ];
        }

        if (channelType === 'nats') {
          Object.assign(fieldDef, natsExtension?.getFieldDefinition(key));
        }

        if (key === 'body_template') {
          fieldDef.rows = 4;
          fieldDef.placeholder = t('system.channel.settings.bodyTemplateHint');
        }

        if (key === 'headers') {
          fieldDef.rows = 4;
        }

        return fieldDef;
      });

    const provider = watchedProvider === 'aliyun' ? 'aliyun' : 'tencent';
    const cloudFields = isCloudChannel ? [
      {
        name: 'provider',
        type: 'select',
        label: t('system.channel.settings.provider'),
        rules: [{ required: true, message: t('system.channel.settings.providerRequired') }],
        options: [
          { value: 'tencent', label: t('system.channel.settings.providerTencent') },
          { value: 'aliyun', label: t('system.channel.settings.providerAliyun') },
        ],
      },
      {
        name: provider === 'tencent' ? 'secret_id' : 'access_key_id',
        type: 'input',
        label: t(provider === 'tencent' ? 'system.channel.settings.secret_id' : 'system.channel.settings.access_key_id'),
        rules: [{ required: true, message: t('common.inputMsg') }],
      },
      {
        name: provider === 'tencent' ? 'secret_key' : 'access_key_secret',
        type: 'editablePwd',
        label: t(provider === 'tencent' ? 'system.channel.settings.secret_key' : 'system.channel.settings.access_key_secret'),
        rules: [{ required: type === 'add', message: t('common.inputMsg') }],
      },
      ...(provider === 'tencent' ? [{
        name: 'sdk_app_id',
        type: 'input',
        label: t('system.channel.settings.sdk_app_id'),
        rules: [{ required: true, message: t('common.inputMsg') }],
      }] : []),
      ...(channelType === 'sms' ? [{
        name: 'sign_name',
        type: 'input',
        label: t('system.channel.settings.sign_name'),
        rules: [{ required: true, message: t('common.inputMsg') }],
      }] : []),
      {
        name: provider === 'tencent' ? 'template_id' : 'template_code',
        type: 'input',
        label: t(provider === 'tencent' ? 'system.channel.settings.template_id' : 'system.channel.settings.template_code'),
        rules: [{ required: true, message: t('common.inputMsg') }],
      },
      ...(channelType === 'voice' && provider === 'aliyun' ? [{
        name: 'called_show_number',
        type: 'input',
        label: t('system.channel.settings.called_show_number'),
        rules: [{ required: false }],
      }] : []),
      {
        name: 'parameters',
        type: 'cloudParameters',
        label: t('system.channel.settings.parameters'),
        component: (
          <CloudParameterList
            declareOnly
            showName={provider === 'aliyun'}
          />
        ),
      },
    ] : [];

    const packFields = isPackChannel && packManifest ? [
      ...packManifest.instance_template.map((field) => ({
        name: field.key,
        type: packControlType(field),
        label: field.label || field.key,
        placeholder: field.placeholder || '',
        options: field.options,
        rules: [{
          required: field.required && (type === 'add' || !field.secret),
          message: t('common.inputMsg'),
        }],
      })),
      ...(packManifest.delivery === 'template' ? [{
        name: 'parameters',
        type: 'cloudParameters',
        label: t('system.channel.settings.parameters'),
        component: (
          <CloudParameterList
            declareOnly
            showName={packManifest.parameter_mode === 'named'}
          />
        ),
      }] : []),
    ] : [];

    if (isPackChannel) {
      return [...basicFields, ...packFields];
    }
    return [...basicFields, ...(isCloudChannel ? cloudFields : configFields)];
  }, [
    channelData.config,
    t,
    isWebhookChannel,
    watchedSmtpAuthEnabled,
    channelType,
    watchedNatsMode,
    natsExtension,
    tagOptions,
    subType,
    isCloudChannel,
    isPackChannel,
    packManifest,
    watchedProvider,
    type,
    associationOptions,
    refreshingAssociations,
  ]);

  return (
    <OperateModal
      title={type === 'add' ? t('system.channel.settings.addChannel') : t('system.channel.settings.editChannel')}
      visible={visible}
      onCancel={handleCancel}
      footer={[
        <Button key="cancel" onClick={handleCancel}>
          {t('common.cancel')}
        </Button>,
        <Button key="test" onClick={handleTest} loading={testLoading}>
          {t('system.channel.settings.test')}
        </Button>,
        <Button key="ok" type="primary" onClick={handleOk} loading={confirmLoading}>
          {t('common.confirm')}
        </Button>,
      ]}
    >
      <Spin spinning={loading}>
        <DynamicForm
          form={form}
          fields={formFields}
        />
        {isCloudChannel && formParameterCount > 0 ? (
          <p className="mb-0 text-(--color-text-3)">{t('system.channel.settings.cloudTestParamsHint')}</p>
        ) : null}
      </Spin>
    </OperateModal>
  );
};

export default ChannelModal;
