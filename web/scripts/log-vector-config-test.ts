/**
 * Vector 采集"编辑模式"配置加载/保存一致性测试。
 *
 * 回归保护：`get_config_content` 返回的是 TOML 解析后的嵌套结构，
 * `getDefaultForm` 必须能从 `content.sources.file_xxx` 回填编辑表单。
 *
 * 运行：`pnpm exec tsx scripts/log-vector-config-test.ts`
 */

import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {
  getVectorFileDefaultForm,
  getVectorFileParams
} from '../src/app/log/hooks/integration/collectors/vector/fileDefaults';
import {
  getVectorDockerDefaultForm,
  getVectorDockerParams
} from '../src/app/log/hooks/integration/collectors/vector/dockerDefaults';
import {
  getVectorKafkaSubscribeDefaultForm,
  getVectorKafkaSubscribeParams
} from '../src/app/log/hooks/integration/collectors/vector/kafkaSubscribeDefaults';

// ============ file.tsx ============

// Case 1: 用户报告的核心 bug —— 接口返回真实 TOML 结构时，日志路径应回显
{
  const loaded = getVectorFileDefaultForm({
    child: {
      content: {
        sources: {
          file_0198f0d7_1d4e_7db1_b7c2_132807fa330e: {
            type: 'file',
            include: ['/var/log/app/*.log'],
            exclude: ['/var/log/app/*.gz'],
            read_from: 'end',
            ignore_older_secs: 3600,
            encoding: {
              charset: 'gbk'
            },
            multiline: {
              mode: 'continue_through',
              start_pattern: '^\\d{4}-\\d{2}-\\d{2}',
              timeout_ms: 1000,
              condition_pattern: '\\s+'
            }
          }
        }
      }
    }
  });

  assert.deepEqual(
    loaded.include,
    ['/var/log/app/*.log'],
    'file: 更新配置时应从真实 TOML 结构回显日志路径'
  );
  assert.deepEqual(loaded.exclude, ['/var/log/app/*.gz']);
  assert.equal(loaded.encoding_charset, 'gbk');
  assert.equal(loaded.multiline.enabled, true);
}

// Case 2: 已保存多行合并，兼容扁平配置时开关应保持 ON
assert.deepEqual(
  getVectorFileDefaultForm({
    child: {
      content: {
        include: ['/var/log/xixi.log'],
        multiline: {
          mode: 'continue_through',
          start_pattern: '^\\d{4}-\\d{2}-\\d{2}',
          timeout_ms: 1000,
          condition_pattern: '\\s+'
        }
      }
    }
  }).multiline,
  {
    enabled: true,
    mode: 'continue_through',
    start_pattern: '^\\d{4}-\\d{2}-\\d{2}',
    timeout_ms: 1000,
    condition_pattern: '\\s+'
  },
  'file: 已保存 multiline 应在编辑时 enabled=true'
);

// Case 3: 未启用多行合并时，enabled 应为 false
assert.equal(
  getVectorFileDefaultForm({
    child: { content: { include: ['/var/log/x.log'] } }
  }).multiline.enabled,
  false,
  'file: 未保存 multiline 时 enabled 应为 false'
);

// Case 4: 完整往返 —— 保存多行合并 → 加载回来所有字段一致
{
  const form = {
    include: ['/var/log/a.log', '/var/log/b.log'],
    exclude: ['/var/log/a.log.gz'],
    read_from: 'end',
    ignore_older_secs: 3600,
    encoding_charset: 'gbk',
    parser_type: '',
    multiline: {
      enabled: true,
      mode: 'halt_before',
      start_pattern: '^ERROR',
      timeout_ms: 2000,
      condition_pattern: '^\\s'
    }
  };
  const params = getVectorFileParams(form, {});
  const loaded = getVectorFileDefaultForm({ child: params.child });
  assert.deepEqual(loaded, form, 'file: 完整往返一致性（多行合并 ON）');
}

