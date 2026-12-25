'use client';

import React, { useEffect, useRef, useState } from 'react';
import { ArrowLeftOutlined, CheckCircleFilled, CloseCircleFilled, LoadingOutlined, ReloadOutlined } from '@ant-design/icons';
import { Button, Spin, Steps, message } from 'antd';
import dayjs from 'dayjs';
import { useParams, useSearchParams } from 'next/navigation';
import { useCollectApi } from '@/app/cmdb/api';
import type { TreeNode } from '@/app/cmdb/types/autoDiscovery';
import { useScreenAwareRouter } from '@/console-layout';
import { useTranslation } from '@/utils/i18n';
import { cleanPluginName, resolveCollectPlugin } from '../pluginCatalog';
import { useCollectionDependencies, type DependencyView } from '../useCollectionDependencies';
import {
  collectNodeLabel,
  collectTargetLabel,
  errorCodeText,
  executionRecords,
  visibleFailureDetail,
  isKubernetesTask,
  progressNoteKey,
  progressStatus,
  progressSteps,
  unwrapImmediateRun,
  type ImmediateRun,
  type ImmediateStepVisual,
  type ImmediateTaskView,
} from '../immediateCollectionProgress';
import { collectionListReturnPath } from '../collectionListQuery';

function withPluginTabs(nodes: TreeNode[]): TreeNode[] {
  return nodes.map((node) => {
    const children = node.children ? withPluginTabs(node.children) : undefined;
    if (children?.[0]?.type) {
      return { ...node, tabItems: children, children: [] };
    }
    return children ? { ...node, children } : node;
  });
}

const STATUS_COLOR: Record<string, string> = {
  running: 'var(--color-primary)',
  done: 'var(--color-success)',
  failed: 'var(--color-fail)',
  empty: 'var(--color-text-3)',
};

const OPEN_RUN_POLL_MS = 3000;

const DEPENDENCY_COLOR: Record<DependencyView['tone'], string> = {
  normal: 'var(--color-success)',
  abnormal: 'var(--color-fail)',
  warning: 'var(--color-warning)',
  muted: 'var(--color-text-3)',
};

function DependencyStatus({
  name,
  item,
  loading,
  statusLabel,
  linkLabel,
  onOpen,
}: {
  name: string;
  item: DependencyView;
  loading: boolean;
  statusLabel: string;
  linkLabel: string;
  onOpen: (href: string) => void;
}) {
  return (
    <span className="inline-flex items-center gap-2">
      <span className="font-medium text-[var(--color-text-1)]">{name}</span>
      <span className="inline-flex items-center gap-1" style={{ color: DEPENDENCY_COLOR[item.tone] }}>
        <span className="inline-block h-1.5 w-1.5 rounded-full" style={{ background: DEPENDENCY_COLOR[item.tone] }} />
        {loading ? '…' : statusLabel}
      </span>
      {item.href ? (
        <button
          type="button"
          className="cursor-pointer border-0 bg-transparent p-0 text-[var(--color-primary)]"
          onClick={() => onOpen(item.href)}
        >
          {linkLabel}
        </button>
      ) : null}
    </span>
  );
}

function formatRunClock(value: string) {
  if (!value) return '—';
  const parsed = dayjs(value);
  return parsed.isValid() ? parsed.format('MM-DD HH:mm:ss') : value;
}

function runIsOpen(run: ImmediateRun | null) {
  if (!run?.id) return false;
  if (run.finished_at) return false;
  return run.stage !== 'finished' && run.stage !== 'failed';
}

function RecordMark({ visual }: { visual: ImmediateStepVisual }) {
  if (visual === 'done') {
    return <CheckCircleFilled className="text-base text-[var(--color-success)]" />;
  }
  if (visual === 'current') {
    return <LoadingOutlined spin className="text-base text-[var(--color-primary)]" />;
  }
  if (visual === 'failed') {
    return <CloseCircleFilled className="text-base text-[var(--color-fail)]" />;
  }
  return <span className="inline-block h-2.5 w-2.5 rounded-full bg-[var(--color-text-3)] opacity-40" />;
}

