import React from 'react';
import { Button } from 'antd';
import { useTranslation } from '@/utils/i18n';

interface NodePanelFooterProps {
  readonly: boolean;
  onConfirm: () => void;
  onCancel?: () => void;
}

export default function NodePanelFooter({ readonly, onConfirm, onCancel }: NodePanelFooterProps) {
  const { t } = useTranslation();
  return (
    <div className="flex justify-end space-x-2">
      {!readonly && (
        <Button type="primary" onClick={onConfirm}>
          {t('topology.nodeConfig.confirm')}
        </Button>
      )}
      <Button onClick={() => onCancel?.()}>
        {readonly ? t('topology.nodeConfig.close') : t('topology.nodeConfig.cancel')}
      </Button>
    </div>
  );
}
