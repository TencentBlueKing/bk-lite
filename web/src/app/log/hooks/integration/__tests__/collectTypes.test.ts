import { renderHook } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { useCollectTypeConfig } from '..';
import { getCollectorIcon as getIcon } from '../collectors/catalog';

vi.mock('@/utils/i18n', () => ({ useTranslation: () => ({ t: (key: string) => key }) }));
vi.mock('@/components/permission', () => ({ default: () => null }));

const types = {
  file: 'Vector',
  docker: 'Vector',
  apache: 'Filebeat',
  nginx: 'Filebeat',
  mysql: 'Filebeat',
  postgresql: 'Filebeat',
  redis: 'Filebeat',
  mongodb: 'Filebeat',
  kafka: 'Filebeat',
  kafka_subscribe: 'Vector',
  rabbitmq: 'Filebeat',
  elasticsearch: 'Filebeat',
  winlogbeat: 'Winlogbeat',
  http: 'Packetbeat',
  file_integrity: 'Auditbeat',
  flows: 'Packetbeat'
};

describe('日志接入采集类型', () => {
  it('列表图标、自动配置、手动接入和编辑使用同一采集器', () => {
    const { result, rerender } = renderHook(useCollectTypeConfig);
    const { configs, getCollectTypeConfig } = result.current;
    expect(Object.keys(configs)).toEqual(Object.keys(types));
    for (const [type, collector] of Object.entries(types)) {
      expect(configs[type].type).toBe(type);
      expect(Object.keys(configs[type].plugins)).toEqual([collector]);
      const icon = getIcon(type, collector);
      expect(icon).not.toBe('cc-default_默认');
      for (const mode of ['auto', 'manual', 'edit'] as const) {
        const config = getCollectTypeConfig({ type, collector, mode });
        expect(config).toMatchObject({ collect_type: type, collector, icon });
        expect(config.getParams).toBeTypeOf('function');
        if (type === 'winlogbeat') expect(config.nodeOperatingSystem).toBe('windows');
      }
    }
    rerender();
    expect(result.current.configs).toBe(configs);
  });

  it.each([['kafka', 'Vector'], ['kafka_subscribe', 'Filebeat'], ['missing', 'Filebeat']])(
    '不匹配的 %s 和 %s 保留各模式空配置',
    (type, collector) => {
      const { result } = renderHook(useCollectTypeConfig);
      const { getCollectTypeConfig } = result.current;
      expect(getIcon(type, collector)).toBe('cc-default_默认');
      const auto = getCollectTypeConfig({ type, collector, mode: 'auto' });
      expect(auto).toMatchObject({ collector: '', icon: '', columns: [], defaultForm: {}, formItems: null });
      expect(auto.getParams()).toEqual({});
      for (const mode of ['manual', 'edit'] as const) {
        const config = getCollectTypeConfig({ type, collector, mode });
        expect(config.getParams()).toEqual({ instance_id: '', instance_name: '' });
        expect(config.getFormItems()).toBeNull();
      }
    }
  );
});
