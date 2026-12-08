'use client';

import React from 'react';
import type { HostItem } from '@/app/job/components/host-selection-modal';
import { flowCreatedDirectory } from '@/app/job/utils/source-distribution';
import { useTranslation } from '@/utils/i18n';

type FileSource = 'upload' | 'target';

export interface FileDistFlowProps {
  fileSource: FileSource;
  sourceHosts: HostItem[];
  selectedHosts: HostItem[];
  localFileNames: string[];
  sourceFilePath: string;
  grouped: boolean;
  showTitle?: boolean;
}

const focusField = (id: string) => {
  document.getElementById(id)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
};

const Arrow = () => (
  <div className="flex justify-center text-xs leading-none text-[var(--color-text-3)]" aria-hidden>
    ↓
  </div>
);

const NodeButton = ({
  fieldId,
  title,
  children,
}: {
  fieldId: string;
  title: string;
  children: React.ReactNode;
}) => (
  <button
    type="button"
    onClick={() => focusField(fieldId)}
    className="w-full rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg-2)] px-3 py-2 text-left"
  >
    <div className="text-xs text-[var(--color-text-3)]">{title}</div>
    {children}
  </button>
);

const FileDistFlow = ({
  fileSource,
  sourceHosts,
  selectedHosts,
  localFileNames,
  sourceFilePath,
  grouped,
  showTitle = true,
}: FileDistFlowProps) => {
  const { t } = useTranslation();
  const showSource = fileSource === 'target' && sourceHosts.length > 0;
  const directory = fileSource === 'target' ? flowCreatedDirectory(sourceHosts, grouped) : '';
  const fileName = sourceFilePath.split(/[/\\]/).filter(Boolean).pop() || '';
  const names = fileSource === 'target' ? (fileName ? [fileName] : []) : localFileNames;
  const countLabel = t('job.distFlowCount').replace('{count}', String(names.length));

  return (
    <div className="rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg-1)] p-4">
      {showTitle && (
        <div className="mb-3 text-sm font-medium text-[var(--color-text-1)]">{t('job.distFlowTitle')}</div>
      )}
      <div className="flex flex-col gap-2">
        {showSource && (
          <>
            <NodeButton fieldId="file-dist-source" title={t('job.sourceTarget')}>
              <div className="max-h-24 overflow-y-auto text-sm text-[var(--color-text-1)]">
                {sourceHosts.map((host) => (
                  <div key={host.key} className="truncate">{host.hostName} {host.ipAddress}</div>
                ))}
              </div>
            </NodeButton>
            <Arrow />
          </>
        )}
        <NodeButton
          fieldId={fileSource === 'target' ? 'file-dist-source-path' : 'file-dist-files'}
          title={t('job.distFlowFiles')}
        >
          <div className="truncate text-sm text-[var(--color-text-1)]">
            {names.join('、') || t('job.distFlowNoFile')}
          </div>
          <div className="text-xs text-[var(--color-text-3)]">{countLabel}</div>
        </NodeButton>
        {directory ? (
          <>
            <Arrow />
            <NodeButton fieldId="file-dist-group" title={t('job.distFlowDirectory')}>
              <div className="truncate font-mono text-sm text-[var(--color-text-1)]">{directory}</div>
            </NodeButton>
          </>
        ) : null}
        <Arrow />
        <NodeButton fieldId="file-dist-targets" title={t('job.distFlowTargets')}>
          <div className="max-h-40 overflow-y-auto text-sm text-[var(--color-text-1)]">
            {selectedHosts.length ? selectedHosts.map((host) => (
              <div key={host.key} className="truncate">{host.hostName} {host.ipAddress}</div>
            )) : (
              <div className="text-[var(--color-text-3)]">{t('job.distFlowEmptyTargets')}</div>
            )}
          </div>
        </NodeButton>
      </div>
    </div>
  );
};

export default FileDistFlow;
