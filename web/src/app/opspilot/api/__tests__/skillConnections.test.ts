import { beforeEach, expect, it, vi } from 'vitest';
import { useSkillApi } from '../skill';

const post = vi.hoisted(() => vi.fn());
vi.mock('@/utils/request', () => ({ default: () => ({ post }) }));
beforeEach(() => { post.mockReset(); });

it.each([
  ['testMysqlConnection', 'mysql'],
  ['testMssqlConnection', 'mssql'],
  ['testPostgresConnection', 'postgres'],
  ['testOracleConnection', 'oracle'],
  ['testRedisConnection', 'redis'],
  ['testEsConnection', 'es'],
  ['testJenkinsConnection', 'jenkins'],
  ['testKubernetesConnection', 'kubernetes'],
  ['testAdConnection', 'ad'],
] as const)('%s keeps the endpoint, payload and error identity', async (method, path) => {
  const api = useSkillApi();
  const row = { id: 'test-instance' } as Parameters<(typeof api)[typeof method]>[0];
  const test = api[method] as (value: typeof row) => Promise<void>;
  post.mockResolvedValueOnce({ ok: true });
  await expect(test(row)).resolves.toBeUndefined();
  expect(post).toHaveBeenCalledExactlyOnceWith(`/opspilot/model_provider_mgmt/skill_tools/test_${path}_connection/`, row);
  expect(post.mock.calls[0][1]).toBe(row);
  const failure = new Error('offline');
  post.mockRejectedValueOnce(failure);
  await expect(test(row)).rejects.toBe(failure);
});
