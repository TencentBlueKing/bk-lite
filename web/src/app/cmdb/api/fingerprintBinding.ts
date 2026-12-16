import useApiClient from '@/utils/request';

export const useFingerprintBindingApi = () => {
  const { get, post } = useApiClient();

  const getFingerprintBinding = (modelId: string) =>
    get('/cmdb/api/fingerprint_binding/', { params: { model_id: modelId } });

  const saveFingerprintBinding = (params: {
    model_id: string;
    attr_map: Record<string, string>;
    inst_name_template?: string;
  }) => post('/cmdb/api/fingerprint_binding/', params);

  return { getFingerprintBinding, saveFingerprintBinding };
};
