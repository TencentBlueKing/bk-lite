'use client';

import React from 'react';
import type { HostItem, TargetSourceType } from '@/app/job/components/host-selection-modal';
import { flowDirectoryPath, sameDistributionHost, sourceDirectoryNames } from '@/app/job/utils/source-distribution';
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

const cardClass = 'rounded-[6px] border border-[#eaecf0] bg-white px-3 py-2 text-left';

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
  const showSource = fileSource === 'target' && sourceHosts.length > 0;
  const showDirectory = showSource && grouped;
  const directoryNames = showDirectory ? sourceDirectoryNames(sourceHosts) : [];
  const wildcard = fileSource === 'target' && /[*?]/.test(sourceFilePath);
  const fileName = sourceFilePath.split(/[/\\]/).filter(Boolean).pop() || '';
  const names = fileSource === 'target' ? (fileName ? [fileName] : []) : localFileNames;
  const fileField = fileSource === 'target' ? 'file-dist-source-path' : 'file-dist-files';

  const receiving: { host: HostItem; directories: string[]; skipped: boolean }[] = [];
  const excluded: HostItem[] = [];
  selectedHosts.forEach((host) => {
    if (!showSource) {
      receiving.push({ host, directories: [], skipped: false });
      return;
    }
    const directories: string[] = [];
    let skipped = false;
    sourceHosts.forEach((source, index) => {
      if (sameDistributionHost(source, host, targetSource)) {
        skipped = true;
        return;
      }
      if (showDirectory) directories.push(flowDirectoryPath(targetPath, directoryNames[index]));
    });
    if (!sourceHosts.some((source) => !sameDistributionHost(source, host, targetSource))) {
      excluded.push(host);
      return;
    }
    receiving.push({ host, directories, skipped: showDirectory && skipped });
  });

  return (
    <div className="rounded-[6px] border border-[#eaecf0] bg-white p-4">
      {showTitle && (
        <div className="mb-3 text-sm font-medium text-[var(--color-text-1)]">{t('job.distFlowTitle')}</div>
      )}
      <div className="flex flex-col gap-2">
        {showSource && (
          <button type="button" onClick={() => focusField('file-dist-source')} className={`w-full ${cardClass}`}>
            <div className="text-xs text-[var(--color-text-3)]">{t('job.sourceTarget')}</div>
            <div className="max-h-24 overflow-y-auto text-sm text-[var(--color-text-1)]">
              {sourceHosts.map((host) => (
                <div key={host.key} className="truncate">{host.hostName} {host.ipAddress}</div>
              ))}
            </div>
          </button>
        )}

        <div className="flex items-center gap-2">
          <div className="flex h-8 w-3 shrink-0 flex-col items-center text-[var(--color-text-3)]" aria-hidden>
            <div className="w-px flex-1 bg-[#eaecf0]" />
            <span className="text-xs leading-none">↓</span>
          </div>
          <button type="button" onClick={() => focusField(fileField)} className={`min-w-0 max-w-full ${cardClass}`}>
            <div className="text-xs text-[var(--color-text-3)]">{t('job.distFlowFiles')}</div>
            {names.length === 0 ? (
              <div className="text-sm text-[var(--color-text-3)]">{t('job.distFlowNoFile')}</div>
            ) : (
              <>
                <div className="max-h-[72px] overflow-y-auto text-sm text-[var(--color-text-1)]">
                  {names.map((name, index) => (
                    <div key={`${name}-${index}`} className="truncate">{name}</div>
                  ))}
                </div>
                <div className="text-xs text-[var(--color-text-3)]">
                  {wildcard ? t('job.distFlowMatch') : t('job.distFlowCount').replace('{count}', String(names.length))}
                </div>
              </>
            )}
          </button>
        </div>

        {selectedHosts.length === 0 ? (
          <button type="button" onClick={() => focusField('file-dist-targets')} className="w-full rounded-[6px] border border-dashed border-[#eaecf0] bg-white px-3 py-2 text-left text-sm text-[var(--color-text-3)]">
            {t('job.distFlowEmptyTargets')}
          </button>
        ) : (
          <div className="flex max-h-60 flex-col gap-2 overflow-y-auto">
            {receiving.map((row) => (
              <div key={row.host.key} className="flex items-stretch gap-2">
                <button type="button" onClick={() => focusField('file-dist-targets')} className={`min-w-0 flex-1 ${cardClass}`}>
                  <div className="text-xs text-[var(--color-text-3)]">{t('job.distFlowTargets')}</div>
                  <div className="truncate text-sm text-[var(--color-text-1)]">{row.host.hostName} {row.host.ipAddress}</div>
                </button>
                {row.directories.length > 0 && (
                  <button type="button" onClick={() => focusField('file-dist-group')} className="min-w-0 flex-1 rounded-[6px] border border-[#eaecf0] bg-[#f7f8fa] px-3 py-2 text-left">
                    <div className="text-xs text-[var(--color-text-3)]">{t('job.distFlowDirectory')}</div>
                    <div className="max-h-12 overflow-y-auto font-mono text-xs text-[var(--color-text-1)]">
                      {row.directories.map((directory, index) => (
                        <div key={`${directory}-${index}`} className="truncate" title={directory}>{directory}</div>
                      ))}
                    </div>
                    {row.skipped && (
                      <div className="text-xs text-[var(--color-text-3)]">{t('job.distFlowSameSourceSkipped')}</div>
                    )}
                  </button>
                )}
              </div>
            ))}
            {excluded.map((host) => (
              <div key={host.key} className="text-xs text-[var(--color-text-3)]">
                {host.hostName} {host.ipAddress} · {t('job.distFlowHostExcluded')}
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

export default FileDistFlow;
