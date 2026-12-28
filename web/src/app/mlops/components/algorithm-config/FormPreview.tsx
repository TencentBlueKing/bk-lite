'use client';
import React from 'react';
import { Form } from 'antd';
import { renderAlgorithmGroups } from '../AlgorithmFieldRenderer';
import CompactEmptyState from '@/components/compact-empty-state';
import { useTranslation } from '@/utils/i18n';
import type { FormConfig } from '@/app/mlops/types/algorithmConfig';

interface FormPreviewProps {
  formConfig: FormConfig;
}

/**
 * 表单预览组件
 * 根据 formConfig 渲染表单预览，风格与训练任务表单保持一致
 */
const FormPreview = ({ formConfig }: FormPreviewProps) => {
  const { t } = useTranslation();

  // 检查是否有配置内容
  const hasHyperparams = formConfig.groups.hyperparams?.length > 0;
  const hasPreprocessing = formConfig.groups.preprocessing?.length > 0;
  const hasFeatureEngineering = formConfig.groups.feature_engineering?.length > 0;
  const hasContent = hasHyperparams || hasPreprocessing || hasFeatureEngineering;

  if (!hasContent) {
    return (
      <CompactEmptyState
        description={t('algorithmConfig.editJsonConfigHint')}
        className="py-12"
      />
    );
  }

  return (
    <div>
      <Form layout="vertical">
        {renderAlgorithmGroups(formConfig.groups, t, { preview: true })}
      </Form>
    </div>
  );
};

export default FormPreview;
