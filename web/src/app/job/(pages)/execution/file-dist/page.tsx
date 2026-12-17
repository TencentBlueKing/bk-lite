'use client';

import React, { useEffect, useState } from 'react';
import {
  Form,
  Input,
  Radio,
  Button,
  Upload,
  Divider,
  Alert,
  message,
  Modal,
  Switch,
} from 'antd';
import { InboxOutlined, FileOutlined, CloseOutlined, ExclamationCircleOutlined } from '@ant-design/icons';
import { useRouter, useSearchParams } from 'next/navigation';
import { useTranslation } from '@/utils/i18n';
import useJobApi from '@/app/job/api';
import FileDistFlow from '@/app/job/components/file-dist-flow';
import HostSelectionModal, { HostItem, TargetSourceType } from '@/app/job/components/jobHostSelectionModalRuntime';
import { executionStageFormClassName } from '@/app/job/components/execution-stage-form';
import { AddTargetHostButton, TargetSourceSelector } from '@/app/job/components/target-selection-controls';
import { EnabledDangerousPaths, JobRecordFile } from '@/app/job/types';
import { createDefaultExecutionName } from '@/app/job/utils/execution-name';
import { previewPath, sourceOverlap, sourceReplay } from '@/app/job/utils/source-distribution';
import {
  FILE_DIST_RETURN_KEY,
  RECORD_ENTRY,
  isPlainRecord,
  keepFileDistUploads,
  readStoredDraft,
  recordDetailHref,
  takeFileDistUploads,
} from '@/app/job/utils/record-return';
import Permission from '@/components/permission';

const extractExecutionId = (response: any): number | undefined => {
  const candidates = [
    response?.id,
    response?.execution_id,
    response?.job_id,
    response?.data?.id,
    response?.data?.execution_id,
    response?.data?.job_id,
  ];

  const matched = candidates.find((value) => typeof value === 'number' || (typeof value === 'string' && value.trim() !== ''));
  if (matched === undefined) return undefined;

  const numericId = Number(matched);
  return Number.isFinite(numericId) ? numericId : undefined;
};

const { Dragger } = Upload;
const FILE_DIST_REPLAY_STORAGE_KEY = 'job.file-dist.replay';

type FileSource = 'upload' | 'target';

interface FileDistReplayDraft {
  jobName?: string;
  timeout?: string;
  targetSource?: TargetSourceType;
  selectedHosts?: HostItem[];
  targetPath?: string;
  overwriteStrategy?: string;
  files?: JobRecordFile[];
  fileSource?: FileSource;
  sourceHosts?: HostItem[];
  sourceOrigin?: TargetSourceType | null;
  grouped?: boolean;
  sourceFilePath?: string;
}

function isFileDistDraft(value: unknown): value is FileDistReplayDraft {
  return isPlainRecord(value);
}