const ImmediateCollectionRunPage: React.FC = () => {
  const params = useParams<{ id: string }>();
  const searchParams = useSearchParams();
  const taskId = String(params?.id || '');
  const listPath = collectionListReturnPath(searchParams.get('from'));
  const { t } = useTranslation();
  const router = useScreenAwareRouter();
  const collectApi = useCollectApi();
  const collectApiRef = useRef(collectApi);
  collectApiRef.current = collectApi;
  const tRef = useRef(t);
  tRef.current = t;
  const [loading, setLoading] = useState(true);
  const [task, setTask] = useState<ImmediateTaskView | null>(null);
  const [pluginName, setPluginName] = useState('');
  const [run, setRun] = useState<ImmediateRun | null>(null);
  const [missing, setMissing] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [rerunning, setRerunning] = useState(false);
  const refreshRef = useRef<(() => Promise<void>) | null>(null);

  useEffect(() => {
    if (!taskId) {
      setMissing(true);
      setLoading(false);
      return undefined;
    }
    let stopped = false;
    let pluginLoaded = false;

    const load = async (manual: boolean): Promise<boolean> => {
      const api = collectApiRef.current;
      const quiet = { suppressErrorNotification: true };
      const requests: Array<Promise<unknown>> = [
        manual ? api.getCollectDetail(taskId, quiet) : api.getCollectDetail(taskId),
        manual ? api.getCollectRun(taskId, quiet) : api.getCollectRun(taskId),
      ];
      if (!pluginLoaded) {
        requests.push(manual ? api.getCollectModelTree(quiet) : api.getCollectModelTree());
      }
      const [detailResult, runResult, treeResult] = await Promise.allSettled(requests);
      if (stopped) return false;
      if (detailResult.status === 'rejected') {
        if (!manual) {
          setMissing(true);
          setLoading(false);
        }
        return false;
      }
      const detail = detailResult.value as ImmediateTaskView;
      const runFailed = runResult.status === 'rejected';
      if (!manual || !runFailed) {
        setTask(detail);
        setMissing(false);
        if (!pluginLoaded && treeResult?.status === 'fulfilled' && Array.isArray(treeResult.value)) {
          const plugin = resolveCollectPlugin(withPluginTabs(treeResult.value as TreeNode[]), detail);
          setPluginName(cleanPluginName(plugin?.name).cleanName || detail.model_id || '');
          pluginLoaded = true;
        } else if (!pluginLoaded) {
          setPluginName(detail.model_id || '');
          pluginLoaded = true;
        }
      }
      if (runFailed) {
        if (!manual) setRun(null);
        setLoading(false);
        return false;
      }
      setRun(unwrapImmediateRun(runResult.value));
      setLoading(false);
      return true;
    };

    refreshRef.current = async () => {
      if (stopped) return;
      setRefreshing(true);
      try {
        const ok = await load(true);
        if (stopped) return;
        const text = tRef.current(
          ok ? 'Collection.immediateRun.refreshSuccess' : 'Collection.immediateRun.refreshFailed',
        );
        if (ok) message.success(text);
        else message.error(text);
      } catch {
        if (!stopped) message.error(tRef.current('Collection.immediateRun.refreshFailed'));
      } finally {
        if (!stopped) setRefreshing(false);
      }
    };

    void load(false);

    return () => {
      stopped = true;
      refreshRef.current = null;
    };
  }, [taskId]);

  const kubernetes = isKubernetesTask(task);
  const runOpen = !kubernetes && runIsOpen(run);
  useEffect(() => {
    if (!taskId || missing || !runOpen) return undefined;
    const timer = window.setInterval(() => {
      void collectApiRef.current
        .getCollectRun(taskId, { suppressErrorNotification: true })
        .then((payload) => {
          setRun(unwrapImmediateRun(payload));
        })
        .catch(() => undefined);
    }, OPEN_RUN_POLL_MS);
    return () => window.clearInterval(timer);
  }, [taskId, missing, runOpen]);

  const rerunCollection = async () => {
    if (!taskId || missing || kubernetes || runOpen || rerunning) return;
    setRerunning(true);
    try {
      await collectApiRef.current.collectNow(taskId);
      const payload = await collectApiRef.current.getCollectRun(taskId, { suppressErrorNotification: true });
      setRun(unwrapImmediateRun(payload));
      message.success(tRef.current('Collection.immediateRun.rerunSuccess'));
    } catch {
      message.error(tRef.current('Collection.immediateRun.rerunFailed'));
    } finally {
      setRerunning(false);
    }
  };
  const dependencies = useCollectionDependencies(kubernetes ? null : task, kubernetes ? null : run);
  const openDependency = (href: string) => {
    router.push(href);
  };
  const status = kubernetes ? 'empty' : progressStatus(run);
  const steps = progressSteps(kubernetes ? null : run);
  const records = executionRecords(kubernetes ? null : run);
  const noteKey = kubernetes ? 'k8s' : progressNoteKey(run, task?.task_type || '');

  return (
    <div className="flex h-full min-h-0 flex-col gap-4 overflow-auto bg-[var(--color-bg-1)] p-4">
      <div className="flex flex-wrap items-center gap-3">
        <Button
          type="text"
          icon={<ArrowLeftOutlined />}
          onClick={() => router.push(listPath)}
        >
          {t('Collection.immediateRun.back')}
        </Button>
        <h1 className="m-0 text-[14.5px] font-semibold text-[var(--color-text-1)]">
          {t('Collection.immediateRun.title')}
          {' · '}
          {task?.name || '—'}
        </h1>
        <div className="ml-auto flex items-center gap-3">
          <Button
            type="primary"
            loading={rerunning}
            disabled={!taskId || missing || kubernetes || runOpen}
            onClick={() => {
              void rerunCollection();
            }}
          >
            {t('Collection.immediateRun.rerun')}
          </Button>
          <Button
            icon={<ReloadOutlined />}
            loading={refreshing}
            disabled={!taskId || missing}
            onClick={() => {
              void refreshRef.current?.();
            }}
          >
            {t('Collection.immediateRun.refresh')}
          </Button>
          <span className="inline-flex items-center gap-2 text-sm text-[var(--color-text-2)]">
            <span
              className="inline-block h-2 w-2 rounded-full"
              style={{ background: STATUS_COLOR[status] }}
            />
            {t(`Collection.immediateRun.status.${status}`)}
          </span>
        </div>
      </div>

      <Spin spinning={loading}>
        {missing ? (
          <div className="rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] px-4 py-8 text-sm text-[var(--color-text-3)]">
            {t('Collection.immediateRun.missing')}
          </div>
        ) : (
          <div className="flex flex-col gap-4">
            <section className="grid grid-cols-2 gap-3 lg:grid-cols-4">
              {[
                [t('Collection.immediateRun.target'), collectTargetLabel(task)],
                [t('Collection.immediateRun.plugin'), pluginName || task?.model_id || '—'],
                [t('Collection.immediateRun.node'), collectNodeLabel(task)],
                [t('Collection.immediateRun.method'), t('Collection.immediateRun.manual')],
              ].map(([label, value]) => (
                <div
                  key={label}
                  className="rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] px-3 py-2"
                >
                  <div className="text-[11px] font-medium text-[var(--color-text-3)]">{label}</div>
                  <div className="mt-1 truncate text-sm font-medium text-[var(--color-text-1)]" title={value}>
                    {value}
                  </div>
                </div>
              ))}
            </section>

            <div className="rounded-lg border border-[var(--color-border-1)] bg-[color-mix(in_srgb,var(--color-primary)_8%,var(--color-bg))] px-4 py-3 text-sm text-[var(--color-text-2)]">
              {noteKey === 'failed' ? null : (
                <div className="font-medium text-[var(--color-text-1)]">
                  {t(`Collection.immediateRun.notes.${noteKey}`)}
                </div>
              )}
              <div className={`${noteKey === 'failed' ? '' : 'mt-1 '}text-xs text-[var(--color-text-3)]`}>
                {t('Collection.immediateRun.operator')}
                {' '}
                {run?.operator || '—'}
                {' · '}
                {t('Collection.immediateRun.round')}
                {' '}
                {run?.round_key || '—'}
              </div>
            </div>

            <section className="overflow-hidden rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] shadow-[0_1px_3px_rgba(0,0,0,0.03)]">
              <div className="border-b border-[var(--color-border-1)] bg-[var(--color-fill-1)]/35 px-4 py-2.5">
                <h2 className="m-0 text-[13px] font-semibold text-[var(--color-text-1)]">
                  {t('Collection.immediateRun.progress')}
                </h2>
              </div>
              <div className="px-4 py-2 [&_.ant-steps-item-description]:text-[11px] [&_.ant-steps-item-description]:leading-4 [&_.ant-steps-item-icon]:!h-6 [&_.ant-steps-item-icon]:!w-6 [&_.ant-steps-item-icon]:!text-xs [&_.ant-steps-item-icon]:!leading-6 [&_.ant-steps-item-title]:text-[13px] [&_.ant-steps-item-title]:leading-5">
                <Steps
                  size="small"
                  items={steps.map((step) => ({
                    title: t(`Collection.immediateRun.stages.${step.id}`),
                    description: t(`Collection.immediateRun.captions.${step.visual}`),
                    status:
                      step.visual === 'done'
                        ? 'finish'
                        : step.visual === 'current'
                          ? 'process'
                          : step.visual === 'failed'
                            ? 'error'
                            : 'wait',
                  }))}
                />
              </div>
            </section>

            {dependencies.visible ? (
              <section className="flex flex-wrap items-center gap-x-5 gap-y-1 rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] px-3 py-2 text-xs">
                <span className="font-medium text-[var(--color-text-3)]">{t('Collection.immediateRun.dependencies')}</span>
                <DependencyStatus
                  name="Telegraf"
                  item={dependencies.telegraf}
                  loading={dependencies.loading}
                  statusLabel={t(dependencies.telegraf.labelKey)}
                  linkLabel={t('Collection.immediateRun.openNode')}
                  onOpen={openDependency}
                />
                <DependencyStatus
                  name="Stargazer"
                  item={dependencies.stargazer}
                  loading={dependencies.loading}
                  statusLabel={t(dependencies.stargazer.labelKey)}
                  linkLabel={t('Collection.immediateRun.openEnvironment')}
                  onOpen={openDependency}
                />
              </section>
            ) : null}

            <section className="overflow-hidden rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg)] shadow-[0_1px_3px_rgba(0,0,0,0.03)]">
              <div className="border-b border-[var(--color-border-1)] bg-[var(--color-fill-1)]/35 px-4 py-2.5">
                <h2 className="m-0 text-[13px] font-semibold text-[var(--color-text-1)]">
                  {t('Collection.immediateRun.records')}
                </h2>
              </div>
              <ul className="m-0 flex list-none flex-col p-2">
                {records.map((record) => {
                  const reason = record.visual === 'failed' ? errorCodeText(record.errorCode || run?.error_code || '') : '';
                  const stated = record.visual === 'failed' ? visibleFailureDetail(record.detail, reason) : record.detail;
                  const detail = stated
                    || (record.visual === 'current'
                      ? t(`Collection.immediateRun.timeline.current.${record.id}`)
                      : t('Collection.immediateRun.timeline.waiting'));
                  return (
                    <li key={record.id} className="flex items-start gap-3 rounded-md px-3 py-3">
                      <span className="mt-0.5 flex h-5 w-5 items-center justify-center">
                        <RecordMark visual={record.visual} />
                      </span>
                      <div className="min-w-0 flex-1">
                        <div className="text-sm font-medium text-[var(--color-text-1)]">
                          {t(`Collection.immediateRun.timeline.${record.id}`)}
                        </div>
                        <div className="mt-0.5 text-xs text-[var(--color-text-3)]">{detail}</div>
                      </div>
                      <span className="shrink-0 pt-0.5 text-xs tabular-nums text-[var(--color-text-3)]">
                        {formatRunClock(record.time)}
                      </span>
                    </li>
                  );
                })}
              </ul>
            </section>
          </div>
        )}
      </Spin>
    </div>
  );
};

export default ImmediateCollectionRunPage;
