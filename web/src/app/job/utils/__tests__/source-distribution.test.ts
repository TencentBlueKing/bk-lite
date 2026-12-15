import { describe, expect, it } from 'vitest';
import { previewPath, sourceOverlap, sourceReplay } from '../source-distribution';
import { sourceRows } from '../../components/source-pull-results';
import type { JobRecordFile } from '../../types';

const a = { key: '12', hostName: 'a', ipAddress: '10.0.0.5', cloudRegionId: 1, cloudRegion: 'dev', osType: 'linux', currentDriver: '' };
const b = { ...a, key: '13', hostName: 'b', cloudRegionId: 2 };
const file = (id: number, extra: Partial<JobRecordFile>): JobRecordFile => ({
  source_kind: 'target', source_target_id: id, group_by_source: false, name: 'file.txt', source_file_path: '/in/*.txt',
  bucket_name: '', size: 3, file_key: 'key', ...extra,
});

describe('source file distribution', () => {
  it('only removes same-host pairs and distinguishes regions', () => {
    expect(sourceOverlap([a], [b], 'target_manager')).toEqual({ blocked: false, skipped: 0 });
    expect(sourceOverlap([a], [a, b], 'target_manager')).toEqual({ blocked: true, skipped: 1 });
    expect(sourceOverlap([a, b], [a, b], 'target_manager')).toEqual({ blocked: false, skipped: 2 });
    expect(sourceOverlap([a, { ...a, key: 'alias' }], [a], 'node_manager')).toEqual({ blocked: true, skipped: 2 });
  });
  it('previews grouped and flat paths', () => {
    expect(previewPath('/out/', '/in/*.txt', [a, b], true)).toBe('/out/10.0.0.5_12/inspect.txt');
    expect(previewPath('C:\\out', 'C:\\in\\report.csv', [a, b], false)).toBe('C:\\out\\report.csv');
  });
  it('restores all sources, deduplicates glob matches, and keeps explicit false', () => {
    const files = [file(12, {}), file(12, { name: 'two.txt' }), file(13, { pull_error: 'Missing file', file_key: '' })];
    const replay = sourceReplay(files);
    expect(replay.hosts.map(h => h.key)).toEqual(['12', '13']);
    expect(replay.path).toBe('/in/*.txt');
    expect(replay.grouped).toBe(false);
    expect(sourceRows(files).map(r => [r.id, r.count, r.bytes, r.error])).toEqual([[13, 0, 0, 'Missing file'], [12, 2, 6, '']]);
  });
});
