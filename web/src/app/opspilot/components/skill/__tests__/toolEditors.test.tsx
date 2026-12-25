import React, { act, createRef } from 'react';
import '@ant-design/v5-patch-for-react-19';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import ElasticsearchToolEditor from '../elasticsearchToolEditor';
import JenkinsToolEditor from '../jenkinsToolEditor';
import KubernetesToolEditor from '../kubernetesToolEditor';
import MssqlToolEditor from '../mssqlToolEditor';
import MysqlToolEditor from '../mysqlToolEditor';
import OracleToolEditor from '../oracleToolEditor';
import PostgresToolEditor from '../postgresToolEditor';
import RedisToolEditor from '../redisToolEditor';
import ActiveDirectoryToolEditor from '../activeDirectoryToolEditor';
import { parseRedisToolConfig } from '../redisToolEditor';
import type { ToolVariable } from '@/app/opspilot/types/tool';

vi.mock('@/utils/i18n', () => ({
  useTranslation: () => ({ t: (key: string) => key }),
}));

const { skillApiMocks } = vi.hoisted(() => ({
  skillApiMocks: {
    testRedisConnection: vi.fn().mockResolvedValue(undefined),
    testMysqlConnection: vi.fn().mockResolvedValue(undefined),
    testPostgresConnection: vi.fn().mockResolvedValue(undefined),
    testOracleConnection: vi.fn().mockResolvedValue(undefined),
    testMssqlConnection: vi.fn().mockResolvedValue(undefined),
    testEsConnection: vi.fn().mockResolvedValue(undefined),
    testJenkinsConnection: vi.fn().mockResolvedValue(undefined),
    testKubernetesConnection: vi.fn().mockResolvedValue(undefined),
    testAdConnection: vi.fn().mockResolvedValue(undefined),
  },
}));

vi.mock('@/app/opspilot/api/skill', () => ({ useSkillApi: () => skillApiMocks }));

vi.mock('@/components/credential-picker', () => ({
  default: () => <div data-testid="credential-picker" />,
}));

vi.mock('@/app/opspilot/components/opspilot-tool-editor/tool-connection-status-tag', () => ({
  default: ({ status }: { status: string }) => <span data-testid="connection-status">{status}</span>,
}));

interface SaveHandle {
  save: () => boolean;
}

interface EditorProps {
  initialKwargs: ToolVariable[];
  onSave: (kwargs: ToolVariable[]) => void;
}

type EditorComponent = React.ForwardRefExoticComponent<EditorProps & React.RefAttributes<SaveHandle>>;

interface EditorCase {
  name: string;
  Component: EditorComponent;
  instancesKey: string;
  defaultInstanceIdKey?: string;
  instance: Record<string, unknown>;
  trimmedField: string;
  trimmedValue: string;
  testButton: string;
  testMethod: keyof typeof skillApiMocks;
}

