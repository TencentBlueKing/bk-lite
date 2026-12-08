'use client';

import { Alert, Form, InputNumber } from 'antd';

import { useTranslation } from '@/utils/i18n';
import {
  DEFAULT_JOIN_TIMEOUT_SECONDS,
  JOIN_TIMEOUT_MAX_SECONDS,
  JOIN_TIMEOUT_MIN_SECONDS,
  joinTimeoutSeconds,
  type JoinLane,
} from '../lib/join-dsl';
import type { ConductorTask } from '../lib/types';
import { WorkflowNodeTitleField } from './workflow-node-title-field';

const LANE_TEXT = {
  pending: ['workflowOrchestration.editor.joinLanePending', '未就绪'],
  ready: ['workflowOrchestration.editor.joinLaneReady', '已就绪'],
  timed_out: ['workflowOrchestration.editor.joinLaneTimedOut', '超时'],
} as const;

export function JoinEditor({
  task,
  lanes,
  readOnly,
  nodeTitle,
  onTimeoutChange,
  onNodeTitleChange,
}: {
  task: ConductorTask;
  lanes: JoinLane[];
  readOnly: boolean;
  nodeTitle: string;
  onTimeoutChange: (timeoutSeconds: number) => void;
  onNodeTitleChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const timeout = joinTimeoutSeconds(task) ?? DEFAULT_JOIN_TIMEOUT_SECONDS;
  return <Form className="flex flex-col gap-5" layout="vertical">
    <WorkflowNodeTitleField value={nodeTitle} disabled={readOnly} onChange={onNodeTitleChange} />
    <Alert
      type="info"
      showIcon
      message={t('workflowOrchestration.editor.joinHint', '等待全部入边就绪后才继续。超时后本节点失败，不做任一就绪，也不把未齐的数据往下送。')}
    />
    <Form.Item className="mb-0" label={t('workflowOrchestration.editor.joinTimeout', '超时（秒）')} extra={t('workflowOrchestration.editor.joinTimeoutPolicy', '超时策略固定为失败。')}>
      <InputNumber
        disabled={readOnly}
        className="w-full"
        min={JOIN_TIMEOUT_MIN_SECONDS}
        max={JOIN_TIMEOUT_MAX_SECONDS}
        precision={0}
        value={timeout}
        onChange={(value) => { if (typeof value === 'number') onTimeoutChange(value); }}
      />
    </Form.Item>
    <section aria-label={t('workflowOrchestration.editor.joinReadiness', '汇聚就绪')}>
      <div className="mb-2 text-sm font-medium text-[var(--color-text-1)]">{t('workflowOrchestration.editor.joinReadiness', '汇聚就绪')}</div>
      {lanes.length ? <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {lanes.map((lane) => {
          const [id, fallback] = LANE_TEXT[lane.status];
          return <li key={lane.id} className="flex items-center justify-between gap-3 rounded-md border border-[var(--color-border-1)] px-3 py-2 text-sm" data-join-lane={lane.status}>
            <span className="min-w-0 truncate text-[var(--color-text-1)]" title={lane.label}>{lane.label}</span>
            <span className={lane.status === 'ready' ? 'text-[var(--color-success)]' : lane.status === 'timed_out' ? 'text-[var(--color-fail)]' : 'text-[var(--color-text-3)]'}>{t(id, fallback)}</span>
          </li>;
        })}
      </ul> : <p className="m-0 text-xs leading-5 text-[var(--color-text-3)]">{t('workflowOrchestration.editor.joinLanesEmpty', '把至少两条上游出边接到这个汇聚。每一路会在节点上显示未就绪、已就绪或超时。')}</p>}
    </section>
  </Form>;
}
