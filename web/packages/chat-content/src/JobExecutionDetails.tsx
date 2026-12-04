'use client';

import React from 'react';
import { JobFollowupFailures } from './ContentCards';
import type { ChatContentState } from './events';
import { useTranslation } from './host';
import type { JobOutputValue } from './jobOutput';

const statusKeys: Record<string, string> = {
  '仍在执行': 'chat.jobProcess.running',
  '成功': 'chat.jobProcess.success',
  '失败': 'chat.jobProcess.failed',
  '部分失败': 'chat.jobProcess.partiallyFailed',
};

function JobReceipt({ output }: { output: JobOutputValue }): React.JSX.Element {
  const { t } = useTranslation();
  const { task_id: id, status, targets, waited_seconds: waited } = output;
  const statusLabel = Object.prototype.hasOwnProperty.call(statusKeys, status) ? t(statusKeys[status]) : status;
  const hasOutput = targets.some(({ stdout, stderr }) => stdout || stderr);

  return (
    <li className="min-w-0 space-y-1.5">
      <p className="m-0 break-words font-medium">
        {t('chat.jobProcess.receipt', undefined, { id, status: statusLabel })}
        {output.job_name && <> · {output.job_name}</>}
      </p>
      {waited && waited > 0 ? (
        <p className="m-0">{t('chat.followup.elapsed', undefined, { seconds: waited })}</p>
      ) : null}
      {!hasOutput && output.kind !== 'file' && <p className="m-0">{t('chat.jobProcess.noOutput')}</p>}
      {targets.map((target, index) => (
        <div key={index} className="space-y-1">
          <p className="m-0 break-words">
            {[...new Set([target.name, target.ip].filter(Boolean))].join(' ') || t('chat.jobProcess.target')}
            {target.exit_code != null && <> · {t('chat.jobProcess.exitCode', undefined, { code: target.exit_code })}</>}
            {target.timed_out && <> · {t('chat.jobProcess.timedOut')}</>}
          </p>
          {(target.stdout || target.stderr) && (
            <pre className="m-0 max-h-48 overflow-auto rounded-md bg-[var(--color-fill-2)] p-2">{[
              target.stdout && `stdout:\n${target.stdout}`,
              target.stderr && `stderr:\n${target.stderr}`,
            ].filter(Boolean).join('\n')}</pre>
          )}
        </div>
      ))}
      <a className="text-[var(--color-primary)] hover:underline" href={`/job/execution/job-record?id=${id}`} target="_blank" rel="noopener noreferrer">
        {t('chat.jobProcess.recordLink', undefined, { id })}
      </a>
    </li>
  );
}

export function JobExecutionDetailsContent({
  outputs,
  failures,
}: {
  outputs?: ChatContentState['jobOutputs'];
  failures?: ChatContentState['jobFollowupFailures'];
}) {
  return (
    <>
      {!!outputs?.length && (
        <ul role="list" className="m-0 list-none space-y-3 p-0">
          {outputs.map(output => <JobReceipt key={output.task_id} output={output} />)}
        </ul>
      )}
      <JobFollowupFailures failures={failures} />
    </>
  );
}

export default function JobExecutionDetails({
  outputs,
  failures,
}: {
  outputs?: ChatContentState['jobOutputs'];
  failures?: ChatContentState['jobFollowupFailures'];
}) {
  const { t } = useTranslation();
  const jobs = outputs?.length ?? 0;
  const attempts = failures?.length ?? 0;
  if (!jobs && !attempts) return null;

  return (
    <details className="my-1.5 min-w-0 text-xs text-[var(--color-text-2)]">
      <summary className="w-fit max-w-full cursor-pointer rounded py-1 hover:text-[var(--color-text-1)]">
        {t('chat.jobProcess.title')}
        {!!jobs && <> · {t('chat.jobProcess.jobCount', undefined, { count: jobs })}</>}
        {!!attempts && <> · {t('chat.jobProcess.failureCount', undefined, { count: attempts })}</>}
      </summary>
      <div className="mt-1 space-y-2 border-l-2 border-[var(--color-fill-3)] pl-3">
        <JobExecutionDetailsContent outputs={outputs} failures={failures} />
      </div>
    </details>
  );
}
