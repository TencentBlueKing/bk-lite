import type useApiClient from '@/utils/request';

// 仅绑定固定地址并原样提交请求体。保留异步边界，让同步异常也以 Promise 拒绝返回。
export function bindPost<Body, Result = any>(
  post: ReturnType<typeof useApiClient>['post'],
  url: string,
) {
  return async (body: Body): Promise<Result> => await post<Result>(url, body);
}