// Case 5: 往返 —— 多行合并 OFF（输入包含完整默认，因为 defaultForm 总是返回完整结构）
{
  const form = {
    include: ['/var/log/c.log'],
    exclude: [],
    read_from: 'beginning',
    ignore_older_secs: 86400,
    encoding_charset: 'utf-8',
    parser_type: '',
    multiline: {
      enabled: false,
      mode: 'continue_through',
      start_pattern: '',
      timeout_ms: 1000,
      condition_pattern: ''
    }
  };
  const params = getVectorFileParams(form, {});
  const loaded = getVectorFileDefaultForm({ child: params.child });
  assert.equal(loaded.multiline.enabled, false, 'file: OFF 状态应保持');
  assert.deepEqual(loaded.include, form.include);
  assert.equal(loaded.read_from, form.read_from);
}

// Case 6: getParams 不会把 disabled 状态的 multiline 子字段写入 content
{
  const params = getVectorFileParams(
    {
      include: ['/x.log'],
      multiline: {
        enabled: false,
        mode: 'continue_through',
        start_pattern: '',
        timeout_ms: 1000,
        condition_pattern: ''
      }
    },
    {}
  );
  assert.equal(
    'multiline' in (params.child as Record<string, unknown>).content,
    false,
    'file: 禁用 multiline 时不应在 content 中保留 multiline 字段'
  );
}

// 错误形状：multiline 写在 encoding 表内。回显开启，再保存时回到同级 content.multiline。
{
  const timestampPattern =
    '^[0-9]{4}-[0-9]{2}-[0-9]{2}[ ][0-9]{2}:[0-9]{2}:[0-9]{2}\\.[0-9]{3}[ \\t]';
  const brokenMultiline = {
    mode: 'halt_before',
    start_pattern: timestampPattern,
    condition_pattern: timestampPattern,
    timeout_ms: 1000
  };
  const loaded = getVectorFileDefaultForm({
    child: {
      content: {
        sources: {
          file_cfg_1: {
            type: 'file',
            encoding: {
              charset: 'utf-8',
              multiline: brokenMultiline
            }
          }
        }
      }
    }
  });

  assert.equal(
    loaded.multiline.enabled,
    true,
    'file: encoding.multiline 应回显为多行合并开启'
  );
  assert.equal(loaded.encoding_charset, 'utf-8');
  assert.equal(loaded.multiline.mode, brokenMultiline.mode);
  assert.equal(loaded.multiline.start_pattern, brokenMultiline.start_pattern);
  assert.equal(
    loaded.multiline.condition_pattern,
    brokenMultiline.condition_pattern
  );
  assert.equal(loaded.multiline.timeout_ms, brokenMultiline.timeout_ms);

  const params = getVectorFileParams(loaded, {});
  const content = (params.child as Record<string, unknown>).content as Record<
    string,
    unknown
  >;
  assert.deepEqual(content.multiline, brokenMultiline);
  assert.equal(content.encoding_charset, 'utf-8');
  assert.equal(
    'encoding' in content,
    false,
    'file: 再保存不得把 encoding 表提交给模板'
  );
}

// 同级 multiline 与 encoding.multiline 同时存在时，回显采用同级字段。
{
  const loaded = getVectorFileDefaultForm({
    child: {
      content: {
        sources: {
          file_cfg_1: {
            encoding: {
              charset: 'utf-8',
              multiline: {
                mode: 'continue_through',
                start_pattern: 'from-encoding',
                condition_pattern: 'from-encoding-cond',
                timeout_ms: 2500
              }
            },
            multiline: {
              mode: 'halt_before',
              start_pattern: 'from-source',
              condition_pattern: 'from-source-cond',
              timeout_ms: 1000
            }
          }
        }
      }
    }
  });

  assert.deepEqual(loaded.multiline, {
    enabled: true,
    mode: 'halt_before',
    start_pattern: 'from-source',
    condition_pattern: 'from-source-cond',
    timeout_ms: 1000
  });
  assert.equal(loaded.encoding_charset, 'utf-8');
}

// ============ docker.tsx ============

// Case 7: docker 多行合并开关已保存 → 编辑时 enabled=true
assert.deepEqual(
  getVectorDockerDefaultForm({
    child: {
      content: {
        enable_multiline: true,
        multiline_mode: 'continue_through',
        multiline_pattern: '\\s+',
        multiline_start_pattern: '^\\d{4}-\\d{2}-\\d{2}',
        multiline_timeout_ms: 1000
      }
    }
  }).multiline,
  {
    enabled: true,
    mode: 'continue_through',
    condition_pattern: '\\s+',
    start_pattern: '^\\d{4}-\\d{2}-\\d{2}',
    timeout_ms: 1000
  },
  'docker: 已保存多行合并应 enabled=true'
);

