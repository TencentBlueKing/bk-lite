import { readAccountMode, readApiKeyMode, type AccountMode } from '../toolCredentialSlots';
import { instanceConfig, readFlag } from './instances';

export const jenkins = instanceConfig(
  'jenkins', 'Jenkins - ', ['jenkins_url', 'jenkins_username', 'jenkins_password'],
  (raw) => ({
    jenkins_url: String(raw.jenkins_url || ''),
    jenkins_username: String(raw.jenkins_username || ''),
    jenkins_password: String(raw.jenkins_password || ''),
  }),
);

export const kubernetes = instanceConfig(
  'kubernetes', 'Kubernetes - ', ['kubeconfig_data'],
  (raw) => ({ kubeconfig_data: String(raw.kubeconfig_data || '') }),
);

function verifyCerts(value: unknown) {
  if (typeof value === 'boolean') return value;
  if (typeof value === 'string') return !['false', '0', 'no', 'off'].includes(value.toLowerCase());
  return true;
}

export const elasticsearch = instanceConfig(
  'es', 'Elasticsearch - ', ['url', 'username', 'password', 'api_key'],
  (raw) => ({
    url: String(raw.url || ''),
    username: String(raw.username || ''),
    password: String(raw.password || ''),
    api_key: String(raw.api_key || ''),
    api_key_mode: readApiKeyMode(raw),
    ca_certs: String(raw.ca_certs || ''),
    client_cert: String(raw.client_cert || ''),
    client_key: String(raw.client_key || ''),
    verify_certs: verifyCerts(raw.verify_certs),
  }),
);

export const redis = instanceConfig(
  'redis', 'Redis - ',
  [
    'url', 'username', 'password', 'ssl', 'ssl_ca_path', 'ssl_keyfile',
    'ssl_certfile', 'ssl_cert_reqs', 'ssl_ca_certs', 'cluster_mode',
  ],
  (raw) => ({
    url: String(raw.url || ''),
    username: String(raw.username || ''),
    password: String(raw.password || ''),
    ssl: readFlag(raw.ssl),
    ssl_ca_path: String(raw.ssl_ca_path || ''),
    ssl_keyfile: String(raw.ssl_keyfile || ''),
    ssl_certfile: String(raw.ssl_certfile || ''),
    ssl_cert_reqs: String(raw.ssl_cert_reqs || ''),
    ssl_ca_certs: String(raw.ssl_ca_certs || ''),
    cluster_mode: readFlag(raw.cluster_mode),
    account_mode: readAccountMode(raw),
  }),
  // 新建实例和旧配置的字段写入顺序不同，保留原有序列化结果。
  () => ({
    url: '', account_mode: 'token' as AccountMode, username: '', password: '', ssl: false, ssl_ca_path: '',
    ssl_keyfile: '', ssl_certfile: '', ssl_cert_reqs: '', ssl_ca_certs: '', cluster_mode: false,
  }),
);