const editorCases: EditorCase[] = [
  {
    name: 'Redis', Component: RedisToolEditor, instancesKey: 'redis_instances',
    defaultInstanceIdKey: 'redis_default_instance_id',
    instance: { id: 'redis-1', name: ' Redis Production ', url: ' redis://localhost:6379 ' },
    trimmedField: 'url', trimmedValue: 'redis://localhost:6379',
    testButton: 'tool.redis.testConnection', testMethod: 'testRedisConnection',
  },
  {
    name: 'MySQL', Component: MysqlToolEditor, instancesKey: 'mysql_instances',
    defaultInstanceIdKey: 'mysql_default_instance_id',
    instance: { id: 'mysql-1', name: ' MySQL Production ', host: ' mysql.local ' },
    trimmedField: 'host', trimmedValue: 'mysql.local',
    testButton: 'tool.mysql.testConnection', testMethod: 'testMysqlConnection',
  },
  {
    name: 'PostgreSQL', Component: PostgresToolEditor, instancesKey: 'postgres_instances',
    defaultInstanceIdKey: 'postgres_default_instance_id',
    instance: { id: 'postgres-1', name: ' PostgreSQL Production ', host: ' postgres.local ' },
    trimmedField: 'host', trimmedValue: 'postgres.local',
    testButton: 'tool.postgres.testConnection', testMethod: 'testPostgresConnection',
  },
  {
    name: 'Oracle', Component: OracleToolEditor, instancesKey: 'oracle_instances',
    defaultInstanceIdKey: 'oracle_default_instance_id',
    instance: { id: 'oracle-1', name: ' Oracle Production ', host: ' oracle.local ' },
    trimmedField: 'host', trimmedValue: 'oracle.local',
    testButton: 'tool.oracle.testConnection', testMethod: 'testOracleConnection',
  },
  {
    name: 'MSSQL', Component: MssqlToolEditor, instancesKey: 'mssql_instances',
    defaultInstanceIdKey: 'mssql_default_instance_id',
    instance: { id: 'mssql-1', name: ' MSSQL Production ', host: ' mssql.local ' },
    trimmedField: 'host', trimmedValue: 'mssql.local',
    testButton: 'tool.mssql.testConnection', testMethod: 'testMssqlConnection',
  },
  {
    name: 'Elasticsearch', Component: ElasticsearchToolEditor, instancesKey: 'es_instances',
    defaultInstanceIdKey: 'es_default_instance_id',
    instance: { id: 'es-1', name: ' Elasticsearch Production ', url: ' http://es.local:9200 ' },
    trimmedField: 'url', trimmedValue: 'http://es.local:9200',
    testButton: 'tool.elasticsearch.testConnection', testMethod: 'testEsConnection',
  },
  {
    name: 'Jenkins', Component: JenkinsToolEditor, instancesKey: 'jenkins_instances',
    defaultInstanceIdKey: 'jenkins_default_instance_id',
    instance: { id: 'jenkins-1', name: ' Jenkins Production ', jenkins_url: ' http://jenkins.local ' },
    trimmedField: 'jenkins_url', trimmedValue: 'http://jenkins.local',
    testButton: 'tool.jenkins.testConnection', testMethod: 'testJenkinsConnection',
  },
  {
    name: 'Kubernetes', Component: KubernetesToolEditor, instancesKey: 'kubernetes_instances',
    instance: { id: 'kubernetes-1', name: ' Kubernetes Production ', kubeconfig_data: ' apiVersion: v1\nclusters: [] ' },
    trimmedField: 'kubeconfig_data', trimmedValue: 'apiVersion: v1\nclusters: []',
    testButton: 'tool.kubernetes.testConnection', testMethod: 'testKubernetesConnection',
  },
  {
    name: 'ActiveDirectory', Component: ActiveDirectoryToolEditor, instancesKey: 'ad_instances',
    defaultInstanceIdKey: 'ad_default_instance_id',
    instance: {
      id: 'ad-1',
      name: ' AD Production ',
      host: ' dc.example.com ',
      port: 636,
      use_ssl: true,
      bind_dn: 'CN=svc,DC=example,DC=com',
      bind_password: 'secret',
      base_dn: 'DC=example,DC=com',
    },
    trimmedField: 'host',
    trimmedValue: 'dc.example.com',
    testButton: 'tool.activedirectory.testConnection',
    testMethod: 'testAdConnection',
  },
];

afterEach(() => {
  cleanup();
  vi.clearAllMocks();
});

describe.each(editorCases)('$name tool editor', ({
  Component, instancesKey, defaultInstanceIdKey, instance, trimmedField, trimmedValue,
}) => {
  it('通过统一 save 接口校验并序列化自身配置', () => {
    const ref = createRef<SaveHandle>();
    const onSave = vi.fn<(kwargs: ToolVariable[]) => void>();
    render(
      <Component
        ref={ref}
        initialKwargs={[{ key: instancesKey, value: JSON.stringify([instance]) }]}
        onSave={onSave}
      />,
    );

    let saved = false;
    act(() => { saved = ref.current?.save() ?? false; });

    expect(saved).toBe(true);
    expect(onSave).toHaveBeenCalledOnce();
    const savedKwargs = onSave.mock.calls[0][0];
    const instancesValue = savedKwargs.find(({ key }) => key === instancesKey)?.value;
    expect(typeof instancesValue).toBe('string');
    const savedInstances = JSON.parse(String(instancesValue)) as Record<string, unknown>[];
    expect(savedInstances).toHaveLength(1);
    expect(savedInstances[0]).toMatchObject({
      id: instance.id,
      name: String(instance.name).trim(),
      [trimmedField]: trimmedValue,
    });
    expect(savedInstances[0]).not.toHaveProperty('testStatus');

    if (defaultInstanceIdKey) {
      expect(savedKwargs).toContainEqual({ key: defaultInstanceIdKey, value: instance.id });
    }
  });
});

