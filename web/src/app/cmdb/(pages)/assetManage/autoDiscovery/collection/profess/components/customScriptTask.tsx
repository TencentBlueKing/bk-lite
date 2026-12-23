'use client';

import React, { useEffect } from 'react';
import { Alert } from 'antd';
import { restoreRangeOrAssets, restoreTaskFields } from '../hooks/taskTargets';
import CollectionTaskForm, { CredentialPoolField, type CollectionTaskProps, useCollectionTask } from './collectionTaskForm';
import { useTranslation } from '@/utils/i18n';
import {
  HOST_FORM_INITIAL_VALUES,
  PASSWORD_PLACEHOLDER,
} from '@/app/cmdb/constants/professCollection';
import { buildCredentialPool, normalizeCredentialPool, sshCredential } from '../hooks/formatTaskValues';
import useAssetManageStore from '@/app/cmdb/store/useAssetManage';
import { buildPCCredentialHelp, resolveCredentialHelp } from './credentialHelp';
import styles from '../index.module.scss';

const CustomScriptTask: React.FC<CollectionTaskProps> = (props) => {
  const { modelItem, editId } = props;
  const { t } = useTranslation();
  const { copyTaskData, setCopyTaskData } = useAssetManageStore();
  const { model_id: modelId } = modelItem;
  const windows = modelItem.os_type === 'windows';
  const credentialShape = windows ? 'winrm' : 'ssh';
  const defaultPort = windows ? 5986 : 22;

  const task = useCollectionTask(props, {
    initialValues: HOST_FORM_INITIAL_VALUES,
    formatValues: (values, baseData) => {
      const collectType = baseRef.current?.collectionType;
      const ipRange = values.ipRange?.length ? values.ipRange : undefined;
      const selectedData = baseRef.current?.selectedData || [];
      const instanceData = collectType === 'ip'
        ? { ip_range: (ipRange || []).join('-'), instances: [] }
        : {
          ip_range: '',
          instances: selectedData.map((item) => ({
            inst_uuid: item.inst_uuid,
            ip_addr: item.ip_addr,
          })),
        };
      const first = (values.credentialPool || [])[0] || {};
      return {
        ...baseData,
        ...instanceData,
        credential: buildCredentialPool(values.credentialPool, sshCredential),
        params: {
          ...baseData.params,
          os_type: modelItem.os_type,
          ...(windows ? {
            winrm_scheme: first.scheme || 'https',
            winrm_transport: 'ntlm',
            winrm_cert_validation: Boolean(first.certValidation),
          } : {}),
        },
      };
    },
  });
  const { form, fetchTaskDetail, baseRef } = task;

  const buildFormValues = (values: any, isCopy: boolean, ipRange?: string[]) => ({
    credentialPool: normalizeCredentialPool(values.credential).map((item) => ({
      ...item,
      ...(windows ? {
        scheme: values.params?.winrm_scheme || 'https',
        transport: 'ntlm',
        certValidation: Boolean(values.params?.winrm_cert_validation),
      } : {}),
      password: isCopy ? '' : PASSWORD_PLACEHOLDER,
    })),
    ipRange,
    ...restoreTaskFields(values, isCopy),
    ip_precheck: Boolean(values.params?.ip_precheck),
  });

  useEffect(() => {
    const initForm = async () => {
      if (copyTaskData || editId) {
        const values = copyTaskData || await fetchTaskDetail(editId!);
        const ipRange = restoreRangeOrAssets(baseRef.current, values);
        form.setFieldsValue(buildFormValues(values, Boolean(copyTaskData), ipRange));
        if (copyTaskData) setCopyTaskData(null);
      } else {
        form.setFieldsValue({
          ...HOST_FORM_INITIAL_VALUES,
          credentialPool: [windows
            ? { port: defaultPort, scheme: 'https', transport: 'ntlm', certValidation: false }
            : { port: defaultPort }],
        });
      }
    };
    initForm();
  }, [modelId, copyTaskData, editId]);

  return (
    <CollectionTaskForm
      task={task}
      instPlaceholder={t('Collection.chooseHost')}
    >
      <Alert
        type="info"
        showIcon
        className={`${styles.formFieldHint} mb-4`}
        message={t('Collection.hostCredentialOptionalTip')}
      />
      <CredentialPoolField
        task={task}
        vaultCategory="host"
        vaultTypeKeys={[windows ? 'winrm' : 'ssh']}
        credentialShape={credentialShape}
        credentialHelp={windows
          ? buildPCCredentialHelp('windows', t)
          : resolveCredentialHelp({ model_id: 'host', type: 'job', credential_protocol: 'ssh' }, t)}
      />
    </CollectionTaskForm>
  );
};

export default CustomScriptTask;
