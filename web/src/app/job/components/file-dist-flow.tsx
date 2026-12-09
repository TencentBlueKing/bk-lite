'use client';

import React from 'react';
import { FileTextOutlined, FolderOutlined, HddOutlined } from '@ant-design/icons';
import type { HostItem, TargetSourceType } from '@/app/job/components/host-selection-modal';
import { flowDirectoryPath, sameDistributionHost, sourceDirectoryNames, sourceOverlap } from '@/app/job/utils/source-distribution';
import { useTranslation } from '@/utils/i18n';

type FileSource = 'upload' | 'target';

export interface FileDistFlowProps {
  fileSource: FileSource;
  sourceHosts: HostItem[];
  selectedHosts: HostItem[];
  localFileNames: string[];
  sourceFilePath: string;
  grouped: boolean;
  targetPath: string;
  targetSource: TargetSourceType;
  showTitle?: boolean;
}

const focusField = (id: string) => {
  document.getElementById(id)?.scrollIntoView({ block: 'center', behavior: 'smooth' });
};

const bandClass = 'rounded-lg bg-[var(--color-fill-1)] px-3 py-3';
const cardClass = 'rounded-md border border-[var(--color-border-1)] bg-[var(--color-bg-1)] px-3 py-2';

const FlowArrow = () => (
  <div className="flex justify-center py-2 text-base leading-none text-[var(--color-primary)]" aria-hidden>
    ↓
  </div>
);

