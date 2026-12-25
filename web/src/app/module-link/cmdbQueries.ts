import { useCallback } from 'react';
import useApiClient from '@/utils/request';

type Client = ReturnType<typeof useApiClient>;

export function useCmdbModelQueries(get: Client['get']) {
  const getModelList = useCallback((includeHidden?: boolean) =>
    get(`/cmdb/api/model/${includeHidden ? '?include_hidden=true' : ''}`), [get]);

  const getModelAssociations = (modelId: string) =>
    get(`/cmdb/api/model/${modelId}/association/`);

  return { getModelList, getModelAssociations };
}

export function useCmdbInstanceQueries(get: Client['get'], post: Client['post']) {
  const searchInstances = useCallback((params: unknown) =>
    post('/cmdb/api/instance/search/', params), [post]);

  const getInstanceDetail = useCallback((instUuid: string) =>
    get(`/cmdb/api/instance/${instUuid}/`), [get]);

  return { searchInstances, getInstanceDetail };
}

export function useCmdbTopologyQueries() {
  const { get, post } = useApiClient();
  const models = useCmdbModelQueries(get);
  const instances = useCmdbInstanceQueries(get, post);
  return { ...models, ...instances };
}
