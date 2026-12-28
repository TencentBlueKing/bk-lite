import type { AxiosRequestConfig } from 'axios';
import type useApiClient from '@/utils/request';

type Client = ReturnType<typeof useApiClient>;
export type JobTemplateKind = 'script' | 'playbook';

interface TemplateOption {
  id: number;
  name: string;
}

interface TemplateDetail extends TemplateOption {
  params?: {
    name: string;
    description?: string;
    default?: string;
    is_encrypted?: boolean;
    is_required?: boolean;
  }[];
}

export const listJobTemplates = async <T extends TemplateOption = TemplateOption>(
  get: Client['get'], kind: JobTemplateKind, params: object = {}, config?: AxiosRequestConfig,
) => get<{ count: number; items: T[] }>(`/job_mgmt/api/${kind}/`, { params, ...config });

export const getJobTemplate = async <T extends TemplateDetail = TemplateDetail>(
  get: Client['get'], kind: JobTemplateKind, id: number, config?: AxiosRequestConfig,
) => get<T>(`/job_mgmt/api/${kind}/${id}/`, config);

export async function uploadJobFile(post: Client['post'], file: File) {
  const data = new FormData();
  data.append('file', file);
  return post<{ id: number; original_name: string; file_key: string; file_size: number; created_at: string }>(
    '/job_mgmt/api/distribution_file/upload/', data,
    { headers: { 'Content-Type': 'multipart/form-data' } },
  );
}
