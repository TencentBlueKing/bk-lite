import { renderHook } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { useConfigFileApi } from '../configFile';
import { useCustomReportingApi } from '../customReporting';
import { useScanApi } from '../scan';
import { useSceneViewApi } from '../sceneView';

const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), del: vi.fn(), put: vi.fn() }));
vi.mock('@/utils/request', () => ({ default: () => ({ ...client }) }));

it('切换写入客户端只更新相应动作，保留扫描命中范围和场景导出配置', () => {
  const hook = renderHook(() => ({
    files: useConfigFileApi(),
    tasks: useCustomReportingApi(),
    scan: useScanApi(),
    scenes: useSceneViewApi(),
  }));
  const initial = hook.result.current;
  hook.rerender();
  expect(hook.result.current.files).toBe(initial.files);
  expect(hook.result.current.tasks).toBe(initial.tasks);
  expect(hook.result.current.scan.pushMonitor).toBe(initial.scan.pushMonitor);
  expect(hook.result.current.scenes.saveAsSceneView).toBe(initial.scenes.saveAsSceneView);

  const previous = client.post;
  client.post = vi.fn();
  try {
    hook.rerender();
    const { scan, tasks, scenes, files } = hook.result.current;
    expect(scan.getScanHits).toBe(initial.scan.getScanHits);
    expect(tasks.getStats).toBe(initial.tasks.getStats);
    expect(scenes.deleteSceneView).toBe(initial.scenes.deleteSceneView);
    expect(files.getConfigFileDiff).toBe(initial.files.getConfigFileDiff);
    expect(files.createManualConfigFile).not.toBe(initial.files.createManualConfigFile);
    scan.writeCmdbAndGenerateCollect(14, [3, 7]);
    scan.rematchSoid(14, 'host', []);
    tasks.rotateCredential(3, 10);
    scenes.exportSceneView(9);
    expect(previous).not.toHaveBeenCalled();
    expect(client.post.mock.calls).toEqual([
      ['/cmdb/api/scan/executions/14/write_cmdb_and_generate_collect/', { hit_ids: [3, 7] }],
      ['/cmdb/api/scan/executions/14/rematch_soid/', { soid: 'host' }],
      ['/cmdb/api/custom_reporting/tasks/3/rotate_credential/', { credential_id: 10 }],
      ['/cmdb/api/scene_views/9/export/', {}, { responseType: 'blob' }],
    ]);
  } finally {
    client.post = previous;
    hook.unmount();
  }
});
