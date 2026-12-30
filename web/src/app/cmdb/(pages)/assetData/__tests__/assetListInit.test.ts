import { describe, expect, it } from 'vitest';

import { resolveAssetListInit } from '../assetListInit';

const fulfilled = <T,>(value: T): PromiseSettledResult<T> => ({
  status: 'fulfilled',
  value,
});

const rejected = (reason: unknown): PromiseSettledResult<never> => ({
  status: 'rejected',
  reason,
});

const hostAttrs = [
  {
    attr_id: 'inst_name',
    attr_name: '实例名',
    attr_type: 'str',
    is_required: true,
    editable: false,
    option: {},
  },
  {
    attr_id: 'ip_addr',
    attr_name: '管理IP',
    attr_type: 'str',
    is_required: false,
    editable: true,
    option: {},
  },
];

describe('资产页实例列表初始化', () => {
  it('属性读取失败时仍返回实例搜索结果，并用实例名列展示', () => {
    const result = resolveAssetListInit({
      attrResult: rejected(new Error('403')),
      instResult: fulfilled({
        insts: [{ inst_name: 'p398-ha' }, { inst_name: 'p398-hb' }],
        count: 2,
      }),
      displayResult: fulfilled({ show_fields: ['inst_name', 'ip_addr'] }),
      fallbackInstName: '实例名',
    });

    expect(result).toEqual({
      loadError: false,
      attrList: [
        {
          attr_id: 'inst_name',
          attr_name: '实例名',
          attr_type: 'str',
          is_required: true,
          editable: false,
          option: {},
        },
      ],
      insts: [{ inst_name: 'p398-ha' }, { inst_name: 'p398-hb' }],
      count: 2,
      fieldKeys: ['inst_name'],
    });
  });

  it('实例搜索失败时整表失败', () => {
    const result = resolveAssetListInit({
      attrResult: fulfilled(hostAttrs),
      instResult: rejected(new Error('search failed')),
      displayResult: fulfilled({ show_fields: ['inst_name'] }),
      fallbackInstName: '实例名',
    });

    expect(result).toEqual({
      loadError: true,
      attrList: [],
      insts: [],
      count: 0,
      fieldKeys: [],
    });
  });

  it('属性和展示字段都成功时沿用原列表', () => {
    const result = resolveAssetListInit({
      attrResult: fulfilled(hostAttrs),
      instResult: fulfilled({
        insts: [{ inst_name: 'p398-ha', ip_addr: '10.0.0.1' }],
        count: 1,
      }),
      displayResult: fulfilled({ show_fields: ['inst_name', 'ip_addr'] }),
      fallbackInstName: '实例名',
    });

    expect(result).toEqual({
      loadError: false,
      attrList: hostAttrs,
      insts: [{ inst_name: 'p398-ha', ip_addr: '10.0.0.1' }],
      count: 1,
      fieldKeys: ['inst_name', 'ip_addr'],
    });
  });

  it('展示字段读取失败时仍展示实例，并按属性列表决定列', () => {
    const result = resolveAssetListInit({
      attrResult: fulfilled(hostAttrs),
      instResult: fulfilled({
        insts: [{ inst_name: 'p398-ha' }],
        count: 1,
      }),
      displayResult: rejected(new Error('show field failed')),
      fallbackInstName: '实例名',
    });

    expect(result).toEqual({
      loadError: false,
      attrList: hostAttrs,
      insts: [{ inst_name: 'p398-ha' }],
      count: 1,
      fieldKeys: ['inst_name', 'ip_addr'],
    });
  });
});
