'use client';

import React, {
  forwardRef,
  useCallback,
  useImperativeHandle,
  useState
} from 'react';
import { InboxOutlined } from '@ant-design/icons';
import {
  Button,
  Input,
  Radio,
  Table,
  Upload,
  message
} from 'antd';
import type { UploadProps } from 'antd';
import OperateModal from '@/components/operate-modal';
import { useTranslation } from '@/utils/i18n';
import useIntegrationApi from '@/app/monitor/api/integration';
import { ModalRef } from '@/app/monitor/types';
import {
  MetricCatalogConflict,
  MetricCatalogImportResult,
  MetricCatalogImportSkip,
  parseMetricCatalogText
} from './metricCatalogImport';

interface MetricImportModalProps {
  pluginId: number;
  monitorObject: number;
  onSuccess?: () => void;
}

const emptyPreview = (): MetricCatalogImportResult => ({
  created: [],
  updated: [],
  skipped: [],
  groups_to_create: []
});

const requestErrorMessage = (error: unknown, fallback: string) => {
  if (error instanceof Error) {
    const text = error.message.trim();
    if (text) {
      return text;
    }
  }
  return fallback;
};

const MetricImportModal = forwardRef<ModalRef, MetricImportModalProps>(
  ({ pluginId, monitorObject, onSuccess }, ref) => {
    const { t } = useTranslation();
    const { importMonitorMetrics } = useIntegrationApi();
    const [visible, setVisible] = useState(false);
    const [title, setTitle] = useState('');
    const [fileList, setFileList] = useState<UploadProps['fileList']>([]);
    const [pasteText, setPasteText] = useState('');
    const [metrics, setMetrics] = useState<Record<string, unknown>[]>([]);
    const [onConflict, setOnConflict] =
      useState<MetricCatalogConflict>('update_custom');
    const [preview, setPreview] = useState<MetricCatalogImportResult>(emptyPreview);
    const [previewing, setPreviewing] = useState(false);
    const [confirmLoading, setConfirmLoading] = useState(false);

    const parseErrorMessage = (code: string) => {
      if (code === 'invalid_json') {
        return t('monitor.integrations.metricImportInvalidJson');
      }
      if (code === 'too_many') {
        return t('monitor.integrations.metricImportTooMany');
      }
      return t('monitor.integrations.metricImportEmpty');
    };

    const runPreview = useCallback(
      async (
        nextMetrics: Record<string, unknown>[],
        conflict: MetricCatalogConflict
      ) => {
        if (!nextMetrics.length) {
          setPreview(emptyPreview());
          return;
        }
        setPreviewing(true);
        try {
          const result = await importMonitorMetrics({
            monitor_plugin: pluginId,
            monitor_object: monitorObject,
            metrics: nextMetrics,
            on_conflict: conflict,
            dry_run: true
          });
          setPreview(result || emptyPreview());
        } catch (error) {
          setPreview(emptyPreview());
          message.error(
            requestErrorMessage(
              error,
              t('monitor.integrations.metricImportPreviewFailed')
            )
          );
        } finally {
          setPreviewing(false);
        }
      },
      [importMonitorMetrics, monitorObject, pluginId, t]
    );

    const applyParsedText = async (text: string, conflict = onConflict) => {
      try {
        const parsed = parseMetricCatalogText(text);
        setMetrics(parsed.metrics);
        await runPreview(parsed.metrics, conflict);
      } catch (error) {
        const code = error instanceof Error ? error.message : 'empty_metrics';
        message.error(parseErrorMessage(code));
        setMetrics([]);
        setPreview(emptyPreview());
      }
    };

    useImperativeHandle(ref, () => ({
      showModal: ({ title: nextTitle }) => {
        setTitle(nextTitle);
        setVisible(true);
        setFileList([]);
        setPasteText('');
        setMetrics([]);
        setOnConflict('update_custom');
        setPreview(emptyPreview());
      }
    }));

    const handleCancel = () => {
      setVisible(false);
      setMetrics([]);
      setPreview(emptyPreview());
    };

    const customRequest: UploadProps['customRequest'] = async (options) => {
      const { file, onSuccess: onUploadSuccess, onError } = options;
      const reader = new FileReader();
      reader.onload = async () => {
        try {
          const text = String(reader.result || '');
          setPasteText(text);
          await applyParsedText(text);
          onUploadSuccess?.('ok');
        } catch (error) {
          onError?.(error as Error);
        }
      };
      reader.readAsText(file as File);
    };

    const handleConflictChange = (value: MetricCatalogConflict) => {
      setOnConflict(value);
      if (metrics.length) {
        void runPreview(metrics, value);
      }
    };

    const handlePasteBlur = () => {
      const text = pasteText.trim();
      if (!text) {
        return;
      }
      void applyParsedText(text);
    };

    const handleSubmit = async () => {
      if (!metrics.length) {
        message.error(t('monitor.integrations.metricImportEmpty'));
        return;
      }
      const validCount =
        (preview.created?.length || 0) + (preview.updated?.length || 0);
      if (validCount <= 0) {
        message.warning(t('monitor.integrations.metricImportNoValidRows'));
        return;
      }
      setConfirmLoading(true);
      try {
        const result = await importMonitorMetrics({
          monitor_plugin: pluginId,
          monitor_object: monitorObject,
          metrics,
          on_conflict: onConflict,
          dry_run: false
        });
        const created = result?.created?.length || 0;
        const updated = result?.updated?.length || 0;
        const skipped = result?.skipped?.length || 0;
        message.success(
          t(
            'monitor.integrations.metricImportSuccess',
            '已导入：新增 {created}，更新 {updated}，跳过 {skipped}',
            { created, updated, skipped }
          )
        );
        onSuccess?.();
        handleCancel();
      } catch (error) {
        message.error(
          requestErrorMessage(
            error,
            t('monitor.integrations.metricImportFailed')
          )
        );
      } finally {
        setConfirmLoading(false);
      }
    };

    const skipped: MetricCatalogImportSkip[] = preview.skipped || [];
    const validCount =
      (preview.created?.length || 0) + (preview.updated?.length || 0);

    return (
      <OperateModal
        title={title}
        visible={visible}
        width={720}
        onCancel={handleCancel}
        footer={
          <div>
            <Button
              className="mr-[10px]"
              type="primary"
              disabled={!metrics.length || validCount <= 0}
              loading={confirmLoading || previewing}
              onClick={() => void handleSubmit()}
            >
              {t('common.confirm')}
            </Button>
            <Button onClick={handleCancel}>{t('common.cancel')}</Button>
          </div>
        }
      >
        <Upload.Dragger
          customRequest={customRequest}
          onChange={({ fileList: next }) => setFileList(next.slice(-1))}
          fileList={fileList}
          accept=".json,application/json"
          maxCount={1}
          className="w-full"
        >
          <p className="ant-upload-drag-icon">
            <InboxOutlined />
          </p>
          <p className="ant-upload-text">{t('common.uploadAction')}</p>
          <p className="ant-upload-hint">
            {t('monitor.integrations.metricImportUploadHint')}
          </p>
        </Upload.Dragger>
        <div className="mt-3 text-[var(--color-text-3)] text-xs">
          {t('monitor.integrations.metricImportPaste')}
        </div>
        <Input.TextArea
          className="mt-1 font-mono"
          rows={6}
          value={pasteText}
          onChange={(event) => setPasteText(event.target.value)}
          onBlur={handlePasteBlur}
          placeholder='{"metrics":[]}'
        />
        <div className="mt-3">
          <div className="mb-1 text-[var(--color-text-2)]">
            {t('monitor.integrations.metricImportConflict')}
          </div>
          <Radio.Group
            value={onConflict}
            onChange={(event) => handleConflictChange(event.target.value)}
          >
            <Radio value="update_custom">
              {t('monitor.integrations.metricImportConflictUpdate')}
            </Radio>
            <Radio value="skip">
              {t('monitor.integrations.metricImportConflictSkip')}
            </Radio>
          </Radio.Group>
        </div>
        {metrics.length > 0 && (
          <div className="mt-4 grid grid-cols-3 gap-2 text-sm">
            <div className="rounded border border-[var(--color-border)] px-3 py-2">
              {t('monitor.integrations.metricImportPreviewCreate')}
              <div className="text-lg font-medium">
                {preview.created?.length || 0}
              </div>
            </div>
            <div className="rounded border border-[var(--color-border)] px-3 py-2">
              {t('monitor.integrations.metricImportPreviewUpdate')}
              <div className="text-lg font-medium">
                {preview.updated?.length || 0}
              </div>
            </div>
            <div className="rounded border border-[var(--color-border)] px-3 py-2">
              {t('monitor.integrations.metricImportPreviewSkip')}
              <div className="text-lg font-medium">{skipped.length}</div>
            </div>
          </div>
        )}
        {skipped.length > 0 && (
          <Table
            className="mt-3"
            size="small"
            rowKey={(row, index) => `${row.name}-${index}`}
            pagination={false}
            dataSource={skipped}
            columns={[
              {
                title: t('monitor.metric'),
                dataIndex: 'name',
                width: 180
              },
              {
                title: t('monitor.integrations.metricImportSkipReason'),
                dataIndex: 'message'
              }
            ]}
          />
        )}
      </OperateModal>
    );
  }
);

MetricImportModal.displayName = 'MetricImportModal';
export default MetricImportModal;
