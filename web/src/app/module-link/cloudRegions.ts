import type useApiClient from '@/utils/request';

export const listCloudRegions = (get: ReturnType<typeof useApiClient>['get']) =>
  get('/node_mgmt/api/cloud_region/');