describe.each(editorCases)('$name tool editor connection test', ({
  Component, instancesKey, instance, testButton, testMethod,
}) => {
  it('只把当前实例交给对应连接 API，并独立更新测试状态', async () => {
    const ref = createRef<SaveHandle>();
    render(
      <Component
        ref={ref}
        initialKwargs={[{ key: instancesKey, value: JSON.stringify([instance]) }]}
        onSave={vi.fn()}
      />,
    );

    expect(screen.getByTestId('connection-status').textContent).toBe('untested');
    fireEvent.click(screen.getByText(testButton));

    await waitFor(() => expect(skillApiMocks[testMethod]).toHaveBeenCalledOnce());
    const payload = skillApiMocks[testMethod].mock.calls[0][0] as Record<string, unknown>;
    expect(payload).toMatchObject({ id: instance.id, name: instance.name });
    expect(payload).not.toHaveProperty('testStatus');
    await waitFor(() => expect(screen.getByTestId('connection-status').textContent).toBe('success'));
  });
});

describe('Redis 旧单实例配置兼容', () => {
  it('读取旧字段并在保存时升级为多实例协议', () => {
    const legacyKwargs: ToolVariable[] = [
      { key: 'url', value: 'redis://legacy.local:6379' },
      { key: 'username', value: 'legacy-user' },
      { key: 'ssl', value: 'true' },
      { key: 'cluster_mode', value: '1' },
    ];
    expect(parseRedisToolConfig(legacyKwargs)).toMatchObject([{
      id: 'redis-1',
      name: 'Redis - 1',
      url: 'redis://legacy.local:6379',
      username: 'legacy-user',
      ssl: true,
      cluster_mode: true,
      testStatus: 'untested',
    }]);

    const ref = createRef<SaveHandle>();
    const onSave = vi.fn<(kwargs: ToolVariable[]) => void>();
    render(<RedisToolEditor ref={ref} initialKwargs={legacyKwargs} onSave={onSave} />);
    act(() => { ref.current?.save(); });

    const upgraded = onSave.mock.calls[0][0];
    expect(upgraded.find(({ key }) => key === 'redis_default_instance_id')?.value).toBe('redis-1');
    const instancesValue = upgraded.find(({ key }) => key === 'redis_instances')?.value;
    expect(JSON.parse(String(instancesValue))).toMatchObject([{
      id: 'redis-1',
      url: 'redis://legacy.local:6379',
      username: 'legacy-user',
      ssl: true,
      cluster_mode: true,
    }]);
  });
});

describe('Active Directory LDAPS 证书校验', () => {
  const adInstance = {
    id: 'ad-1',
    name: 'AD Production',
    host: 'dc.example.com',
    port: 636,
    use_ssl: true,
    bind_dn: 'CN=svc,DC=example,DC=com',
    bind_password: 'secret',
    base_dn: 'DC=example,DC=com',
  };

  it('默认开启证书校验，并保存去掉首尾空白的自定义 CA', () => {
    const ref = createRef<SaveHandle>();
    const onSave = vi.fn<(kwargs: ToolVariable[]) => void>();
    render(
      <ActiveDirectoryToolEditor
        ref={ref}
        initialKwargs={[{
          key: 'ad_instances',
          value: JSON.stringify([{ ...adInstance, ca_cert: ' -----BEGIN CERTIFICATE----- ' }]),
        }]}
        onSave={onSave}
      />,
    );

    expect(screen.getByText('tool.activedirectory.verifyCert')).toBeTruthy();
    expect(screen.getByPlaceholderText('tool.activedirectory.caCertPlaceholder')).toBeTruthy();

    let saved = false;
    act(() => { saved = ref.current?.save() ?? false; });

    expect(saved).toBe(true);
    const instancesValue = onSave.mock.calls[0][0].find(({ key }) => key === 'ad_instances')?.value;
    const savedInstances = JSON.parse(String(instancesValue)) as Record<string, unknown>[];
    expect(savedInstances[0]).toMatchObject({
      verify_cert: true,
      ca_cert: '-----BEGIN CERTIFICATE-----',
    });
  });

  it('关闭校验后测试连接仍提交 verify_cert，并保留已填写的 CA', async () => {
    render(
      <ActiveDirectoryToolEditor
        ref={createRef<SaveHandle>()}
        initialKwargs={[{
          key: 'ad_instances',
          value: JSON.stringify([{ ...adInstance, verify_cert: false, ca_cert: 'PEM-CA' }]),
        }]}
        onSave={vi.fn()}
      />,
    );

    expect(screen.queryByPlaceholderText('tool.activedirectory.caCertPlaceholder')).toBeNull();
    fireEvent.click(screen.getByText('tool.activedirectory.testConnection'));

    await waitFor(() => expect(skillApiMocks.testAdConnection).toHaveBeenCalledOnce());
    expect(skillApiMocks.testAdConnection.mock.calls[0][0]).toMatchObject({
      verify_cert: false,
      ca_cert: 'PEM-CA',
      bind_password: 'secret',
    });
  });
});

