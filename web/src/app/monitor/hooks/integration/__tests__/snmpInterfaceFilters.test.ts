import type { FormInstance } from 'antd/es/form';
import { describe, expect, it, vi } from 'vitest';
import {
  getSnmpFilterMutexConflicts,
  trackSnmpFilterMutexLastChanged
} from '../snmpFilterMutex';
import {
  getSnmpInterfaceFilterModePatch,
  pruneEmptyInterfaceFilters,
  resolveSnmpInterfaceFilterMode
} from '../snmpInterfaceFilterMode';

describe('SNMP 接口采集策略', () => {
  it('回填优先用包含列表，切回排除时恢复插件默认值', () => {
    expect(resolveSnmpInterfaceFilterMode({
      ifdescr_include: 'eth0',
      iftype_exclude: ['6']
    })).toBe('include');
    expect(getSnmpInterfaceFilterModePatch({ interface_filter_mode: 'exclude' }, [6, ' 24 ']))
      .toEqual({ ifdescr_include: '', iftype_include: [], iftype_exclude: ['6', '24'] });
  });

  it('只标注后填写的一侧，冲突持续时不改标记，清空后可再次触发', () => {
    const setFieldsValue = vi.fn();
    const form = { setFieldsValue } as unknown as FormInstance;
    const first = { iftype_include: ['6'] };
    const second = { iftype_exclude: ['53'] };
    const both = { ...first, ...second };
    trackSnmpFilterMutexLastChanged(first, first, form);
    trackSnmpFilterMutexLastChanged(second, both, form);
    expect(setFieldsValue).toHaveBeenLastCalledWith({ _mutex_last_iftype: 'iftype_exclude' });
    trackSnmpFilterMutexLastChanged(first, both, form);
    expect(setFieldsValue).toHaveBeenCalledTimes(2);
    trackSnmpFilterMutexLastChanged({ iftype_include: [] }, second, form);
    expect(setFieldsValue).toHaveBeenLastCalledWith({ _mutex_last_iftype: undefined });
    trackSnmpFilterMutexLastChanged(first, both, form);
    expect(setFieldsValue).toHaveBeenLastCalledWith({ _mutex_last_iftype: 'iftype_include' });
    expect(getSnmpFilterMutexConflicts(both, (key) => key)).toHaveLength(1);
  });

  it('编辑时仅移除插件声明的空条件，其他标签及已有 tagexclude 不变', () => {
    const config = {
      tagpass: { ifDescr: ['eth0'] },
      tagdrop: { ifType: ['53'], ifDescr: ['uplink'] },
      tagexclude: ['ignored']
    };
    pruneEmptyInterfaceFilters(
      config,
      [{ name: 'ifdescr_include' }, { name: 'iftype_exclude' }],
      { ifdescr_include: ' , , ', iftype_exclude: [] }
    );
    expect(config).toEqual({ tagdrop: { ifDescr: ['uplink'] }, tagexclude: ['ignored'] });
  });
});
