'use client';

import React from 'react';
import { Form } from 'antd';
import K8sDaemonSetTolerationsEditor, { type K8sDaemonSetTolerationsEditorCopy } from './TolerationsEditor';
import { validateK8sDaemonSetTolerations, type K8sDaemonSetToleration } from './tolerations';

type TranslateFn = (key: string) => string;

export const createK8sTolerationsEditorCopy = (
  t: TranslateFn,
  prefix: string,
): K8sDaemonSetTolerationsEditorCopy => ({
  add: t(`${prefix}.taintTolerationsAdd`),
  restoreDefault: t(`${prefix}.taintTolerationsRestore`),
  keyPlaceholder: t(`${prefix}.taintTolerationsKey`),
  valuePlaceholder: t(`${prefix}.taintTolerationsValueOptional`),
  emptyHint: t(`${prefix}.taintTolerationsEmptyHint`),
  defaultHint: t(`${prefix}.taintTolerationsDefaultHint`),
  effectNoSchedule: 'NoSchedule',
  effectNoExecute: 'NoExecute',
});

export const k8sTolerationRuleMessage = (
  t: TranslateFn,
  prefix: string,
  code: string,
): string => {
  const keyMap: Record<string, string> = {
    keyRequired: 'taintTolerationsKeyRequired',
    keyInvalid: 'taintTolerationsKeyInvalid',
    placeholderReserved: 'taintTolerationsPlaceholderReserved',
    effectInvalid: 'taintTolerationsEffectInvalid',
    valueInvalid: 'taintTolerationsValueInvalid',
    tooMany: 'taintTolerationsTooMany',
    unknownFields: 'taintTolerationsUnknownFields',
    mustBeArray: 'taintTolerationsMustBeArray',
    itemInvalid: 'taintTolerationsItemInvalid',
  };
  return t(`${prefix}.${keyMap[code] || 'taintTolerationsKeyInvalid'}`);
};

interface TolerationsFieldProps {
  t: TranslateFn;
  prefix: string;
  label: React.ReactNode;
  extra?: React.ReactNode;
  fallbackToCode?: boolean;
}

export function K8sTolerationsField({ t, prefix, label, extra, fallbackToCode }: TolerationsFieldProps) {
  const validator = (_: unknown, value?: K8sDaemonSetToleration[] | null) => {
    const code = validateK8sDaemonSetTolerations(value);
    if (!code) return Promise.resolve();
    const message = k8sTolerationRuleMessage(t, prefix, code);
    return Promise.reject(new Error(fallbackToCode ? message || code : message));
  };

  return (
    <Form.Item label={label} name="tolerations" extra={extra} rules={[{ validator }]}>
      <K8sDaemonSetTolerationsEditor copy={createK8sTolerationsEditorCopy(t, prefix)} />
    </Form.Item>
  );
}