describe('Active Directory 单次查询上限', () => {
  const adInstance = {
    id: 'ad-1',
    name: 'AD Production',
    host: 'dc.example.com',
    port: 636,
    use_ssl: true,
    bind_dn: 'CN=svc,DC=example,DC=com',
    bind_password: 'secret',
    base_dn: 'DC=example,DC=com',
  };

  it('留空时不写入上限，每个域控各自保存自己的条数', () => {
    const ref = createRef<SaveHandle>();
    const onSave = vi.fn<(kwargs: ToolVariable[]) => void>();
    render(
      <ActiveDirectoryToolEditor
        ref={ref}
        initialKwargs={[{
          key: 'ad_instances',
          value: JSON.stringify([
            adInstance,
            { ...adInstance, id: 'ad-2', name: 'AD Lab', fetch_limit: 3000 },
          ]),
        }]}
        onSave={onSave}
      />,
    );

    expect(screen.getByText('tool.activedirectory.fetchLimit')).toBeTruthy();
    expect(screen.getByText('tool.activedirectory.fetchLimitHint')).toBeTruthy();
    expect(screen.getByPlaceholderText('10000')).toBeTruthy();

    act(() => { ref.current?.save(); });
    const savedKwargs = onSave.mock.calls[0][0];
    expect(savedKwargs.some(({ key }) => key === 'ad_fetch_limit')).toBe(false);
    const savedInstances = JSON.parse(String(savedKwargs.find(({ key }) => key === 'ad_instances')?.value)) as Record<string, unknown>[];
    expect(savedInstances[0]).not.toHaveProperty('fetch_limit');
    expect(savedInstances[1]).toMatchObject({ id: 'ad-2', fetch_limit: 3000 });

    cleanup();
    const legacyRef = createRef<SaveHandle>();
    const legacySave = vi.fn<(kwargs: ToolVariable[]) => void>();
    render(
      <ActiveDirectoryToolEditor
        ref={legacyRef}
        initialKwargs={[
          { key: 'ad_instances', value: JSON.stringify([adInstance]) },
          { key: 'ad_fetch_limit', value: '25000' },
        ]}
        onSave={legacySave}
      />,
    );

    act(() => { legacyRef.current?.save(); });
    const migrated = JSON.parse(
      String(legacySave.mock.calls[0][0].find(({ key }) => key === 'ad_instances')?.value),
    ) as Record<string, unknown>[];
    expect(migrated[0]).toMatchObject({ fetch_limit: 25000 });
    expect(legacySave.mock.calls[0][0].some(({ key }) => key === 'ad_fetch_limit')).toBe(false);
  });
});

