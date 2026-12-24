import { describe, expect, it } from 'vitest';
import { accessCheckDetailText, inAccessCheckScope } from '../accessCheckScope';

describe('access check scope', () => {
  it('includes saved tasks except kubernetes and ip discovery', () => {
    expect(inAccessCheckScope({ model_id: 'host', task_type: 'job' })).toBe(true);
    expect(inAccessCheckScope({ model_id: 'ssl_cer', task_type: 'protocol' })).toBe(true);
    expect(inAccessCheckScope({ model_id: 'mysql', task_type: 'custom_script' })).toBe(true);
    expect(inAccessCheckScope({ model_id: 'physcial_server', task_type: 'protocol' })).toBe(true);
    expect(inAccessCheckScope({ model_id: 'highgo', task_type: 'protocol' })).toBe(true);
    expect(inAccessCheckScope({ model_id: 'ibm_storwize', task_type: 'protocol' })).toBe(true);
    expect(inAccessCheckScope({ model_id: 'k8s', task_type: 'k8s' })).toBe(false);
    expect(inAccessCheckScope({ model_id: 'ip', task_type: 'ip' })).toBe(false);
    expect(inAccessCheckScope({ model_id: 'ip_discovery', task_type: 'protocol' })).toBe(false);
    expect(inAccessCheckScope({ model_id: 'mysql', task_type: 'ip' })).toBe(false);
  });

  it('shows a fallback when the detail code has no translation', () => {
    const translate = (key: string, fallback = '') => {
      if (key === 'Collection.accessCheck.tls_handshake_failed') return '握手失败';
      if (key === 'Collection.accessCheck.unknownDetail') return '未能判定具体原因';
      return fallback;
    };
    expect(accessCheckDetailText('tls_handshake_failed', translate)).toBe('握手失败');
    expect(accessCheckDetailText('aliyun_connection_failed', translate)).toBe('未能判定具体原因');
    expect(accessCheckDetailText('', translate)).toBe('');
  });
});