// Case 8: docker 未启用多行合并 → enabled=false
assert.equal(
  getVectorDockerDefaultForm({ child: { content: {} } }).multiline.enabled,
  false,
  'docker: 未保存 multiline 时 enabled 应为 false'
);

// Case 9: docker 容器过滤开关已保存 → enabled=true，数组正确还原
assert.deepEqual(
  getVectorDockerDefaultForm({
    child: {
      content: {
        enable_container_filter: true,
        container_name_contains: 'web, db ,cache',
        container_name_exclude: 'logspout'
      }
    }
  }),
  {
    endpoint: 'unix:///var/run/docker.sock',
    containerFilter: { enabled: true },
    container_name_contains: ['web', 'db', 'cache'],
    container_name_exclude: ['logspout'],
    multiline: {
      enabled: false,
      mode: 'continue_through',
      condition_pattern: '^[\\s]+',
      start_pattern: '^[^\\s]',
      timeout_ms: 1000
    }
  },
  'docker: 容器过滤开启时，CSV 字符串应正确 split 回数组并去空白'
);

// Case 10: docker 容器过滤关闭 → enabled=false，数组为 []
{
  const loaded = getVectorDockerDefaultForm({
    child: {
      content: {
        enable_container_filter: false,
        container_name_contains: '',
        container_name_exclude: ''
      }
    }
  });
  assert.equal(loaded.containerFilter.enabled, false);
  assert.deepEqual(loaded.container_name_contains, []);
  assert.deepEqual(loaded.container_name_exclude, []);
}

// Case 11: docker 完整往返（含容器过滤 + 多行合并 ON）
{
  const form = {
    endpoint: 'tcp://192.168.1.10:2375',
    containerFilter: { enabled: true },
    container_name_contains: ['nginx', 'app'],
    container_name_exclude: ['logspout', 'vector'],
    multiline: {
      enabled: true,
      mode: 'continue_past',
      condition_pattern: '^\\s',
      start_pattern: '^[A-Z]',
      timeout_ms: 1500
    }
  };
  const params = getVectorDockerParams(form, {});
  const loaded = getVectorDockerDefaultForm({ child: params.child });
  assert.deepEqual(loaded, form, 'docker: 完整往返一致性');
}

// Case 12: docker 完整往返（多行合并 OFF + 容器过滤 OFF）
{
  const form = {
    endpoint: 'unix:///var/run/docker.sock',
    containerFilter: { enabled: false },
    container_name_contains: [],
    container_name_exclude: ['vector', 'logspout'],
    multiline: {
      enabled: false,
      mode: 'continue_through',
      condition_pattern: '^[\\s]+',
      start_pattern: '^[^\\s]',
      timeout_ms: 1000
    }
  };
  const params = getVectorDockerParams(form, {});
  const loaded = getVectorDockerDefaultForm({ child: params.child });
  assert.equal(loaded.multiline.enabled, false, 'docker: multiline OFF');
  assert.equal(loaded.containerFilter.enabled, false, 'docker: 容器过滤 OFF');
  assert.deepEqual(
    loaded.container_name_exclude,
    ['vector', 'logspout'],
    'docker: 排除列表应保留'
  );
}

// Case 13: docker endpoint 自定义值不被默认值覆盖
{
  const loaded = getVectorDockerDefaultForm({
    child: { content: { endpoint: 'tcp://10.0.0.1:2376' } }
  });
  assert.equal(loaded.endpoint, 'tcp://10.0.0.1:2376');
}

// ============ kafka_subscribe ============

