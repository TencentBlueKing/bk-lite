import type { HostItem, TargetSourceType } from '../components/host-selection-modal';
import type { JobRecordFile } from '../types';

export function sourceOverlap(sources: HostItem[], destinations: HostItem[], selector: TargetSourceType) {
  const same = (s: HostItem, d: HostItem) => (selector === 'target_manager' && s.key === d.key)
    || (!!s.ipAddress && s.ipAddress === d.ipAddress && (d.cloudRegionId == null || s.cloudRegionId === d.cloudRegionId));
  const skipped = sources.reduce((n, s) => n + destinations.filter(d => same(s, d)).length, 0);
  const blocked = skipped > 0 && (sources.length === 1 || skipped === sources.length * destinations.length);
  return { skipped, blocked };
}

export function sourceReplay(files: JobRecordFile[]) {
  const markers = files.filter(f => f.source_kind === 'target' && f.source_target_id);
  const unique = Array.from(new Map(markers.map(f => [f.source_target_id, f])).values());
  return {
    hosts: unique.map(f => ({
      key: String(f.source_target_id), hostName: f.source_target_name || '', ipAddress: f.source_target_ip || '',
      cloudRegion: '-', cloudRegionId: f.source_region_id, osType: '-', currentDriver: '-',
    })),
    path: markers[0]?.source_file_path || '',
    grouped: markers[0]?.group_by_source,
  };
}

export function previewPath(root: string, path: string, sources: HostItem[], grouped: boolean) {
  const first = sources[0];
  const name = (s: HostItem) => {
    const clean = (s.ipAddress || s.hostName).replace(/[<>:"/\\|?*{\p{Cc}]/gu, '_').slice(0, 200).replace(/^[ .]+|[ .]+$/g, '') || s.key;
    return /^(con|prn|aux|nul|com[1-9]|lpt[1-9])(\..*)?$/i.test(clean) ? `_${clean}` : clean;
  };
  const dir = first ? name(first) : '10.0.0.5';
  let suffix = first && sources.filter(s => name(s).toLowerCase() === dir.toLowerCase()).length > 1 ? `_${first.key}` : '';
  if (suffix) {
    const names = sources.map(s => name(s).toLowerCase());
    while (names.filter(n => n === (dir + suffix).toLowerCase()).length === 1) suffix += '_';
  }
  const file = (path.split(/[/\\]/).pop() || 'inspect.html').replace(/\*/g, 'inspect').replace(/\?/g, '1');
  const separator = root.includes('\\') ? '\\' : '/';
  return [(root || '/data/reports').replace(/[/\\]+$/, ''), ...(grouped ? [dir + suffix] : []), file].join(separator);
}

/** 图上只在多源且按源分组时画出新建目录，目录名与路径预览同一套规则。 */
export function flowCreatedDirectory(sources: HostItem[], grouped: boolean) {
  if (!grouped || sources.length < 2) return '';
  const sample = previewPath('/data/reports', '/tmp/file.log', sources, true);
  const parts = sample.split('/').filter(Boolean);
  return parts.length >= 3 ? parts[parts.length - 2] : '';
}