const FileDistPage = () => {
  const { t } = useTranslation();
  const router = useRouter();
  const searchParams = useSearchParams();
  const { uploadDistributionFile, createFileDistribution, getEnabledDangerousPaths } = useJobApi();
  const [form] = Form.useForm();
  const [defaultJobName] = useState(() => createDefaultExecutionName(t('job.fileDistribution')));

  const [hostModalOpen, setHostModalOpen] = useState(false);
  const [targetSource, setTargetSource] = useState<TargetSourceType>('target_manager');
  const [selectedHostKeys, setSelectedHostKeys] = useState<string[]>([]);
  const [selectedHosts, setSelectedHosts] = useState<HostItem[]>([]);

  // Store raw File objects on frontend, no upload API call
  const [localFiles, setLocalFiles] = useState<File[]>([]);
  const [historyFiles, setHistoryFiles] = useState<JobRecordFile[]>([]);
  const [fileSource, setFileSource] = useState<FileSource>('upload');
  const [sourceHosts, setSourceHosts] = useState<HostItem[]>([]);
  const [sourceOrigin, setSourceOrigin] = useState<TargetSourceType | null>(null);
  const [sourceClearedHint, setSourceClearedHint] = useState(false);
  const [groupOverride, setGroupOverride] = useState<boolean>();
  const grouped = groupOverride ?? sourceHosts.length > 1;
  const targetPath = Form.useWatch('targetPath', form);
  const overlap = sourceOverlap(sourceHosts, selectedHosts, targetSource);
  const overlapMessage = t(overlap.blocked ? (sourceHosts.length === 1 ? 'job.sourceTargetAlsoDestination' : 'job.noTransferPairs') : 'job.overlapInfo')
    .replace('{count}', String(overlap.skipped));
  const [sourceFilePath, setSourceFilePath] = useState('');
  const badPath = sourceFilePath.includes('..') || sourceFilePath.includes('**');
  const [sourceModalOpen, setSourceModalOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (typeof window === 'undefined') {
      return;
    }

    if (searchParams.get('restore') === '1') {
      const returnDraftRaw = window.sessionStorage.getItem(FILE_DIST_RETURN_KEY);
      window.sessionStorage.removeItem(FILE_DIST_RETURN_KEY);
      if (returnDraftRaw) {
        try {
          const returnDraft = readStoredDraft(returnDraftRaw, isFileDistDraft);
          if (!returnDraft) {
            return;
          }
          const hosts = returnDraft.selectedHosts || [];
          setTargetSource(returnDraft.targetSource || 'target_manager');
          setSelectedHostKeys(hosts.map((host) => host.key));
          setSelectedHosts(hosts);
          setFileSource(returnDraft.fileSource || 'upload');
          setSourceHosts(returnDraft.sourceHosts || []);
          setSourceOrigin(returnDraft.sourceOrigin || null);
          setGroupOverride(returnDraft.grouped);
          setSourceFilePath(returnDraft.sourceFilePath || '');
          const uploads = takeFileDistUploads();
          setLocalFiles(uploads);
          setHistoryFiles(uploads.length ? [] : (returnDraft.files || []));
          form.setFieldsValue({
            jobName: returnDraft.jobName,
            targetPath: returnDraft.targetPath,
            timeout: returnDraft.timeout || '600',
            overwriteStrategy: returnDraft.overwriteStrategy || 'overwrite',
          });
          return;
        } catch {
          // ignore broken return payload
        }
      }
    }

    const replayDraftRaw = window.sessionStorage.getItem(FILE_DIST_REPLAY_STORAGE_KEY);
    if (!replayDraftRaw) {
      return;
    }

    window.sessionStorage.removeItem(FILE_DIST_REPLAY_STORAGE_KEY);

    try {
      const replayDraft = readStoredDraft(replayDraftRaw, isFileDistDraft);
      if (!replayDraft) {
        return;
      }
      const hosts = replayDraft.selectedHosts || [];
      setTargetSource(replayDraft.targetSource || 'target_manager');
      setSelectedHostKeys(hosts.map((host) => host.key));
      setSelectedHosts(hosts);
      const replayFiles = replayDraft.files || [];
      const replaySource = sourceReplay(replayFiles);
      setFileSource(replaySource.hosts.length ? 'target' : 'upload');
      setSourceHosts(replaySource.hosts);
      setSourceOrigin(replaySource.hosts.length ? (replayDraft.targetSource || 'target_manager') : null);
      setGroupOverride(replaySource.grouped);
      setSourceFilePath(replaySource.path);
      setHistoryFiles(replaySource.hosts.length ? [] : replayFiles);
      form.setFieldsValue({
        jobName: replayDraft.jobName,
        targetPath: replayDraft.targetPath,
        timeout: replayDraft.timeout || '600',
        overwriteStrategy: replayDraft.overwriteStrategy || 'overwrite',
      });
    } catch {
      // ignore invalid replay payload
    }
  }, [form]);

  const handleHostConfirm = (keys: string[], hosts: HostItem[]) => {
    setSelectedHostKeys(keys);
    setSelectedHosts(hosts);
    setHostModalOpen(false);
  };

  const handleSourceConfirm = (_keys: string[], hosts: HostItem[]) => {
    setSourceHosts(hosts);
    setSourceOrigin(hosts.length ? targetSource : null);
    setSourceClearedHint(false);
    setSourceModalOpen(false);
  };

  const handleTargetSourceChange = (val: TargetSourceType) => {
    setTargetSource(val);
    setSelectedHostKeys([]);
    setSelectedHosts([]);
    if (sourceHosts.length && sourceOrigin !== val) {
      setSourceHosts([]);
      setSourceOrigin(null);
      setSourceClearedHint(true);
    }
  };

  const handleRemoveFile = (index: number) => {
    setLocalFiles((prev) => prev.filter((_, i) => i !== index));
  };

  const formatFileSize = (bytes: number) => {
    if (!bytes) return '0 B';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
  };

  const normalizeTargetPath = (value: string) => value.trim();

  const matchExactPath = (targetPath: string, pattern: string) => normalizeTargetPath(targetPath) === normalizeTargetPath(pattern);

  const matchRegexPath = (targetPath: string, pattern: string) => {
    try {
      return new RegExp(pattern).test(normalizeTargetPath(targetPath));
    } catch {
      return false;
    }
  };

  const collectMatchedRules = (targetPath: string, rules?: EnabledDangerousPaths['confirm']) => {
    if (!rules) return [] as string[];

    const exactMatches = (rules.exact || []).filter(pattern => matchExactPath(targetPath, pattern));
    const regexMatches = (rules.regex || []).filter(pattern => matchRegexPath(targetPath, pattern));
    return [...exactMatches, ...regexMatches];
  };

  // Check target path against dangerous path rules
  const checkDangerousPaths = async (targetPath: string): Promise<{ canExecute: boolean; needConfirm: boolean; matchedRules: string[]; apiError?: boolean }> => {
    try {
      const rules = await getEnabledDangerousPaths();

      const normalizedTargetPath = normalizeTargetPath(targetPath);
      const matchedForbidden = collectMatchedRules(normalizedTargetPath, rules.forbidden);
      const matchedConfirm = collectMatchedRules(normalizedTargetPath, rules.confirm);

      if (matchedForbidden.length > 0) {
        return { canExecute: false, needConfirm: false, matchedRules: matchedForbidden };
      }

      if (matchedConfirm.length > 0) {
        return { canExecute: true, needConfirm: true, matchedRules: matchedConfirm };
      }

      return { canExecute: true, needConfirm: false, matchedRules: [] };
    } catch {
      // API failed - still allow execution but backend will validate
      message.warning(t('common.networkError') || t('job.dangerousPathCheckFailed'));
      return { canExecute: true, needConfirm: false, matchedRules: [], apiError: true };
    }
  };

  const validateTargetPath = async (_: unknown, value?: string) => {
    const normalizedTargetPath = normalizeTargetPath(value || '');
    if (!normalizedTargetPath) {
      return Promise.resolve();
    }

    const checkResult = await checkDangerousPaths(normalizedTargetPath);
    if (!checkResult.canExecute) {
      throw new Error(`${t('job.forbiddenPathMessage')} ${checkResult.matchedRules.join('、')}`);
    }

    return Promise.resolve();
  };

  // Execute the actual file distribution
  const doExecute = async (values: { jobName: string; targetPath: string; timeout: string; overwriteStrategy: string }) => {
    // Convert HostItem to TargetListItem format
    const targetList = selectedHosts.map((h) => ({
      ...(targetSource === 'node_manager'
        ? { node_id: h.key }
        : { target_id: Number(h.key) }),
      name: h.hostName,
      ip: h.ipAddress,
      os: h.osType?.toLowerCase() as 'linux' | 'windows',
      ...(fileSource === 'target' && h.cloudRegionId != null ? { cloud_region_id: h.cloudRegionId } : {}),
    }));

    const executionResult = fileSource === 'target'
      ? await createFileDistribution({
        name: values.jobName,
        file_source: 'target',
        ...(targetSource === 'node_manager'
          ? { source_node_ids: sourceHosts.map((host) => host.key) }
          : { source_target_ids: sourceHosts.map((host) => Number(host.key)) }),
        group_by_source: grouped,
        source_file_path: sourceFilePath.trim(),
        target_source: targetSource === 'node_manager' ? 'node_mgmt' : 'manual',
        target_list: targetList,
        target_path: values.targetPath,
        timeout: Number(values.timeout) || 600,
        overwrite_strategy: values.overwriteStrategy,
      })
      : await createFileDistribution({
        name: values.jobName,
        file_source: 'upload',
        file_ids: (await Promise.all(localFiles.map((file) => uploadDistributionFile(file)))).map((result) => result.id),
        target_source: targetSource === 'node_manager' ? 'node_mgmt' : 'manual',
        target_list: targetList,
        target_path: values.targetPath,
        timeout: Number(values.timeout) || 600,
        overwrite_strategy: values.overwriteStrategy,
      });

    message.success(t('job.fileDistSuccess'));
    const executionId = extractExecutionId(executionResult);
    if (typeof window !== 'undefined') {
      if (fileSource === 'upload') keepFileDistUploads(localFiles);
      window.sessionStorage.setItem(FILE_DIST_RETURN_KEY, JSON.stringify({
        jobName: values.jobName,
        timeout: values.timeout,
        targetSource,
        selectedHosts,
        targetPath: values.targetPath,
        overwriteStrategy: values.overwriteStrategy,
        fileSource,
        sourceHosts,
        sourceOrigin,
        grouped,
        sourceFilePath,
        files: historyFiles,
      }));
    }
    router.push(executionId ? recordDetailHref(executionId, RECORD_ENTRY.fileDist) : '/job/execution/job-record');
  };

  const handleExecute = async () => {
    try {
      const values = await form.validateFields();

      if (selectedHosts.length === 0) {
        message.warning(t('job.addTargetHost'));
        return;
      }
      if (fileSource === 'upload' && localFiles.length === 0) {
        message.warning(t('job.pleaseUploadFile'));
        return;
      }
      if (fileSource === 'target') {
        if (!sourceHosts.length) {
          message.warning(t('job.pleaseSelectSourceTarget'));
          return;
        }
        if (!sourceFilePath.trim()) {
          message.warning(t('job.pleaseEnterSourcePath'));
          return;
        }
        if (sourceOrigin !== targetSource) {
          message.error(t('job.sourceTargetSourceMismatch'));
          return;
        }
        if (overlap.blocked || badPath) {
          message.error(badPath ? t('job.badSourcePath') : overlapMessage);
          return;
        }
      }

      setSubmitting(true);

      // Check dangerous paths first
      const normalizedTargetPath = normalizeTargetPath(values.targetPath);
      form.setFieldValue('targetPath', normalizedTargetPath);
      const checkResult = await checkDangerousPaths(normalizedTargetPath);

      if (!checkResult.canExecute) {
        // Forbidden: show error and block execution
        Modal.error({
          title: t('job.dangerousPathDetected'),
          content: (
            <div>
              <p>{t('job.forbiddenPathMessage')}</p>
              <ul className="mt-2 list-disc pl-4">
                {checkResult.matchedRules.map((rule, idx) => (
                  <li key={idx} className="text-red-500 font-mono">{rule}</li>
                ))}
              </ul>
            </div>
          ),
          okText: t('common.confirm'),
        });
        setSubmitting(false);
        return;
      }

      if (checkResult.needConfirm) {
        // Confirm: show confirmation modal
        Modal.confirm({
          title: t('job.dangerousPathWarning'),
          icon: <ExclamationCircleOutlined className="text-[var(--color-warning)]" />,
          content: (
            <div>
              <p>{t('job.confirmPathMessage')}</p>
              <ul className="mt-2 list-disc pl-4">
                {checkResult.matchedRules.map((rule, idx) => (
                  <li key={idx} className="text-orange-500 font-mono">{rule}</li>
                ))}
              </ul>
              <p className="mt-3 text-gray-500">{t('job.confirmExecuteQuestion')}</p>
            </div>
          ),
          okText: t('job.confirmExecute'),
          okButtonProps: { danger: true },
          cancelText: t('common.cancel'),
          onOk: async () => {
            try {
              await doExecute({ ...values, targetPath: normalizedTargetPath });
            } catch {
              // error handled by interceptor
            } finally {
              setSubmitting(false);
            }
          },
          onCancel: () => {
            setSubmitting(false);
          },
        });
        return;
      }

      // No dangerous paths: execute directly
      await doExecute({ ...values, targetPath: normalizedTargetPath });
    } catch {
      // validation or API error
    } finally {
      setSubmitting(false);
    }
  };

  const flow = (showTitle: boolean) => (
    <FileDistFlow
      showTitle={showTitle}
      fileSource={fileSource}
      sourceHosts={sourceHosts}
      selectedHosts={selectedHosts}
      localFileNames={localFiles.map((file) => file.name)}
      sourceFilePath={sourceFilePath}
      grouped={grouped}
      targetPath={targetPath || ''}
      targetSource={targetSource}
    />
  );

  return (
    <div className="w-full h-full overflow-auto p-0">
      {/* Header */}
      <div className="mb-4 rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-6 py-4">
        <h2 className="m-0 mb-1 text-base font-medium text-[var(--color-text-1)]">
          {t('job.fileDistTitle')}
        </h2>
        <p className="m-0 text-sm text-[var(--color-text-3)]">
          {t('job.fileDistDesc')}
        </p>
      </div>

      {/* Form */}
      <div className="flex flex-col gap-4 xl:flex-row xl:items-stretch">
      <div className="min-w-0 flex-1 rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-6 py-6">
        <Form
          form={form}
          layout="vertical"
          className={`max-w-xl ${executionStageFormClassName}`}
          initialValues={{ jobName: defaultJobName, timeout: '600', overwriteStrategy: 'overwrite' }}
        >
          {/* 作业名称 */}
          <Form.Item
            label={t('job.jobName')}
            name="jobName"
            rules={[{ required: true, message: t('job.jobNamePlaceholder') }]}
          >
            <Input placeholder={t('job.jobNamePlaceholder')} />
          </Form.Item>

          <Form.Item label={t('job.targetSource')} required>
            <div id="file-dist-target-source">
              <TargetSourceSelector
                value={targetSource}
                onChange={handleTargetSourceChange}
              />
            </div>
          </Form.Item>

          {/* 目标主机 */}
          <Form.Item
            label={t('job.targetHost')}
            required
          >
            <div id="file-dist-targets">
            <AddTargetHostButton
              count={selectedHosts.length}
              onClick={() => setHostModalOpen(true)}
            />
            </div>
          </Form.Item>

          <Form.Item label={t('job.fileSource')} required extra={t('job.fileSourceHint')}>
            <div id="file-dist-file-source">
              <Radio.Group
                value={fileSource}
                onChange={(event) => setFileSource(event.target.value)}
              >
                <Radio value="upload">{t('job.fileSourceUpload')}</Radio>
                <Radio value="target">{t('job.fileSourceTarget')}</Radio>
              </Radio.Group>
            </div>
          </Form.Item>

          {fileSource === 'target' ? (
            <>
              <Form.Item label={t('job.sourceTarget')} required>
                <div id="file-dist-source">
                  <AddTargetHostButton sourceHosts count={sourceHosts.length} onClick={() => setSourceModalOpen(true)} />
                </div>
                {sourceClearedHint && (
                  <Alert className="mt-2" type="warning" showIcon message={t('job.sourceTargetCleared')} />
                )}
              </Form.Item>
              <Form.Item
                label={t('job.sourceFilePath')}
                required
                validateStatus={badPath ? 'error' : undefined}
                help={badPath ? t('job.badSourcePath') : undefined}
                extra={badPath ? undefined : t('job.sourceFilePathHint')}
              >
                <div id="file-dist-source-path">
                <Input
                  value={sourceFilePath}
                  placeholder={t('job.sourceFilePathPlaceholder')}
                  onChange={(event) => setSourceFilePath(event.target.value)}
                />
                </div>
              </Form.Item>
              {overlap.skipped > 0 && (
                <Alert
                  className="mb-6"
                  type={overlap.blocked ? 'error' : 'info'}
                  showIcon
                  message={overlapMessage}
                />
              )}
            </>
          ) : (
          <Form.Item
            label={t('job.fileUpload')}
            required
          >
            <div id="file-dist-files">
            <Dragger
              multiple
              fileList={[]}
              beforeUpload={(file) => {
                setLocalFiles((prev) => [...prev, file]);
                return false;
              }}
              showUploadList={false}
            >
              <p className="ant-upload-drag-icon">
                <InboxOutlined />
              </p>
              <p className="ant-upload-text">{t('job.fileUploadDrag')}</p>
              <p className="ant-upload-hint">{t('job.fileUploadHint')}</p>
            </Dragger>

            {/* Local file list */}
            {localFiles.length > 0 && (
              <div className="mt-3 flex flex-col gap-2">
                {localFiles.map((file, index) => (
                  <div
                    key={`${file.name}-${index}`}
                    className="flex items-center justify-between rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg-2)] px-4 py-3"
                  >
                    <div className="flex items-center gap-3">
                      <FileOutlined className="text-[16px] text-[var(--color-text-3)]" />
                      <div>
                        <div className="text-sm text-[var(--color-text-1)]">
                          {file.name}
                        </div>
                        <div className="text-xs text-[var(--color-text-3)]">
                          {formatFileSize(file.size)}
                        </div>
                      </div>
                    </div>
                    <CloseOutlined
                      className="cursor-pointer text-xs text-[var(--color-text-3)]"
                      onClick={() => handleRemoveFile(index)}
                    />
                  </div>
                ))}
              </div>
            )}

            {historyFiles.length > 0 && localFiles.length === 0 && (
              <div className="mt-3 flex flex-col gap-2">
                {historyFiles.map((file, index) => (
                  <div
                    key={`${file.file_key}-${index}`}
                    className="flex items-center justify-between rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg-2)] px-4 py-3"
                  >
                    <div className="flex items-center gap-3">
                      <FileOutlined className="text-[16px] text-[var(--color-text-3)]" />
                      <div>
                        <div className="text-sm text-[var(--color-text-1)]">
                          {file.name}
                        </div>
                        <div className="text-xs text-[var(--color-text-3)]">
                          {formatFileSize(file.size)}
                        </div>
                      </div>
                    </div>
                    <div className="text-xs text-[var(--color-text-3)]">
                      {t('job.reuploadRequired')}
                    </div>
                  </div>
                ))}
                <div className="text-xs text-[var(--color-text-3)]">
                  {t('job.reuploadFileHint')}
                </div>
              </div>
            )}
            </div>
          </Form.Item>
          )}

          {/* 目标路径 */}
          <Form.Item
            label={t('job.fileDistTargetPath')}
            name="targetPath"
            validateTrigger="onBlur"
            extra={t('job.fileDistTargetPathHint')}
            rules={[
              { required: true, message: t('job.fileDistTargetPathPlaceholder') },
              { validator: validateTargetPath },
            ]}
          >
            <Input placeholder={t('job.fileDistTargetPathPlaceholder')} />
          </Form.Item>

          {/* 覆盖策略 */}
          {fileSource === 'target' && (
            <div id="file-dist-group">
            <Form.Item label={t('job.groupBySource')} tooltip={t('job.groupBySourceHelp')}>
              <Switch checked={grouped} onChange={setGroupOverride} aria-label={t('job.groupBySource')} />
              {sourceHosts.length > 1 && !grouped && <Alert showIcon type="warning" className="mt-2" message={t('job.groupOverwriteWarning')} />}
              <div className="mt-2 overflow-x-auto whitespace-nowrap font-mono text-xs text-[var(--color-text-3)]">
                {t('job.previewDestination')}{previewPath(targetPath || '', sourceFilePath, sourceHosts, grouped)}
              </div>
            </Form.Item>
            </div>
          )}
          <Form.Item
            label={t('job.overwriteStrategy')}
            name="overwriteStrategy"
          >
            <Radio.Group>
              <Radio value="overwrite">{t('job.overwriteExisting')}</Radio>
              <Radio value="skip">{t('job.skipExisting')}</Radio>
            </Radio.Group>
          </Form.Item>

          {/* 超时时间 */}
          <Form.Item label={t('job.timeout')} name="timeout" extra={t('job.fileDistTimeoutHint')}>
            <Input className="w-full" />
          </Form.Item>

          <Divider />

          <Permission requiredPermissions={['Add']}>
            <Button
              type="primary"
              onClick={handleExecute}
              loading={submitting}
              disabled={fileSource === 'target' && (badPath || overlap.blocked)}
            >
              {t('job.executeNow')}
            </Button>
          </Permission>
        </Form>
      </div>
      <aside className="flex w-full xl:w-[32rem] xl:shrink-0">
        <details className="w-full rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg-1)] xl:hidden">
          <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-[var(--color-text-1)]">
            {t('job.distFlowTitle')}
          </summary>
          <div className="px-4 pb-4">{flow(false)}</div>
        </details>
        <div className="hidden h-full w-full xl:block">{flow(true)}</div>
      </aside>
      </div>

      {/* Host Selection Modal */}
      <HostSelectionModal
        open={hostModalOpen}
        selectedKeys={selectedHostKeys}
        selectedHosts={selectedHosts}
        source={targetSource}
        title={t('job.selectTargetHost')}
        emptyText={t('job.currentSourceEmpty')}
        onConfirm={handleHostConfirm}
        onCancel={() => setHostModalOpen(false)}
      />
      <HostSelectionModal
        open={sourceModalOpen}
        selectedKeys={sourceHosts.map(h => h.key)}
        selectedHosts={sourceHosts}
        source={targetSource}
        title={t('job.selectSourceTarget')}
        emptyText={t('job.currentSourceEmpty')}
        onConfirm={handleSourceConfirm}
        onCancel={() => setSourceModalOpen(false)}
      />
    </div>
  );
};

export default FileDistPage;
