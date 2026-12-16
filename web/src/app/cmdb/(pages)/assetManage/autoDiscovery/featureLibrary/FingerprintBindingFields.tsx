'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Form, Input, Select } from 'antd';
import { useModelApi } from '@/app/cmdb/api/model';
import { useTranslation } from '@/utils/i18n';
import { isBuiltinFingerprintModel } from './fingerprintModels';

interface AttrRow {
  attr_id?: string;
  attr_name?: string;
  id?: string;
  name?: string;
}

const normalizeAttrs = (payload: unknown) => {
  const list = Array.isArray(payload)
    ? payload
    : (payload as { items?: AttrRow[]; attrs?: AttrRow[] })?.items
      || (payload as { attrs?: AttrRow[] })?.attrs
      || [];
  return list
    .map((item) => ({
      value: String(item.attr_id || item.id || '').trim(),
      label: String(item.attr_name || item.name || item.attr_id || item.id || ''),
    }))
    .filter((item) => item.value && item.value !== 'inst_name');
};

const FingerprintBindingFields: React.FC<{ modelId?: string }> = ({ modelId }) => {
  const { t } = useTranslation();
  const { getModelAttrList } = useModelApi();
  const loadAttrs = useRef(getModelAttrList);
  loadAttrs.current = getModelAttrList;
  const [attrs, setAttrs] = useState<{ value: string; label: string }[]>([]);
  const builtin = isBuiltinFingerprintModel(modelId);

  useEffect(() => {
    if (!modelId || builtin) {
      setAttrs([]);
      return;
    }
    let cancelled = false;
    loadAttrs.current(modelId)
      .then((payload: unknown) => {
        if (!cancelled) setAttrs(normalizeAttrs(payload));
      })
      .catch(() => {
        if (!cancelled) setAttrs([]);
      });
    return () => {
      cancelled = true;
    };
  }, [builtin, modelId]);

  if (!modelId || builtin) {
    return modelId ? <p className="mb-0 text-xs text-[var(--color-text-3)]">{t('OidLibrary.fingerprintBuiltinLocked')}</p> : null;
  }

  const options = [{ value: '', label: t('OidLibrary.fingerprintMapSkip') }, ...attrs];
  return (
    <>
      <Form.Item label={t('OidLibrary.fingerprintMapHost')} name="attr_host">
        <Select allowClear options={options} />
      </Form.Item>
      <Form.Item label={t('OidLibrary.fingerprintMapPort')} name="attr_port">
        <Select allowClear options={options} />
      </Form.Item>
      <Form.Item label={t('OidLibrary.fingerprintMapProcess')} name="attr_process">
        <Select allowClear options={options} />
      </Form.Item>
      <Form.Item
        label={t('OidLibrary.fingerprintInstName')}
        name="inst_name_template"
        extra={t('OidLibrary.fingerprintInstNameHint')}
      >
        <Input placeholder="{host}-{port}" />
      </Form.Item>
    </>
  );
};

export default FingerprintBindingFields;