{
  const loaded = getVectorKafkaSubscribeDefaultForm({
    child: {
      content: {
        sources: {
          kafka_subscribe_0198f0d7_1d4e_7db1_b7c2_132807fa330e: {
            type: 'kafka',
            bootstrap_servers: 'kafka.example:9092,kafka-2.example:9092',
            group_id: 'ops-log-reader',
            topics: ['app-logs', 'audit-logs'],
            auto_offset_reset: 'earliest',
            sasl: {
              enabled: true,
              mechanism: 'SCRAM-SHA-256',
              username: 'log-user',
              password: 'secret'
            },
            tls: {
              enabled: true
            }
          }
        }
      }
    }
  });

  assert.deepEqual(loaded.topics, ['app-logs', 'audit-logs']);
  assert.deepEqual(loaded.bootstrap_servers, [
    'kafka.example:9092',
    'kafka-2.example:9092'
  ]);
  assert.equal(loaded.group_id, 'ops-log-reader');
  assert.equal(loaded.auto_offset_reset, 'earliest');
  assert.equal(loaded.sasl.enabled, true);
  assert.equal(loaded.sasl.mechanism, 'SCRAM-SHA-256');
  assert.equal(loaded.sasl.username, 'log-user');
  assert.equal(loaded.sasl.password, 'secret');
  assert.equal(loaded.tls_enabled, true);
}

{
  const form = {
    topics: ['app-logs'],
    bootstrap_servers: ['kafka.example:9092'],
    group_id: 'bk-lite-ks-1',
    auto_offset_reset: 'latest',
    sasl: {
      enabled: false,
      mechanism: 'PLAIN',
      username: 'should-not-keep',
      password: 'should-not-keep'
    },
    tls_enabled: false
  };
  const params = getVectorKafkaSubscribeParams(form, {});
  const content = (params.child as Record<string, unknown>).content as Record<
    string,
    unknown
  >;
  assert.equal(content.sasl_enabled, false);
  assert.equal('sasl_username' in content, false);
  assert.equal('sasl_password' in content, false);
  const loaded = getVectorKafkaSubscribeDefaultForm({ child: params.child });
  assert.deepEqual(loaded.topics, form.topics);
  assert.deepEqual(loaded.bootstrap_servers, form.bootstrap_servers);
  assert.equal(loaded.group_id, form.group_id);
  assert.equal(loaded.auto_offset_reset, 'latest');
  assert.equal(loaded.sasl.enabled, false);
  assert.equal(loaded.sasl.username, '');
  assert.equal(loaded.sasl.password, '');
}

{
  const form = {
    topics: ['secure-logs'],
    bootstrap_servers: ['kafka.secure:9093'],
    group_id: '',
    auto_offset_reset: 'latest',
    sasl: {
      enabled: true,
      mechanism: 'PLAIN',
      username: '  log-user  ',
      password: '  secret  '
    },
    tls_enabled: true
  };
  const params = getVectorKafkaSubscribeParams(form, {});
  const content = (params.child as Record<string, unknown>).content as Record<
    string,
    unknown
  >;
  assert.equal(content.sasl_enabled, true);
  assert.equal(content.sasl_username, 'log-user');
  assert.equal(content.sasl_password, 'secret');
  assert.equal(content.tls_enabled, true);
  const loaded = getVectorKafkaSubscribeDefaultForm({ child: params.child });
  assert.equal(loaded.sasl.enabled, true);
  assert.equal(loaded.sasl.username, 'log-user');
  assert.equal(loaded.sasl.password, 'secret');
  assert.equal(loaded.tls_enabled, true);
}

{
  const root = path.join(path.dirname(fileURLToPath(import.meta.url)), '..');
  const registry = readFileSync(
    path.join(root, 'src/app/log/hooks/integration/index.tsx'),
    'utf8'
  );
  const kafkaType = readFileSync(
    path.join(root, 'src/app/log/hooks/integration/collectTypes/kafka.tsx'),
    'utf8'
  );
  const subscribeType = readFileSync(
    path.join(
      root,
      'src/app/log/hooks/integration/collectTypes/kafkaSubscribe.tsx'
    ),
    'utf8'
  );
  assert.match(registry, /kafka_subscribe:\s*kafkaSubscribeConfig/);
  assert.match(registry, /kafka:\s*kafkaConfig/);
  assert.match(kafkaType, /type:\s*'kafka'/);
  assert.match(kafkaType, /Filebeat/);
  assert.equal(kafkaType.includes('Vector'), false);
  assert.match(subscribeType, /type:\s*'kafka_subscribe'/);
  assert.match(subscribeType, /Vector/);
}

console.log('log-vector-config tests passed: 19 cases');
