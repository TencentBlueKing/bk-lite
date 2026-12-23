import useApiClient from '@/utils/request';
import type {
  NodeMgmtSyncDisplayPayload,
  NodeMgmtSyncRowsPage,
  NodeMgmtSyncRun,
  NodeMgmtSyncTask,
} from '@/app/cmdb/types/autoDiscovery';

type NodeMgmtSyncTaskPatch = Partial<Pick<
  NodeMgmtSyncTask,
  'auto_sync_enabled' | 'auto_collect_enabled' | 'sync_interval_minutes' | 'collect_interval_minutes'
>>;

export const useNodeMgmtSyncApi = () => {
  const { get, post, put } = useApiClient();

  return {
    getNodeMgmtSyncTask: () =>
      get<NodeMgmtSyncTask>('/cmdb/api/node_mgmt_sync/task/'),
    updateNodeMgmtSyncTask: (params: NodeMgmtSyncTaskPatch) =>
      put<NodeMgmtSyncTask>('/cmdb/api/node_mgmt_sync/task/', params),
    getNodeMgmtSyncLatestRun: (params?: { run_type?: 'sync' | 'collect' }) =>
      get<NodeMgmtSyncRun>('/cmdb/api/node_mgmt_sync/task/latest_run/', { params }),
    getNodeMgmtSyncDisplay: () =>
      get<NodeMgmtSyncDisplayPayload>('/cmdb/api/node_mgmt_sync/task/display/'),
    getNodeMgmtSyncRows: (params: {
      run_id: number;
      bucket?: 'raw_data';
      page?: number;
      page_size?: number;
      search?: string;
    }) => get<NodeMgmtSyncRowsPage>('/cmdb/api/node_mgmt_sync/task/display/rows/', { params }),

    runNodeMgmtSync: () =>
      post<NodeMgmtSyncRun>('/cmdb/api/node_mgmt_sync/task/run_sync/'),
    runNodeMgmtCollect: () =>
      post<NodeMgmtSyncRun>('/cmdb/api/node_mgmt_sync/task/run_collect/'),
  };
};
