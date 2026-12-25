import useApiClient from '@/utils/request';

export const channelQuery = (get: ReturnType<typeof useApiClient>['get']) =>
  async (params: unknown) => get('/system_mgmt/channel/', { params });

export function useNotificationChannels() {
  const { get } = useApiClient();
  return { getChannelData: channelQuery(get) };
}
