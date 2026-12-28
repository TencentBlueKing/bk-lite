import type { AxiosRequestConfig } from 'axios';
import type useApiClient from '@/utils/request';

type Client = ReturnType<typeof useApiClient>;

// 保留 await 边界，客户端同步抛错也以 Promise 拒绝返回。
export function bindPost<Body, Result = any>(post: Client['post'], url: string) {
  return async (body: Body): Promise<Result> => await post<Result>(url, body);
}

export function bindQuery<Params, Result = any>(get: Client['get'], url: string) {
  return async (params: Params): Promise<Result> => await get<Result>(url, { params });
}

// 列表允许省略筛选条件。调用方的 config 仍可覆盖 params。
export function bindList<Params, Result = any>(get: Client['get'], url: string) {
  return async (params: Partial<Params> = {}, config?: AxiosRequestConfig): Promise<Result> =>
    await get<Result>(url, { params, ...config });
}

export function bindUpdate<Id, Body, Result = any>(update: Client['put'] | Client['patch'], base: string) {
  return async (id: Id, body: Body): Promise<Result> => await update<Result>(`${base}${id}/`, body);
}

export function bindDelete<Id, Result = any>(del: Client['del'], base: string) {
  return async (id: Id): Promise<Result> => await del<Result>(`${base}${id}/`);
}
