import { describe, expect, it } from 'vitest';
import { replayTemplateParamFields } from '../execution-record';
import { readStoredDraft, recordBackHref, recordDetailHref, submitEntry, isNamedDraft, isPlainRecord } from '../record-return';

describe('执行记录返回', () => {
  it('按入口回到原页面，没有入口时回到列表', () => {
    expect(recordBackHref('quick-exec', '/job/execution/job-record')).toBe('/job/execution/quick-exec?restore=1');
    expect(recordBackHref('file-dist', '/job/execution/job-record')).toBe('/job/execution/file-dist?restore=1');
    expect(recordBackHref('home', '/job/execution/job-record')).toBe('/job/home');
    expect(recordBackHref('script-library', '/job/execution/job-record')).toBe('/job/template/script-library');
    expect(recordBackHref('playbook-library', '/job/execution/job-record')).toBe('/job/template/playbook-library');
    expect(recordBackHref(null, '/job/execution/job-record?scheduled_task=3')).toBe('/job/execution/job-record?scheduled_task=3');
    expect(recordBackHref('cron-task', '/job/execution/job-record', '9')).toBe('/job/execution/cron-task?records=9');
    expect(readStoredDraft('{"jobName":"a"}', isNamedDraft)).toEqual({ jobName: 'a' });
    expect(readStoredDraft('{}', isNamedDraft)).toBeNull();
    expect(readStoredDraft('[]', isPlainRecord)).toBeNull();
    expect(readStoredDraft('not-json', isPlainRecord)).toBeNull();
  });

  it('模版库入口会带到执行记录，其它提交记成快速执行', () => {
    expect(submitEntry('script-library')).toBe('script-library');
    expect(submitEntry('playbook-library')).toBe('playbook-library');
    expect(submitEntry(null)).toBe('quick-exec');
    expect(recordDetailHref(8, 'home')).toBe('/job/execution/job-record?id=8&from=home');
    expect(recordDetailHref(8, 'quick-exec')).toBe('/job/execution/job-record?id=8&from=quick-exec');
  });

  it('脚本库的位置参数按参数名回填', () => {
    expect(replayTemplateParamFields("'prod' '7'", [{ name: 'env' }, { name: 'days' }])).toEqual({
      param_env: 'prod',
      param_days: '7',
    });
    expect(replayTemplateParamFields('{"env":"prod","days":"7"}', [{ name: 'env' }])).toEqual({
      param_env: 'prod',
      param_days: '7',
    });
  });
});