describe('凭据选择与手填互斥', () => {
  it('保存库中凭据时不提交账号密码和操作者', () => {
    const ref = createRef<SaveHandle>();
    const onSave = vi.fn<(kwargs: ToolVariable[]) => void>();
    render(
      <MysqlToolEditor
        ref={ref}
        initialKwargs={[{
          key: 'mysql_instances',
          value: JSON.stringify([{
            id: 'mysql-1',
            name: 'Prod',
            host: 'db.local',
            user: 'root',
            password: 'secret',
            credential_source: 'vault',
            credential_id: 'crd-1',
            credential_name: '生产库',
            credential_actor: 'editor-1',
          }]),
        }]}
        onSave={onSave}
      />,
    );

    act(() => { ref.current?.save(); });
    const saved = JSON.parse(String(onSave.mock.calls[0][0].find(({ key }) => key === 'mysql_instances')?.value))[0];
    expect(saved).toMatchObject({
      credential_source: 'vault',
      credential_id: 'crd-1',
      credential_name: '生产库',
    });
    expect(saved).not.toHaveProperty('user');
    expect(saved).not.toHaveProperty('password');
    expect(saved).not.toHaveProperty('credential_actor');
  });

  it('保存手填时保留密码，不提交凭据 ID 和操作者', () => {
    const ref = createRef<SaveHandle>();
    const onSave = vi.fn<(kwargs: ToolVariable[]) => void>();
    render(
      <MysqlToolEditor
        ref={ref}
        initialKwargs={[{
          key: 'mysql_instances',
          value: JSON.stringify([{
            id: 'mysql-1',
            name: 'Prod',
            host: 'db.local',
            user: 'root',
            password: 'secret',
            credential_source: 'manual',
            credential_id: 'crd-1',
            credential_name: '生产库',
            credential_actor: 'editor-1',
          }]),
        }]}
        onSave={onSave}
      />,
    );

    act(() => { ref.current?.save(); });
    const saved = JSON.parse(String(onSave.mock.calls[0][0].find(({ key }) => key === 'mysql_instances')?.value))[0];
    expect(saved.password).toBe('secret');
    expect(saved.user).toBe('root');
    expect(saved.credential_source).toBe('manual');
    expect(saved).not.toHaveProperty('credential_id');
    expect(saved).not.toHaveProperty('credential_name');
    expect(saved).not.toHaveProperty('credential_actor');
  });

  it('切换 Redis 账号方式时丢掉账号引用并保留证书引用', () => {
    const ref = createRef<SaveHandle>();
    const onSave = vi.fn<(kwargs: ToolVariable[]) => void>();
    render(
      <RedisToolEditor
        ref={ref}
        initialKwargs={[{
          key: 'redis_instances',
          value: JSON.stringify([{
            id: 'redis-1',
            name: 'Redis',
            url: 'redis://localhost:6379',
            account_mode: 'sql',
            username: 'alice',
            password: 'secret',
            credential_source: 'vault',
            credential_id: 'acct-1',
            credential_name: 'Redis 账号',
            credential_actor: 'editor-1',
            tls_credential_source: 'vault',
            tls_credential_id: 'tls-1',
            tls_credential_name: 'Redis 证书',
          }]),
        }]}
        onSave={onSave}
      />,
    );

    fireEvent.click(screen.getByText('tool.credential.passwordOnly'));
    act(() => { ref.current?.save(); });
    const saved = JSON.parse(String(onSave.mock.calls[0][0].find(({ key }) => key === 'redis_instances')?.value))[0];
    expect(saved.account_mode).toBe('token');
    expect(saved.credential_source).toBe('manual');
    expect(saved.password).toBe('secret');
    expect(saved.tls_credential_id).toBe('tls-1');
    expect(saved).not.toHaveProperty('credential_id');
    expect(saved).not.toHaveProperty('username');
    expect(saved).not.toHaveProperty('credential_actor');
    expect(saved).not.toHaveProperty('tls_credential_actor');
  });
});

describe('MySQL 证书槽', () => {
  it('关闭 SSL 时只显示账号凭据，打开后才出现证书', () => {
    render(
      <MysqlToolEditor
        ref={createRef<SaveHandle>()}
        initialKwargs={[{
          key: 'mysql_instances',
          value: JSON.stringify([{ id: 'mysql-1', name: 'Prod', host: 'db.local' }]),
        }]}
        onSave={vi.fn()}
      />,
    );

    expect(screen.getAllByText('tool.credential.source')).toHaveLength(1);
    expect(screen.queryByText('tool.credential.certificateSource')).toBeNull();
    expect(screen.queryByText('tool.credential.certificate')).toBeNull();
    expect(screen.queryByText('tool.mysql.sslCa')).toBeNull();

    fireEvent.click(screen.getByRole('switch'));

    expect(screen.getAllByText('tool.credential.source')).toHaveLength(1);
    expect(screen.getAllByText('tool.credential.certificateSource')).toHaveLength(1);
    expect(screen.getByText('tool.mysql.sslCa')).toBeTruthy();
    expect(screen.queryByText('tool.credential.certificate')).toBeNull();
  });

  it('打开 SSL 并引用证书时，单独标成证书', () => {
    render(
      <MysqlToolEditor
        ref={createRef<SaveHandle>()}
        initialKwargs={[{
          key: 'mysql_instances',
          value: JSON.stringify([{
            id: 'mysql-1',
            name: 'Prod',
            host: 'db.local',
            ssl: true,
            tls_credential_source: 'vault',
            tls_credential_id: 'tls-1',
            tls_credential_name: '客户端证书',
          }]),
        }]}
        onSave={vi.fn()}
      />,
    );

    expect(screen.getAllByText('tool.credential.source')).toHaveLength(1);
    expect(screen.getByText('tool.credential.certificateSource')).toBeTruthy();
    expect(screen.getByText('tool.credential.certificate')).toBeTruthy();
  });
});

