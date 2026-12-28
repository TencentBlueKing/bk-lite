'use client';

import React, { forwardRef } from 'react';
import { Input, message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useSkillApi } from '@/app/opspilot/api/skill';
import {
  accountChoicePatch,
  incompleteVaultSlot,
} from '@/app/opspilot/utils/toolCredentialSlots';
import { ConnectionAccountFields } from './toolCredentialPicker';
import { InstanceEditor, type EditorProps, type EditorHandle } from './tool-editor/InstanceEditor';
import { serializeInstances } from '@/app/opspilot/utils/toolConnections/instances';
import { jenkins } from '@/app/opspilot/utils/toolConnections/services';

export type JenkinsInstanceFormValue = ReturnType<typeof jenkins.create>;
export type JenkinsTestStatus = JenkinsInstanceFormValue['testStatus'];
export const parseJenkinsToolConfig = jenkins.parse;
export type JenkinsToolEditorHandle = EditorHandle;

const JenkinsToolEditor = forwardRef<EditorHandle, EditorProps>(({ initialKwargs, onSave }, ref) => {
  const { t } = useTranslation();
  const { testJenkinsConnection } = useSkillApi();

  const submit = (instances: JenkinsInstanceFormValue[]) => {
    if (instances.some((inst) => !inst.jenkins_url.trim())) { message.error(t('tool.jenkins.urlRequired')); return false; }
    if (instances.some((inst) => incompleteVaultSlot('jenkins', inst))) {
      message.error(t('tool.credential.required', '请选择凭据'));
      return false;
    }
    const trimmed = instances.map((inst) => ({ ...inst, name: inst.name.trim(), jenkins_url: inst.jenkins_url.trim() }));
    onSave(serializeInstances('jenkins', trimmed));
    return true;
  };

  return (
    <InstanceEditor<JenkinsInstanceFormValue>
      editorRef={ref}
      tool="jenkins"
      prefix={jenkins.prefix}
      read={() => parseJenkinsToolConfig(initialKwargs)}
      create={jenkins.create}
      describe={(row) => row.jenkins_url}
      submit={submit}
      test={testJenkinsConnection}
    >
      {({ row, change, patch, locked, report }) => (
        <>
          <div>
            <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.jenkins.url')}</div>
            <Input disabled={locked} value={row.jenkins_url} onChange={(e) => change('jenkins_url', e.target.value)} placeholder={t('tool.jenkins.urlPlaceholder')} />
          </div>
          <ConnectionAccountFields
            tool="jenkins"
            source={row.credential_source}
            credentialId={row.credential_id}
            credentialName={row.credential_name}
            onChoice={(choice) => patch(accountChoicePatch('jenkins', choice))}
            onUnavailable={(value) => report('account', value)}
          >
            <div className="grid grid-cols-2 gap-4">
              <div>
                <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.jenkins.username')}</div>
                <Input value={row.jenkins_username} onChange={(e) => change('jenkins_username', e.target.value)} placeholder={t('tool.jenkins.usernamePlaceholder')} />
              </div>
              <div>
                <div className="mb-1 text-sm text-[var(--color-text-2)]">{t('tool.jenkins.password')}</div>
                <Input.Password value={row.jenkins_password} onChange={(e) => change('jenkins_password', e.target.value)} placeholder={t('tool.jenkins.passwordPlaceholder')} />
              </div>
            </div>
          </ConnectionAccountFields>
        </>
      )}
    </InstanceEditor>
  );
});

JenkinsToolEditor.displayName = 'JenkinsToolEditor';
export default JenkinsToolEditor;
