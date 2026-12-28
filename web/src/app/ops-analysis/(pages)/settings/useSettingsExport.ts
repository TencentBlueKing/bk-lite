import { useState } from 'react';
import { message } from 'antd';
import { useTranslation } from '@/utils/i18n';
import { useImportExportApi } from '@/app/ops-analysis/api/importExport';

export function useSettingsExport(type: 'namespace' | 'datasource') {
  const { t } = useTranslation();
  const { exportObjects, downloadYaml } = useImportExportApi();
  const [exportLoading, setExportLoading] = useState<number | null>(null);

  const handleExport = async ({ id, name }: { id: number; name: string }) => {
    try {
      setExportLoading(id);
      const response = await exportObjects({ object_type: type, object_ids: [id] });
      if (response.yaml_content) {
        downloadYaml(response.yaml_content, `${type}_${name}_export`);
        message.success(t('common.exportSuccess'));
      }
    } catch (error) {
      message.error((error as Error)?.message || t('common.exportFailed'));
    } finally {
      setExportLoading(null);
    }
  };

  return { exportLoading, handleExport };
}
