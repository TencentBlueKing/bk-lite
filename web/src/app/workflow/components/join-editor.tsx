'use client';

import { Alert, Form, InputNumber, Segmented } from 'antd';

import { useTranslation } from '@/utils/i18n';
import {
  DEFAULT_JOIN_TIMEOUT_SECONDS,
  JOIN_TIMEOUT_MAX_SECONDS,
  JOIN_TIMEOUT_MIN_SECONDS,
  joinLaneStatusPresentation,
  joinTimeoutPolicy,
  joinTimeoutSeconds,
  type JoinLane,
  type JoinTimeoutPolicy,
} from '../lib/join-dsl';
import type { ConductorTask } from '../lib/types';
import { WorkflowNodeTitleField } from './workflow-node-title-field';

export function JoinEditor({
  task,
  lanes,
  readOnly,
  nodeTitle,
  onConfigChange,
  onNodeTitleChange,
}: {
  task: ConductorTask;
  lanes: JoinLane[];
  readOnly: boolean;
  nodeTitle: string;
  onConfigChange: (timeoutSeconds: number, timeoutPolicy: JoinTimeoutPolicy) => void;
  onNodeTitleChange: (value: string) => void;
}) {
  const { t } = useTranslation();
  const timeout = joinTimeoutSeconds(task) ?? DEFAULT_JOIN_TIMEOUT_SECONDS;
  const policy = joinTimeoutPolicy(task);
  const policyHint = policy === 'ALERT_ONLY'
    ? t('workflowOrchestration.editor.joinPolicyAlertHint', '超时后这条汇聚显示超时，流程继续执行后续节点。')
    : policy === 'CONTINUE'
      ? t('workflowOrchestration.editor.joinPolicyContinueHint', '超时后使用已经就绪的数据继续，没到的一路不会补齐。')
      : t('workflowOrchestration.editor.joinPolicyFailHint', '超时后整个流程失败。');
  return <Form className="flex flex-col gap-5" layout="vertical">
    <WorkflowNodeTitleField value={nodeTitle} disabled={readOnly} onChange={onNodeTitleChange} />
    <Alert
      type="info"
      showIcon
      message={t('workflowOrchestration.editor.joinHint', '等待全部入边就绪后才继续。超时后可按失败、告警或继续处理。不做任一就绪。')}
    />
    <Form.Item className="mb-0" label={t('workflowOrchestration.editor.joinTimeout', '超时（秒）')}>
      <InputNumber
        disabled={readOnly}
        className="w-full"
        min={JOIN_TIMEOUT_MIN_SECONDS}
        max={JOIN_TIMEOUT_MAX_SECONDS}
        precision={0}
        value={timeout}
        onChange={(value) => { if (typeof value === 'number') onConfigChange(value, policy); }}
      />
    </Form.Item>
    <Form.Item className="mb-0" label={t('workflowOrchestration.editor.joinTimeoutPolicy', '超时策略')} extra={policyHint}>
      <Segmented
        disabled={readOnly}
        value={policy}
        options={[
          { value: 'TIME_OUT_WF', label: t('workflowOrchestration.editor.joinPolicyFail', '失败') },
          { value: 'ALERT_ONLY', label: t('workflowOrchestration.editor.joinPolicyAlert', '告警') },
          { value: 'CONTINUE', label: t('workflowOrchestration.editor.joinPolicyContinue', '继续') },
        ]}
        onChange={(value) => onConfigChange(timeout, value as JoinTimeoutPolicy)}
      />
    </Form.Item>
    <section aria-label={t('workflowOrchestration.editor.joinReadiness', '汇聚就绪')}>
      <div className="mb-2 text-sm font-medium text-[var(--color-text-1)]">{t('workflowOrchestration.editor.joinReadiness', '汇聚就绪')}</div>
      {lanes.length ? <ul className="m-0 flex list-none flex-col gap-1 p-0">
        {lanes.map((lane) => {
          const presentation = joinLaneStatusPresentation(lane.status);
          return <li key={lane.id} className="flex items-center justify-between gap-3 rounded-md border border-[var(--color-border-1)] px-3 py-2 text-sm" data-join-lane={lane.status}>
            <span className="min-w-0 truncate text-[var(--color-text-1)]" title={lane.label}>{lane.label}</span>
            {presentation ? <span className={`shrink-0 ${presentation.className}`}>{t(presentation.id, presentation.fallback)}</span> : null}
          </li>;
        })}
      </ul> : <p className="m-0 text-xs leading-5 text-[var(--color-text-3)]">{t('workflowOrchestration.editor.joinLanesEmpty', '把至少两条上游出边接到这个汇聚。开始运行后，每一路显示未就绪、已就绪、失败或超时。')}</p>}
    </section>
  </Form>;
}