describe('凭据栏间距', () => {
  it.each(editorCases)('$name 的凭据类型和凭据与其它表单项使用同一段间距', ({
    name, Component, instancesKey, instance,
  }) => {
    render(
      <Component
        ref={createRef<SaveHandle>()}
        initialKwargs={[{
          key: instancesKey,
          value: JSON.stringify([{
            ...instance,
            ...(name === 'MySQL' ? { ssl: true } : {}),
            credential_source: 'vault',
            credential_id: 'crd-1',
            credential_name: '库账号',
            tls_credential_source: 'vault',
            tls_credential_id: 'tls-1',
            tls_credential_name: '库证书',
          }]),
        }]}
        onSave={vi.fn()}
      />,
    );

    const typeLabels = [
      ...screen.queryAllByText('tool.credential.source'),
      ...screen.queryAllByText('tool.credential.certificateSource'),
    ];
    expect(typeLabels.length).toBeGreaterThan(0);
    for (const typeLabel of typeLabels) {
      expect(typeLabel.className).toContain('mb-1');
      const field = typeLabel.parentElement;
      expect(field?.className ?? '').not.toMatch(/space-y-/);
      expect(field?.parentElement?.className).toContain('space-y-4');
      const credentialLabel = field?.nextElementSibling?.querySelector('.mb-1');
      expect(credentialLabel?.textContent).toMatch(/^tool\.credential\.(label|certificate)$/);
    }
  });
});

describe('连接失败反馈', () => {
  it('连接 API 拒绝时只把当前实例标记为失败', async () => {
    skillApiMocks.testRedisConnection.mockRejectedValueOnce(new Error('connection refused'));
    render(
      <RedisToolEditor
        ref={createRef<SaveHandle>()}
        initialKwargs={[{
          key: 'redis_instances',
          value: JSON.stringify([{ id: 'redis-failed', name: 'Redis Failed', url: 'redis://failed.local:6379' }]),
        }]}
        onSave={vi.fn()}
      />,
    );

    fireEvent.click(screen.getByText('tool.redis.testConnection'));

    await waitFor(() => expect(skillApiMocks.testRedisConnection).toHaveBeenCalledOnce());
    await waitFor(() => expect(screen.getByTestId('connection-status').textContent).toBe('failed'));
  });
});

it('连接测试期间切换实例，结果只回填发起测试的实例', async () => {
  const onSave = vi.fn();
  let finish!: () => void;
  skillApiMocks.testMysqlConnection.mockImplementationOnce(() => new Promise<void>((resolve) => { finish = resolve; }));
  render(<MysqlToolEditor initialKwargs={[{
    key: 'mysql_instances',
    value: [{ id: 'a', name: 'First', host: 'first.invalid' }, { id: 'b', name: 'Second', host: 'second.invalid' }],
  }]} onSave={onSave} />);
  fireEvent.click(screen.getByText('tool.mysql.testConnection'));
  fireEvent.click(screen.getByText('Second'));
  await act(async () => finish());
  expect(screen.getByTestId('connection-status').textContent).toBe('untested');
  fireEvent.click(screen.getByText('First'));
  expect(screen.getByTestId('connection-status').textContent).toBe('success');
  expect(onSave).not.toHaveBeenCalled();
});

it('删除首个 PostgreSQL 实例后只保存剩余实例并更新默认 ID', () => {
  const ref = createRef<SaveHandle>();
  const onSave = vi.fn();
  render(<PostgresToolEditor ref={ref} initialKwargs={[{
    key: 'postgres_instances',
    value: [{ id: 'one', name: 'First', host: 'a' }, { id: 'two', name: 'Second', host: 'b' }],
  }]} onSave={onSave} />);
  fireEvent.click(screen.getAllByLabelText('common.delete')[0]);
  expect(ref.current?.save()).toBe(true);
  const [instances, defaultId] = onSave.mock.calls[0][0];
  expect(defaultId).toEqual({ key: 'postgres_default_instance_id', value: 'two' });
  expect(JSON.parse(instances.value)).toEqual([
    expect.objectContaining({ id: 'two', name: 'Second', port: 5432, database: 'postgres' }),
  ]);
});