const FileDistFlow = ({
  fileSource,
  sourceHosts,
  selectedHosts,
  localFileNames,
  sourceFilePath,
  grouped,
  targetPath,
  targetSource,
  showTitle = true,
}: FileDistFlowProps) => {
  const { t } = useTranslation();
  const fromSource = fileSource === 'target';
  const blocked = fromSource && sourceOverlap(sourceHosts, selectedHosts, targetSource).blocked;
  const directoryNames = fromSource && grouped ? sourceDirectoryNames(sourceHosts) : [];
  const wildcard = fromSource && /[*?]/.test(sourceFilePath);
  const sourcePath = sourceFilePath.trim();
  const names = fromSource ? (sourcePath ? [sourcePath] : []) : localFileNames;
  const fileField = fromSource ? 'file-dist-source-path' : 'file-dist-files';
  const sourceField = fromSource ? 'file-dist-source' : 'file-dist-file-source';

  const receiving: { host: HostItem; directories: string[]; partial: boolean }[] = [];
  const excluded: HostItem[] = [];
  selectedHosts.forEach((host) => {
    if (!fromSource || sourceHosts.length === 0) {
      receiving.push({ host, directories: [], partial: false });
      return;
    }
    const directories: string[] = [];
    let partial = false;
    sourceHosts.forEach((source, index) => {
      if (sameDistributionHost(source, host, targetSource)) {
        partial = true;
        return;
      }
      if (grouped && !blocked) directories.push(flowDirectoryPath(targetPath, directoryNames[index]));
    });
    if (!sourceHosts.some((source) => !sameDistributionHost(source, host, targetSource))) {
      excluded.push(host);
      return;
    }
    receiving.push({ host, directories, partial });
  });

  return (
    <div className="flex h-full flex-col rounded-lg border border-[var(--color-border-1)] bg-[var(--color-bg-1)] p-5">
      {showTitle && (
        <div className="mb-3 flex items-baseline justify-between gap-3">
          <div className="text-sm font-medium text-[var(--color-text-1)]">{t('job.distFlowTitle')}</div>
          <button type="button" onClick={() => focusField('file-dist-target-source')} className="text-xs text-[var(--color-text-3)]">
            {t('job.targetSource')}
            {' · '}
            {targetSource === 'node_manager' ? t('job.nodeManager') : t('job.targetManager')}
          </button>
        </div>
      )}

      {fromSource && (
        <>
          <button type="button" onClick={() => focusField(sourceField)} className={`${bandClass} text-left`}>
            <div className="mb-2 text-xs font-medium text-[var(--color-text-2)]">{t('job.sourceTarget')}</div>
            {sourceHosts.length === 0 ? (
              <div className="text-sm text-[var(--color-text-3)]">{t('job.distFlowEmptySource')}</div>
            ) : (
              <div className="flex flex-col gap-2">
                {sourceHosts.map((host) => {
                  const canSend = !blocked && selectedHosts.some((dest) => !sameDistributionHost(host, dest, targetSource));
                  return (
                    <div key={host.key} className={`${cardClass} flex items-center gap-3`}>
                      <HddOutlined className="shrink-0 text-[var(--color-text-3)]" />
                      <span className="min-w-0 flex-1 truncate text-sm text-[var(--color-text-1)]">{host.hostName}</span>
                      <span className="shrink-0 font-mono text-xs text-[var(--color-text-3)]">{host.ipAddress}</span>
                      {canSend && (
                        <span className="shrink-0 rounded-full bg-[color-mix(in_srgb,var(--color-primary)_12%,transparent)] px-2 py-0.5 text-xs text-[var(--color-primary)]">
                          {t('job.distFlowSend')}
                        </span>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </button>
          <FlowArrow />
        </>
      )}

      <button type="button" onClick={() => focusField(fileField)} className={`${bandClass} text-left`}>
        <div className="mb-2 text-xs font-medium text-[var(--color-text-2)]">{t('job.distFlowFiles')}</div>
        {names.length === 0 ? (
          <div className="text-sm text-[var(--color-text-3)]">{t('job.distFlowNoFile')}</div>
        ) : (
          <div className={`${cardClass} flex items-center gap-3`}>
            <FileTextOutlined className="shrink-0 text-[var(--color-primary)]" />
            <div className="min-w-0 flex-1">
              {names.map((name, index) => (
                <div key={`${name}-${index}`} className="truncate font-mono text-sm text-[var(--color-text-1)]">{name}</div>
              ))}
            </div>
            <div className="shrink-0 text-xs text-[var(--color-text-3)]">
              {wildcard ? t('job.distFlowMatch') : t('job.distFlowCount').replace('{count}', String(names.length))}
            </div>
          </div>
        )}
      </button>

      <FlowArrow />

      <section className={bandClass}>
        <button type="button" onClick={() => focusField('file-dist-targets')} className="mb-2 text-left text-xs font-medium text-[var(--color-primary)]">
          {t('job.targetHost')}
        </button>
        {selectedHosts.length === 0 ? (
          <div className="text-sm text-[var(--color-text-3)]">{t('job.distFlowEmptyTargets')}</div>
        ) : (
          <div className="flex flex-col gap-2">
            {receiving.map((row) => (
              <div key={row.host.key} className={cardClass}>
                <div className="flex items-center gap-3">
                  <HddOutlined className="shrink-0 text-[var(--color-text-3)]" />
                  <span className="min-w-0 flex-1 truncate text-sm text-[var(--color-text-1)]">
                    {row.host.hostName}
                    <span className="ml-2 font-mono text-xs text-[var(--color-text-3)]">{row.host.ipAddress}</span>
                  </span>
                  {!blocked && (
                    <span className="shrink-0 rounded-full bg-[color-mix(in_srgb,var(--color-success)_12%,transparent)] px-2 py-0.5 text-xs text-[var(--color-success)]">
                      {t('job.distFlowReceive')}
                    </span>
                  )}
                </div>
                {row.directories.length > 0 && (
                  <button
                    type="button"
                    onClick={() => focusField('file-dist-group')}
                    className="mt-2 flex w-full items-start gap-2 border-t border-[var(--color-border-1)] pt-2 text-left"
                  >
                    <FolderOutlined className="mt-0.5 shrink-0 text-[var(--color-primary)]" />
                    <span className="min-w-0">
                      <span className="block text-xs font-medium text-[var(--color-primary)]">{t('job.distFlowDirectory')}</span>
                      {row.directories.map((directory, index) => (
                        <span key={`${directory}-${index}`} className="block truncate font-mono text-xs text-[var(--color-text-1)]" title={directory}>
                          {directory}
                        </span>
                      ))}
                    </span>
                  </button>
                )}
                {row.partial && (
                  <div className="mt-1 text-xs text-[var(--color-text-3)]">{t('job.distFlowSameSourceSkipped')}</div>
                )}
              </div>
            ))}
            {excluded.map((host) => (
              <div key={host.key} className={`${cardClass} flex items-center gap-3`}>
                <HddOutlined className="shrink-0 text-[var(--color-text-4)]" />
                <span className="min-w-0 flex-1 truncate text-sm text-[var(--color-text-3)]">
                  {host.hostName}
                  <span className="ml-2 font-mono text-xs text-[var(--color-text-4)]">{host.ipAddress}</span>
                </span>
                <span className="shrink-0 rounded-full bg-[var(--color-fill-1)] px-2 py-0.5 text-xs text-[var(--color-text-3)]">
                  {t('job.distFlowSkipped')}
                </span>
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
};

export default FileDistFlow;
