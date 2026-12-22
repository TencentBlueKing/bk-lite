'use client';

import React, { forwardRef } from 'react';
import { Input, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { ToolVariable } from '@/app/opspilot/types/tool';
import { useSkillApi } from '@/app/opspilot/api/skill';
import {
  accountChoicePatch,
  incompleteVaultSlot,
  sealConnectionRecord,
} from '@/app/opspilot/utils/toolCredentialSlots';
import { ConnectionAccountFields } from './toolCredentialPicker';
import { InstanceEditor, type EditorProps, type EditorHandle } from './tool-editor/InstanceEditor';
import { kubernetes } from '@/app/opspilot/utils/toolConnections/services';

export type KubernetesInstanceFormValue = ReturnType<typeof kubernetes.create>;
export type KubernetesTestStatus = KubernetesInstanceFormValue['testStatus'];
export const parseKubernetesToolConfig = kubernetes.parse;

const serializeKubernetesToolConfig = (instances: KubernetesInstanceFormValue[]): ToolVariable[] => {
  const normalized = instances.map((inst) => sealConnectionRecord('kubernetes', inst));
  return [{ key: 'kubernetes_instances', value: JSON.stringify(normalized) }];
};
export type KubernetesToolEditorHandle = EditorHandle;

const KubernetesToolEditor = forwardRef<EditorHandle, EditorProps>(({ initialKwargs, onSave }, ref) => {
  const { t } = useTranslation();
  const { testKubernetesConnection } = useSkillApi();

  const getKubeconfigPreview = (instance: KubernetesInstanceFormValue) => {
    if (instance.credential_source === 'vault') {
      return instance.credential_name.trim() || t('tool.credential.boundName', '已绑定凭据');
    }
    const data = instance.kubeconfig_data;
    if (!data) return t('tool.kubernetes.noKubeconfigData');
    const firstLine = data.split('\n')[0].trim();
    return firstLine || t('tool.kubernetes.noKubeconfigData');
  };

  const submit = (instances: KubernetesInstanceFormValue[]) => {
    if (instances.some((inst) => incompleteVaultSlot('kubernetes', inst))) {
      message.error(t('tool.credential.required', '请选择凭据'));
      return false;
    }
    if (instances.some((inst) => inst.credential_source !== 'vault' && !inst.kubeconfig_data.trim())) {
      message.error(t('tool.kubernetes.kubeconfigDataRequired'));
      return false;
    }
    const trimmed = instances.map((inst) => ({ ...inst, name: inst.name.trim(), kubeconfig_data: inst.kubeconfig_data.trim() }));
    onSave(serializeKubernetesToolConfig(trimmed));
    return true;
  };

  return (
    <InstanceEditor<KubernetesInstanceFormValue>
      editorRef={ref}
      tool="kubernetes"
      prefix={kubernetes.prefix}
      read={() => parseKubernetesToolConfig(initialKwargs)}
      create={kubernetes.create}
      describe={getKubeconfigPreview}
      submit={submit}
      test={testKubernetesConnection}
    >
      {({ row, change, patch }) => (
        <>
          <ConnectionAccountFields
            tool="kubernetes"
            source={row.credential_source}
            credentialId={row.credential_id}
            credentialName={row.credential_name}
            onChoice={(choice) => patch(accountChoicePatch('kubernetes', choice))}
          >
            <div>
              <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.kubernetes.kubeconfigData')}</div>
              <Input.TextArea value={row.kubeconfig_data} onChange={(e) => change('kubeconfig_data', e.target.value)}
                placeholder={t('tool.kubernetes.kubeconfigDataPlaceholder')} rows={12} style={{ fontFamily: 'monospace', fontSize: '12px' }} />
            </div>
          </ConnectionAccountFields>
        </>
      )}
    </InstanceEditor>
  );
});

KubernetesToolEditor.displayName = 'KubernetesToolEditor';
export default KubernetesToolEditor;
