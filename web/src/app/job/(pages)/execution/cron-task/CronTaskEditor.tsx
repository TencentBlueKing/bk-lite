'use client';

import React, { useEffect, useState, useCallback, useRef } from 'react';
import useCurrentEffect from '@/hooks/useCurrentEffect';
import {
  Button,
  Form,
  Input,
  Radio,
  Select,
  InputNumber,
  Segmented,
  message,
  Skeleton,
  Tooltip,
} from 'antd';
import { InfoCircleOutlined } from '@ant-design/icons';
import type { Group } from '@/types';
import { useTranslation } from '@/utils/i18n';
import useApiClient from '@/utils/request';
import { buildSchedule, dailySchedule, restoreSchedule } from './schedule';
import ScheduleFields from './ScheduleFields';
import useJobApi from '@/app/job/api';
import { JobType, ScheduledTaskFormData, Script, Playbook, ScriptParam } from '@/app/job/types';
import { useRouter } from 'next/navigation';
import dayjs from 'dayjs';
import HostSelectionModal, { HostItem, TargetSourceType } from '@/app/job/components/jobHostSelectionModalRuntime';
import { executionStageFormClassName } from '@/app/job/components/execution-stage-form';
import { AddTargetHostButton, TargetSourceSelector } from '@/app/job/components/target-selection-controls';
import { buildScheduledTaskTemplatePayload, buildTemplateParamsPayload, resolveScheduledTaskConcurrencyPolicy, restoreScheduledTaskTemplateUi, toSingleScheduledTeam } from '@/app/job/utils/scheduledTaskPayload';
import ScheduledTaskTeamField from '@/app/job/components/scheduled-task-team-field';
import { replayTemplateParamFields } from '@/app/job/utils/execution-record';
import { TemplateParamFields } from '@/app/job/components/template-param-fields';
import Permission from '@/components/permission';

const CRON_TASK_PERMISSION_PATH = '/job/execution/cron-task';

type EditorProps = React.PropsWithChildren<
  | { mode: 'create'; selectedGroup: Group | null; defaultTaskName: string }
  | { mode: 'edit'; taskId: number }
>;

export function TaskSkeleton() {
  return (
    <div className="h-full w-full p-6">
      <Skeleton active paragraph={{ rows: 10 }} />
    </div>
  );
}

