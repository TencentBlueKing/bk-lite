import type { HostItem, TargetSourceType } from '../components/host-selection-modal';
import type { JobRecordFile } from '../types';

export function sameDistributionHost(source: HostItem, destination: HostItem, selector: TargetSourceType) {
  return (selector === 'target_manager' && source.key === destination.key)
    || (!!source.ipAddress && source.ipAddress === destination.ipAddress && (destination.cloudRegionId == null || source.cloudRegionId === destination.cloudRegionId));
}

export function sourceOverlap(sources: HostItem[], destinations: HostItem[], selector: TargetSourceType) {
  const skipped = sources.reduce((n, s) => n + destinations.filter(d => sameDistributionHost(s, d, selector)).length, 0);
  const blocked = skipped > 0 && (sources.length === 1 || skipped === sources.length * destinations.length);
  return { skipped, blocked };
}

const replayKey = (file: JobRecordFile) => {
  if (file.source_node_id) return String(file.source_node_id);
  if (file.source_target_id != null && String(file.source_target_id) !== '') return String(file.source_target_id);
  return '';
};

export function sourceReplay(files: JobRecordFile[]) {
  const markers = files.filter(f => f.source_kind === 'target' && replayKey(f));
  const unique = Array.from(new Map(markers.map(f => [replayKey(f), f])).values());
  return {
    hosts: unique.map(f => ({
      key: replayKey(f), hostName: f.source_target_name || '', ipAddress: f.source_target_ip || '',
      cloudRegion: '-', cloudRegionId: f.source_region_id, osType: '-', currentDriver: '-',
    })),
    path: markers[0]?.source_file_path || '',
    grouped: markers[0]?.group_by_source,
  };
}

function sourceDirLabel(host: HostItem) {
  const clean = (host.ipAddress || host.hostName).replace(/[<>:"/\\|?*{\p{Cc}]/gu, '_').slice(0, 200).replace(/^[ .]+|[ .]+$/g, '') || host.key;
  return /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i.test(clean) ? `_${clean}` : clean;
}

/** 每台源的子目录名，规则与路径预览、服务端 _directory 相同。重名时按 key 加后缀。 */
export function sourceDirectoryNames(sources: HostItem[]) {
  const labels = sources.map(sourceDirLabel);
  const counts = new Map<string, number>();
  labels.forEach((label) => {
    const key = label.toLowerCase();
    counts.set(key, (counts.get(key) || 0) + 1);
  });
  const used = new Set<string>();
  labels.forEach((label) => {
    if (counts.get(label.toLowerCase()) === 1) used.add(label.toLowerCase());
  });
  return sources.map((source, index) => {
    let name = labels[index];
    if ((counts.get(name.toLowerCase()) || 0) > 1) {
      name = `${name}_${source.key}`;
      while (used.has(name.toLowerCase())) name += '_';
      used.add(name.toLowerCase());
    }
    return name;
  });
}

/** 目标路径空着时只留子目录名。反斜杠路径用反斜杠拼接。 */
export function flowDirectoryPath(root: string, directory: string) {
  const base = (root || '').trim().replace(/[/\\]+$/, '');
  if (!directory) return base;
  if (!base) return directory;
  const separator = base.includes('\\') ? '\\' : '/';
  return `${base}${separator}${directory}`;
}

export function previewPath(root: string, path: string, sources: HostItem[], grouped: boolean) {
  const first = sources[0];
  const dir = first ? sourceDirLabel(first) : '10.0.0.5';
  let suffix = first && sources.filter(s => sourceDirLabel(s).toLowerCase() === dir.toLowerCase()).length > 1 ? `_${first.key}` : '';
  if (suffix) {
    const names = sources.map(s => sourceDirLabel(s).toLowerCase());
    while (names.filter(n => n === (dir + suffix).toLowerCase()).length === 1) suffix += '_';
  }
  const file = (path.split(/[/\\]/).pop() || 'inspect.html').replace(/\*/g, 'inspect').replace(/\?/g, '1');
  const separator = root.includes('\\') ? '\\' : '/';
  const base = (root || '').trim().replace(/[/\\]+$/, '');
  return [base, ...(grouped ? [dir + suffix] : []), file].filter(Boolean).join(separator);
}
