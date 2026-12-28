import { useCallback, useMemo } from 'react';
import useApiClient from '@/utils/request';
import type { CreateManualConfigFileParams } from '@/app/cmdb/types/configFile';

export const useConfigFileApi = () => {
  const { get, del, post } = useApiClient();

  const queries = useMemo(
    () => ({
      getConfigFileList: (instance_uuid: string) =>
        get('/cmdb/api/config_file_versions/file_list/', { params: { instance_uuid } }),
      getConfigFileVersions: (instance_uuid: string, file_path: string) =>
        get('/cmdb/api/config_file_versions/', {
          params: { instance_uuid, file_path, page: 1, page_size: 20 },
        }),
      getConfigFileContent: (versionId: number, encoding = 'utf-8') =>
        get(`/cmdb/api/config_file_versions/${versionId}/content/`, { params: { encoding } }),
      getConfigFileDiff: (version_id_1: number, version_id_2: number) =>
        get('/cmdb/api/config_file_versions/diff/', {
          params: { version_id_1, version_id_2 },
        }),
    }),
    [get]
  );

  const createManualConfigFile = useCallback(
    (params: CreateManualConfigFileParams) =>
      post('/cmdb/api/config_file_versions/create_manual/', params),
    [post]
  );

  const deleteConfigFileVersion = useCallback(
    (versionId: number) => del(`/cmdb/api/config_file_versions/${versionId}/`),
    [del]
  );

  return useMemo(
    () => ({
      getConfigFileList: queries.getConfigFileList,
      getConfigFileVersions: queries.getConfigFileVersions,
      getConfigFileContent: queries.getConfigFileContent,
      getConfigFileDiff: queries.getConfigFileDiff,
      deleteConfigFileVersion,
      createManualConfigFile,
    }),
    [queries, createManualConfigFile, deleteConfigFileVersion]
  );
};
