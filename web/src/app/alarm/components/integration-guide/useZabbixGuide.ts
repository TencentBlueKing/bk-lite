import { useMemo } from 'react';
import type { useTranslation } from '@/utils/i18n';
import type {
  AlertSourceIntegrationGuide,
  IntegrationGuideFieldMappingItem,
  IntegrationGuideParameterMappingItem,
  IntegrationGuideStepItem,
  IntegrationGuideTroubleshootingItem,
  IntegrationGuideVerificationCheck,
} from '@/app/alarm/types/integration-guide';

const zabbixParameterDefaults = {
  URL: 'guide.webhook_url',
  SECRET: 'guide.headers.SECRET',
  SOURCE_ID: 'guide.source_id',
  Subject: '{ALERT.SUBJECT}',
  Message: '{ALERT.MESSAGE}',
  Severity: '{EVENT.NSEVERITY}',
  TriggerName: '{TRIGGER.NAME}',
  ProblemId: '{EVENT.ID}',
  EventId: '{EVENT.ID}',
  RecoveryEventId: '{EVENT.RECOVERY.ID}',
  TriggerId: '{TRIGGER.ID}',
  HostId: '{HOST.ID}',
  HostName: '{HOST.NAME}',
  EventValue: '{EVENT.VALUE}',
  ResourceType: 'host',
} as const;

const zabbixParameterAliases: Record<string, keyof typeof zabbixParameterDefaults> = {
  webhook_url: 'URL',
  url: 'URL',
  secret: 'SECRET',
  source_id: 'SOURCE_ID',
};

interface ZabbixParameterRow {
  key: string;
  name: string;
  value: string;
  displayValue: string;
  description?: string;
  required?: boolean;
  copyable?: boolean;
}

const normalizeLegacyStepItem = (item: string | IntegrationGuideStepItem, index: number) => {
  if (typeof item === 'string') {
    return {
      key: `${index}-${item}`,
      title: item,
      description: '',
      content: '',
    };
  }

  return {
    key: `${index}-${item.title || item.description || item.content || 'item'}`,
    title: item.title || '',
    description: item.description || '',
    content: item.content || '',
  };
};

const normalizeTroubleshootingItem = (
  item: IntegrationGuideTroubleshootingItem | string | IntegrationGuideStepItem,
  index: number,
) => {
  if (typeof item === 'string') {
    return {
      key: `${index}-${item}`,
      symptom: item,
      causes: [],
      resolutions: [],
    };
  }

  if ('title' in item || 'description' in item || 'content' in item) {
    return {
      key: `${index}-${item.title || item.description || item.content || 'item'}`,
      symptom: item.title || item.description || '',
      causes: item.content ? [item.content] : [],
      resolutions: [],
    };
  }

  const troubleshootingItem = item as IntegrationGuideTroubleshootingItem;

  return {
    key: `${index}-${troubleshootingItem.symptom || troubleshootingItem.cause || troubleshootingItem.action || 'issue'}`,
    symptom: troubleshootingItem.symptom || '',
    causes: troubleshootingItem.possible_causes?.length
      ? troubleshootingItem.possible_causes
      : troubleshootingItem.cause
        ? [troubleshootingItem.cause]
        : [],
    resolutions: troubleshootingItem.resolutions?.length
      ? troubleshootingItem.resolutions
      : troubleshootingItem.action
        ? [troubleshootingItem.action]
        : [],
  };
};