export default function CronTaskEditor(props: EditorProps) {
  const { t } = useTranslation();
  const router = useRouter();
  const editing = props.mode === 'edit';
  const taskId = editing ? props.taskId : undefined;
  const selectedGroup = editing ? null : props.selectedGroup;
  const teamTouchedRef = useRef(false);
  const permission = editing ? 'Edit' : 'Add';
  const { isLoading: isApiReady } = useApiClient();
  const {
    createScheduledTask,
    getScheduledTaskDetail,
    updateScheduledTask,
    getScriptList,
    getPlaybookList,
    getScriptDetail,
    getPlaybookDetail,
    getCrontabPreview,
  } = useJobApi();

  const [form] = Form.useForm();
  const [submitting, setSubmitting] = useState(false);
  const [pageLoading, setPageLoading] = useState(editing);
  const [jobType, setJobType] = useState<JobType>('script');
  const [templateType, setTemplateType] = useState<'script' | 'playbook'>('script');
  const [schedule, setSchedule] = useState(dailySchedule);

  const [scripts, setScripts] = useState<Script[]>([]);
  const [playbooks, setPlaybooks] = useState<Playbook[]>([]);
  const [templateParams, setTemplateParams] = useState<ScriptParam[]>([]);
  const [editedTemplateParams, setEditedTemplateParams] = useState<Record<string, boolean>>({});
  const savedParamsRef = useRef<{ templateType: 'script' | 'playbook'; templateId?: number | null; params?: ScheduledTaskFormData['params'] } | null>(null);
  const selectedScriptId = Form.useWatch('script', form);
  const selectedPlaybookId = Form.useWatch('playbook', form);
  const getScriptDetailRef = useRef(getScriptDetail);
  const getPlaybookDetailRef = useRef(getPlaybookDetail);
  getScriptDetailRef.current = getScriptDetail;
  getPlaybookDetailRef.current = getPlaybookDetail;

  // Host selection state
  const [hostModalOpen, setHostModalOpen] = useState(false);
  const [targetSource, setTargetSource] = useState<TargetSourceType>('target_manager');
  const [selectedHostKeys, setSelectedHostKeys] = useState<string[]>([]);
  const [selectedHosts, setSelectedHosts] = useState<HostItem[]>([]);

  const fetchScripts = useCallback(async () => {
    try {
      const res = await getScriptList({ page_size: 100 });
      setScripts(res.items || []);
    } catch {
      // error handled
    }
  }, [getScriptList]);

  const fetchPlaybooks = useCallback(async () => {
    try {
      const res = await getPlaybookList({ page_size: 100 });
      setPlaybooks(res.items || []);
    } catch {
      // error handled
    }
  }, [getPlaybookList]);

  const fetchTaskDetail = useCallback(async (id: number) => {
    setPageLoading(true);
    try {
      const task = await getScheduledTaskDetail(id);
      const restoredTemplate = restoreScheduledTaskTemplateUi(task);
      setJobType(restoredTemplate.jobType);
      setTemplateType(restoredTemplate.templateType);

      savedParamsRef.current = {
        templateType: restoredTemplate.templateType,
        templateId: restoredTemplate.templateType === 'playbook' ? task.playbook : task.script,
        params: task.params,
      };
      form.setFieldsValue({
        name: task.name,
        description: task.description,
        timeout: task.timeout || 300,
        concurrency_policy: task.concurrency_policy || 'skip',
        script: task.script,
        playbook: task.playbook,
        target_path: task.target_path,
        team: toSingleScheduledTeam(task.team)?.[0],
      });

      // Set host selection from target_list
      const taskTargetSource = task.target_source;
      if (taskTargetSource === 'node_mgmt') {
        setTargetSource('node_manager');
        if (task.playbook) {
          setTemplateType('script');
          form.setFieldValue('playbook', undefined);
        }
      } else {
        setTargetSource('target_manager');
      }

      if (task.target_list) {
        const hosts = task.target_list.map((t) => ({
          key: String(t.target_id || t.node_id || ''),
          hostName: t.name || '',
          ipAddress: t.ip || '',
          cloudRegion: '-',
          osType: t.os || '-',
          currentDriver: '-',
        }));
        setSelectedHostKeys(hosts.map((h) => h.key));
        setSelectedHosts(hosts);
      }

      const restored = restoreSchedule(task);
      if (restored) {
        setSchedule((current) => ({ ...current, ...restored.schedule }));
        if (restored.times) form.setFieldsValue(restored.times);
      }
    } catch {
      // error handled by interceptor
    } finally {
      setPageLoading(false);
    }
  }, [getScheduledTaskDetail, form]);

  useEffect(() => {
    if (!isApiReady) {
      fetchScripts();
      fetchPlaybooks();
      if (taskId !== undefined) fetchTaskDetail(taskId);
    }
  }, [isApiReady]);

  useEffect(() => {
    if (teamTouchedRef.current || !selectedGroup?.id) return;
    const nextTeam = Number(selectedGroup.id);
    if (form.getFieldValue('team') === nextTeam) return;
    form.setFieldValue('team', nextTeam);
  }, [form, selectedGroup]);

  useCurrentEffect(({ isCurrent }) => {
    const templateId = templateType === 'script' ? selectedScriptId : selectedPlaybookId;
    if (jobType !== 'script' || !templateId) {
      setTemplateParams([]);
      setEditedTemplateParams({});
      return;
    }
    const loadDetail = templateType === 'script'
      ? getScriptDetailRef.current(templateId)
      : getPlaybookDetailRef.current(templateId);
    loadDetail
      .then((detail) => {
        if (!isCurrent()) return;
        const nextParams = (detail?.params || []) as ScriptParam[];
        setTemplateParams(nextParams);
        setEditedTemplateParams({});
        const defaults = Object.fromEntries(nextParams.map((param) => [`param_${param.name}`, param.default || undefined]));
        const saved = savedParamsRef.current;
        const savedValues = saved && saved.templateType === templateType && saved.templateId === templateId && saved.params
          ? replayTemplateParamFields(saved.params)
          : {};
        if (saved && saved.templateId === templateId) savedParamsRef.current = null;
        form.setFieldsValue({ ...defaults, ...savedValues });
      })
      .catch(() => {
        if (isCurrent()) setTemplateParams([]);
      });
  }, [form, jobType, selectedPlaybookId, selectedScriptId, templateType]);

  const handleSubmit = async (enableAfterSave: boolean = false) => {
    try {
      const values = await form.validateFields();
      const team = toSingleScheduledTeam(values.team);
      if (!team) {
        form.setFields([{ name: 'team', errors: [t('job.scheduledTaskSingleTeamRequired')] }]);
        return;
      }
      setSubmitting(true);

      const scheduleData = buildSchedule(schedule, values);

      // Convert to target_source + target_list format
      const targetList = selectedHosts.map((h) => ({
        ...(targetSource === 'node_manager'
          ? { node_id: h.key }
          : { target_id: Number(h.key) }),
        name: h.hostName,
        ip: h.ipAddress,
        os: h.osType?.toLowerCase() as 'linux' | 'windows',
      }));

      if (jobType === 'file') {
        message.warning(t('job.cronFileDistNotSupported'));
        return;
      }

      const formData: ScheduledTaskFormData = {
        name: values.name,
        description: values.description,
        ...buildScheduledTaskTemplatePayload({
          jobType,
          templateType,
          script: values.script,
          playbook: values.playbook,
        }),
        ...scheduleData,
        target_source: targetSource === 'node_manager' ? 'node_mgmt' : 'manual',
        target_list: targetList,
        timeout: values.timeout || 60,
        params: buildTemplateParamsPayload(templateParams, values, editedTemplateParams),
        is_enabled: enableAfterSave,
        concurrency_policy: resolveScheduledTaskConcurrencyPolicy(values.concurrency_policy),
        team,
      };

      if (editing) {
        await updateScheduledTask(props.taskId, formData);
        message.success(t('job.editTaskSuccess'));
      } else {
        await createScheduledTask(formData);
        message.success(t('job.createTaskSuccess'));
      }
      router.push('/job/execution/cron-task');
    } catch {
      // validation or API error
    } finally {
      setSubmitting(false);
    }
  };

  const handleHostConfirm = (keys: string[], hosts: HostItem[]) => {
    setSelectedHostKeys(keys);
    setSelectedHosts(hosts);
    setHostModalOpen(false);
  };

  const handleTargetSourceChange = (val: TargetSourceType) => {
    setTargetSource(val);
    setSelectedHostKeys([]);
    setSelectedHosts([]);
    if (val === 'node_manager' && templateType === 'playbook') {
      setTemplateType('script');
      form.setFieldValue('playbook', undefined);
    }
  };

  const handleTemplateTypeChange = (value: string | number) => {
    if (targetSource === 'node_manager' && value === 'playbook') {
      return;
    }
    setTemplateType(value as 'script' | 'playbook');
    setTemplateParams([]);
    setEditedTemplateParams({});
    savedParamsRef.current = null;
    if (value === 'script') {
      form.setFieldValue('playbook', undefined);
    } else {
      form.setFieldValue('script', undefined);
    }
  };

  if (pageLoading) return <TaskSkeleton />;

  return (
    <div className="w-full h-full overflow-auto pb-6">
      <div
        className="rounded-lg px-6 py-4 mb-4 bg-[var(--color-bg-1)] border border-[var(--color-border-1)]"
      >
        {props.children}
      </div>

      <div
        className="rounded-lg px-6 py-6 bg-[var(--color-bg-1)] border border-[var(--color-border-1)]"
      >
        <Form
          form={form}
          layout="vertical"
          className={`max-w-xl ${executionStageFormClassName}`}
          initialValues={{
            ...(!editing && { name: props.defaultTaskName, concurrency_policy: 'skip' }),
            timeout: 300,
            dailyTime: dayjs().hour(2).minute(0),
            hourlyInterval: 1,
            hourlyMinute: 0,
          }}
        >
          <Form.Item
            label={t('job.taskName')}
            name="name"
            rules={[{ required: true, message: t('job.taskNameRequired') }]}
          >
            <Input placeholder={t('job.taskNamePlaceholder')} />
          </Form.Item>

          <Form.Item label={t('job.description')} name="description">
            <Input.TextArea
              rows={2}
              placeholder={t('job.descriptionPlaceholder')}
            />
          </Form.Item>

          <ScheduledTaskTeamField
            onUserChange={editing ? undefined : () => { teamTouchedRef.current = true; }}
          />

          <Form.Item label={t('job.targetSource')} required>
            <TargetSourceSelector
              value={targetSource}
              onChange={handleTargetSourceChange}
            />
          </Form.Item>

          <Form.Item label={t('job.targetHost')} required>
            <AddTargetHostButton
              count={editing ? selectedHosts.length || selectedHostKeys.length : selectedHosts.length}
              onClick={() => setHostModalOpen(true)}
            />
          </Form.Item>

          <Form.Item label={t('job.jobType')} required>
            <Radio.Group
              value={jobType}
              onChange={(e) => setJobType(e.target.value)}
            >
              <Radio value="script">{t('job.scriptExecution')}</Radio>
            </Radio.Group>
            <p className="text-xs mt-2 m-0 text-[var(--color-text-3)]">
              {t('job.cronFileDistNotSupported')}
            </p>
          </Form.Item>

          {jobType === 'script' && (
            <Form.Item label={t('job.selectTemplate')} required>
              <Segmented
                className="w-fit mb-2"
                options={[
                  { label: t('job.scriptLibrary'), value: 'script' },
                  {
                    label: (
                      <span
                        className="flex items-center gap-1.5"
                        style={{
                          color: targetSource === 'node_manager' ? 'var(--color-text-4)' : undefined,
                        }}
                      >
                        <span>{t('job.playbook')}</span>
                        {targetSource === 'node_manager' && (
                          <Tooltip title={t('job.nodeManagerPlaybookNotSupported')}>
                            <span
                              className="inline-flex items-center text-[12px] text-[#faad14]"
                              onClick={(event) => event.stopPropagation()}
                            >
                              <InfoCircleOutlined />
                            </span>
                          </Tooltip>
                        )}
                      </span>
                    ),
                    value: 'playbook',
                  },
                ]}
                value={templateType}
                onChange={handleTemplateTypeChange}
              />
              {templateType === 'script' ? (
                <Form.Item
                  name="script"
                  noStyle
                  rules={[{ required: true, message: t('job.selectScriptRequired') }]}
                >
                  <Select placeholder={t('job.selectScript')}>
                    {scripts.map((script) => (
                      <Select.Option key={script.id} value={script.id}>
                        {script.name}
                      </Select.Option>
                    ))}
                  </Select>
                </Form.Item>
              ) : (
                <Form.Item
                  name="playbook"
                  noStyle
                  rules={[{ required: true, message: t('job.selectPlaybookRequired') }]}
                >
                  <Select placeholder={t('job.selectPlaybook')}>
                    {playbooks.map((playbook) => (
                      <Select.Option key={playbook.id} value={playbook.id}>
                        {playbook.name}
                      </Select.Option>
                    ))}
                  </Select>
                </Form.Item>
              )}
            </Form.Item>
          )}

          {jobType === 'script' && (
            <TemplateParamFields
              params={templateParams}
              onEncryptedReset={(name) => setEditedTemplateParams((prev) => ({ ...prev, [name]: true }))}
            />
          )}

          <ScheduleFields
            schedule={schedule}
            onChange={setSchedule}
            getCrontabPreview={getCrontabPreview}
          />

          <Form.Item label={t('job.concurrencyStrategy')} name="concurrency_policy">
            <Select>
              <Select.Option value="skip">{t('job.skipIfRunning')}</Select.Option>
              <Select.Option value="run">{t('job.runAnyway')}</Select.Option>
              <Select.Option value="queue">{t('job.queueWait')}</Select.Option>
            </Select>
          </Form.Item>

          <Form.Item label={t('job.timeout')} name="timeout">
            <InputNumber min={1} max={86400} className="w-full" addonAfter={t('job.seconds')} />
          </Form.Item>

          <Form.Item className="mb-0">
            <div className="border-(--color-border) flex gap-3 border-t pt-4">
              <Permission requiredPermissions={[permission]} permissionPath={CRON_TASK_PERMISSION_PATH}>
                <Button type="primary" loading={submitting} onClick={() => handleSubmit(true)}>
                  {t('job.saveAndEnable')}
                </Button>
              </Permission>
              <Permission requiredPermissions={[permission]} permissionPath={CRON_TASK_PERMISSION_PATH}>
                <Button loading={submitting} onClick={() => handleSubmit(false)}>
                  {t('job.saveOnly')}
                </Button>
              </Permission>
              <Button onClick={() => router.back()}>
                {t('job.cancel')}
              </Button>
            </div>
          </Form.Item>
        </Form>
      </div>

      <HostSelectionModal
        open={hostModalOpen}
        selectedKeys={selectedHostKeys}
        selectedHosts={selectedHosts}
        source={targetSource}
        onConfirm={handleHostConfirm}
        onCancel={() => setHostModalOpen(false)}
      />
    </div>
  );
}