export function useZabbixGuide(
  guide: AlertSourceIntegrationGuide | undefined,
  selectedTeamSecret: string | undefined,
  t: ReturnType<typeof useTranslation>['t'],
) {
  const sourceSecret = guide?.headers?.SECRET ? String(guide.headers.SECRET) : '';
  const effectiveSecret = selectedTeamSecret || '';
  const secretMasked = effectiveSecret ? '******************' : '';
  const secretPlaceholder = '<' + t('integration.selectTeamPlaceholder') + '>';
  const applyTeamSecret = (raw?: string) => {
    if (!raw) return raw || '';
    if (!effectiveSecret || !sourceSecret) return raw;
    return raw.split(sourceSecret).join(effectiveSecret);
  };

  const sourceWebhookUrl = guide?.webhook_url ? String(guide.webhook_url) : '';
  const browserOrigin = typeof window !== 'undefined' ? window.location.origin : '';
  const applyBrowserOrigin = (rawUrl?: string): string => {
    if (!rawUrl) return '';
    if (!browserOrigin) return rawUrl;
    try {
      const u = new URL(rawUrl);
      return `${browserOrigin}${u.pathname}${u.search}${u.hash}`;
    } catch {
      return rawUrl;
    }
  };
  const effectiveWebhookUrl = applyBrowserOrigin(sourceWebhookUrl);
  const applyEffectiveWebhookUrl = (raw?: string) => {
    if (!raw) return raw || '';
    if (!sourceWebhookUrl || !effectiveWebhookUrl) return raw;
    return raw.split(sourceWebhookUrl).join(effectiveWebhookUrl);
  };

  const setupSteps = useMemo(() => {
    if (guide?.setup_steps?.length) {
      return guide.setup_steps.map((step, index) => ({
        key: `${index}-${step.title || 'step'}`,
        title: step.title || t('integration.zabbixUnnamedStep'),
        items: step.items || [],
      }));
    }

    return (guide?.steps || []).map((item, index) => {
      const normalized = normalizeLegacyStepItem(item, index);
      return {
        key: normalized.key,
        title: normalized.title || t('integration.zabbixUnnamedStep'),
        items: [normalized.description, normalized.content].filter(Boolean),
      };
    });
  }, [guide?.setup_steps, guide?.steps, t]);

  const parameterGuidance = useMemo(() => {
    if (guide?.parameter_guidance?.length) {
      return guide.parameter_guidance;
    }

    if (guide?.parameter_mapping?.length) {
      return guide.parameter_mapping;
    }

    return (guide?.media_type_parameters || []).map<IntegrationGuideParameterMappingItem>((parameter) => ({
      parameter,
    }));
  }, [guide?.media_type_parameters, guide?.parameter_guidance, guide?.parameter_mapping]);

  const parameterRows = useMemo<ZabbixParameterRow[]>(() => {
    const guidanceMap = new Map<string, IntegrationGuideParameterMappingItem>();

    parameterGuidance.forEach((item) => {
      const rawName = item.name || item.parameter || item.field || '';
      const normalizedName = zabbixParameterAliases[rawName] || rawName;

      if (!normalizedName || !(normalizedName in zabbixParameterDefaults)) {
        return;
      }

      guidanceMap.set(normalizedName, item);
    });

    return Object.entries(zabbixParameterDefaults).map(([name, fallbackValue]) => {
      const guidance = guidanceMap.get(name);
      let value = guidance?.value?.trim();

      if (!value) {
        if (name === 'URL') {
          value = effectiveWebhookUrl;
        } else if (name === 'SECRET') {
          value = effectiveSecret;
        } else if (name === 'SOURCE_ID') {
          value = guide?.source_id || '';
        } else {
          value = fallbackValue;
        }
      } else if (name === 'SECRET' && effectiveSecret && sourceSecret && value.includes(sourceSecret)) {
        value = value.split(sourceSecret).join(effectiveSecret);
      } else if (name === 'URL' && sourceWebhookUrl && value.includes(sourceWebhookUrl)) {
        value = value.split(sourceWebhookUrl).join(effectiveWebhookUrl);
      }

      const isSecretRow = name === 'SECRET';
      const displayValue = isSecretRow
        ? (effectiveSecret ? '******************' : secretPlaceholder)
        : value;

      return {
        key: name,
        name,
        value,
        displayValue,
        description: guidance?.description,
        required: guidance?.required,
        copyable: isSecretRow ? Boolean(effectiveSecret) : Boolean(value),
      };
    });
  }, [guide?.headers, guide?.source_id, guide?.webhook_url, parameterGuidance, effectiveSecret, sourceSecret, secretPlaceholder, effectiveWebhookUrl, sourceWebhookUrl]);

  const fieldMappings = useMemo(() => {
    if (guide?.field_mappings?.length) {
      return guide.field_mappings;
    }

    return (guide?.parameter_mapping || []).map<IntegrationGuideFieldMappingItem>((item) => ({
      bk_lite_field: item.target_field || item.field,
      upstream_source: item.parameter || item.name || item.value,
    }));
  }, [guide?.field_mappings, guide?.parameter_mapping]);

  const troubleshootingItems = useMemo(
    () => (guide?.troubleshooting || []).map(normalizeTroubleshootingItem),
    [guide?.troubleshooting]
  );

  const verificationCards = useMemo(() => {
    if (Array.isArray(guide?.verification)) {
      return guide.verification.map((item, index) => {
        const normalized = normalizeLegacyStepItem(item, index);
        return {
          key: normalized.key,
          title: normalized.title || t('integration.zabbixCheckItem'),
          check: {
            summary: normalized.description,
            steps: normalized.content ? [normalized.content] : [],
          } as IntegrationGuideVerificationCheck,
        };
      });
    }

    const verification = guide?.verification;
    return [
      {
        key: 'curl-check',
        title: verification?.curl_check?.title || t('integration.zabbixCurlCheck'),
        check: verification?.curl_check,
      },
      {
        key: 'problem-check',
        title: verification?.problem_check?.title || t('integration.zabbixProblemCheck'),
        check: verification?.problem_check,
      },
      {
        key: 'recovery-check',
        title: verification?.recovery_check?.title || t('integration.zabbixRecoveryCheck'),
        check: verification?.recovery_check,
      },
    ].filter((item) => item.check);
  }, [guide?.verification, t]);

  const descriptionItems = [
    {
      key: 'webhook-url',
      label: t('integration.zabbixWebhookUrl'),
      value: effectiveWebhookUrl,
      display: effectiveWebhookUrl,
      copyable: true,
      masked: false,
    },
    {
      key: 'source-id',
      label: t('integration.zabbixSourceId'),
      value: guide?.source_id ? String(guide.source_id) : '',
      display: guide?.source_id ? String(guide.source_id) : '',
      copyable: true,
      masked: false,
    },
    {
      key: 'secret-header',
      label: t('integration.zabbixSecretHeader'),
      value: effectiveSecret,
      display: effectiveSecret ? secretMasked : secretPlaceholder,
      copyable: !!effectiveSecret,
      masked: true,
    },
  ].filter((item) => item.masked || item.value);

  return {
    setupSteps,
    descriptionItems,
    parameterRows,
    fieldMappings,
    troubleshootingItems,
    verificationCards,
    canCopyScript: Boolean(effectiveSecret),
    script: applyEffectiveWebhookUrl(applyTeamSecret(guide?.script_template)),
  };
}
