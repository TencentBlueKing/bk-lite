import assert from 'node:assert/strict';
import { describe, expect, it, vi } from 'vitest';
import { HandledRequestError } from '@/utils/request';
import type { SourceDataRequestOptions } from '@/app/ops-analysis/api/dataSource';
import { createParamInputOptionsLoader } from '@/app/ops-analysis/utils/paramInputOptionsLoader';
import type { InputControlConfig } from '@/app/ops-analysis/types/dataSource';

const dynamicConfig: InputControlConfig = {
  control: 'select',
  optionsSource: {
    type: 'dynamic',
    sourceId: 7,
    valueField: 'id',
    labelField: 'name',
  },
  componentSwitch: true,
};

const asSourceData = (data: unknown) => ({ data, warnings: undefined });

type GetSourceDataByApiId = (
  id: number,
  params?: unknown,
  options?: SourceDataRequestOptions,
) => Promise<ReturnType<typeof asSourceData>>;

describe('paramInputOptionsLoader runtime errors', () => {
  it('drops an aborted resolve without an error state and still reports a real failure', async () => {
    const controller = new AbortController();
    let resolveSignal: AbortSignal | undefined;
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(async () => asSourceData([]));
    const loader = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId,
      resolveOptionSource: (_body, signal) => new Promise((_resolve, reject) => {
        resolveSignal = signal;
        signal?.addEventListener('abort', () => {
          reject(Object.assign(new Error('canceled'), { name: 'CanceledError', code: 'ERR_CANCELED' }));
        }, { once: true });
      }),
    });
    const pending = loader.load(dynamicConfig, undefined, controller.signal).promise;
    await Promise.resolve();
    expect(resolveSignal).toBe(controller.signal);
    controller.abort();
    assert.equal(await pending, null);
    assert.equal(getSourceDataByApiId.mock.calls.length, 0);

    const failed = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId: async () => {
        throw new HandledRequestError('未找到可用命名空间');
      },
    });
    assert.deepEqual(await failed.load(dynamicConfig).promise, {
      status: 'error',
      options: [],
      errorMessage: '未找到可用命名空间',
    });
  });

  it('preserves business errorMessage when options request fails', async () => {
    const loader = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId: async () => {
        throw new HandledRequestError('未找到可用命名空间');
      },
    });

    assert.deepEqual(await loader.load(dynamicConfig).promise, {
      status: 'error',
      options: [],
      errorMessage: '未找到可用命名空间',
    });
  });

  it('passes suppressErrorNotification only when loader option enables it', async () => {
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(
      async () => asSourceData([{ id: 1, name: 'A' }]),
    );
    const suppressed = createParamInputOptionsLoader(
      {
        getDataSourceList: async () => [],
        getSourceDataByApiId,
      },
      () => ({ suppressErrorNotification: true }),
    );
    const normal = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId,
    });

    await suppressed.load(dynamicConfig).promise;
    assert.deepEqual(getSourceDataByApiId.mock.calls[0]?.[2], {
      suppressErrorNotification: true,
    });

    getSourceDataByApiId.mockClear();
    await normal.load({
      ...dynamicConfig,
      optionsSource: {
        type: 'dynamic',
        sourceId: 8,
        valueField: 'id',
        labelField: 'name',
      },
    }).promise;
    assert.equal(getSourceDataByApiId.mock.calls[0]?.[2], undefined);
  });

  it('invalidates an unfinished options load when its owner leaves the activation window', async () => {
    let resolveOptions!: (value: ReturnType<typeof asSourceData>) => void;
    const loader = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId: () => new Promise((resolve) => {
        resolveOptions = resolve;
      }),
    });

    const first = loader.load(dynamicConfig);
    loader.reset();
    resolveOptions(asSourceData([{ id: 1, name: 'stale' }]));
    assert.equal(await first.promise, null);

    const second = loader.load(dynamicConfig);
    assert.notEqual(second, first);
  });

  it('does not bind a bare path from a partial known list when another row shares it', async () => {
    const getDataSourceList = vi.fn(async () => ([
      { id: 42, name: '旧机房', rest_api: 'cmdb/get_room_list' },
      { id: 43, name: '新机房', rest_api: 'cmdb/get_room_list' },
    ]));
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(
      async () => asSourceData([{ inst_uuid: 'room-1', inst_name: '机房A' }]),
    );
    const loader = createParamInputOptionsLoader(
      {
        getDataSourceList,
        getSourceDataByApiId,
      },
      () => ({
        knownDataSources: [{ id: 42, rest_api: 'cmdb/get_room_list' }],
      }),
    );

    assert.deepEqual(
      await loader.load({
        control: 'select',
        optionsSource: {
          type: 'dynamic',
          sourceRef: { type: 'rest_api', value: 'cmdb/get_room_list' },
          valueField: 'inst_uuid',
          labelField: 'inst_name',
        },
      }).promise,
      {
        status: 'error',
        options: [],
        errorMessage: 'option-source-ambiguous',
      },
    );
    assert.equal(getSourceDataByApiId.mock.calls.length, 0);
  });

  it('keeps a saved source id when a newer row has the same path', async () => {
    const getDataSourceList = vi.fn(async () => {
      throw new Error('catalog must not be called');
    });
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(
      async () => asSourceData([{ id: 'host', name: '主机' }]),
    );
    const loader = createParamInputOptionsLoader({
      getDataSourceList,
      getSourceDataByApiId,
    });

    assert.equal(
      (await loader.load({
        control: 'select',
        optionsSource: {
          type: 'dynamic',
          sourceId: 10,
          sourceRef: { type: 'rest_api', value: 'cmdb/get_model_association_options' },
          valueField: 'id',
          labelField: 'name',
        },
      }).promise)?.status,
      'success',
    );
    assert.equal(getSourceDataByApiId.mock.calls[0]?.[0], 10);
  });

  it('asks the full-table resolver before a visible catalog when the ref is only a path', async () => {
    const resolveOptionSource = vi.fn(async () => ({ status: 'ambiguous' as const }));
    const getDataSourceList = vi.fn(async () => ([
      { id: 11, name: '新', rest_api: 'cmdb/get_model_association_options' },
    ]));
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(
      async () => asSourceData([{ id: 'host', name: '主机' }]),
    );
    const loader = createParamInputOptionsLoader({
      getDataSourceList,
      getSourceDataByApiId,
      resolveOptionSource,
    });

    assert.deepEqual(
      await loader.load({
        control: 'select',
        optionsSource: {
          type: 'dynamic',
          sourceRef: { type: 'rest_api', value: 'cmdb/get_model_association_options' },
          valueField: 'id',
          labelField: 'name',
        },
      }).promise,
      { status: 'error', options: [], errorMessage: 'option-source-ambiguous' },
    );
    assert.equal(getDataSourceList.mock.calls.length, 0);
    assert.equal(getSourceDataByApiId.mock.calls.length, 0);
  });

  it('resolves cmdb/get_room_list from the catalog and maps inst_uuid/inst_name', async () => {
    const getDataSourceList = vi.fn(async () => ({
      items: [
        { id: 17, name: 'CMDB 机房列表（选项）', rest_api: 'cmdb/get_room_list' },
      ],
    }));
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(async () => asSourceData({
      items: [
        { inst_uuid: 'room-1', inst_name: '一号机房', _id: 1 },
        { id: 'legacy', name: '旧字段不会成为选项' },
      ],
    }));
    const loader = createParamInputOptionsLoader({
      getDataSourceList,
      getSourceDataByApiId,
    });

    assert.deepEqual(
      await loader.load({
        control: 'select',
        optionsSource: {
          type: 'dynamic',
          sourceRef: { type: 'rest_api', value: 'cmdb/get_room_list' },
          valueField: 'inst_uuid',
          labelField: 'inst_name',
        },
      }).promise,
      {
        status: 'success',
        options: [{ value: 'room-1', label: '一号机房' }],
      },
    );
    assert.deepEqual(getDataSourceList.mock.calls[0]?.[0], { page_size: -1 });
    assert.equal(getSourceDataByApiId.mock.calls[0]?.[0], 17);
  });

  it('sends resolved query params and skips the request when upstream is empty', async () => {
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(
      async () => asSourceData([{ id: 'dev-1', name: '设备1' }]),
    );
    const loader = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId,
    });
    const config: InputControlConfig = {
      control: 'select',
      optionsSource: {
        type: 'dynamic',
        sourceId: 9,
        valueField: 'id',
        labelField: 'name',
        queryParams: { room_id: { ref: 'server_room_id' } },
      },
    };

    const blocked = loader.load(config, { blocked: true });
    assert.equal(blocked.sync, true);
    assert.deepEqual(blocked.initial, { status: 'blocked', options: [] });
    assert.deepEqual(await blocked.promise, { status: 'blocked', options: [] });
    assert.equal(getSourceDataByApiId.mock.calls.length, 0);

    loader.reset();
    assert.deepEqual(await loader.load(config, { resolvedParams: { room_id: 'room-1' } }).promise, {
      status: 'success',
      options: [{ value: 'dev-1', label: '设备1' }],
    });
    assert.deepEqual(getSourceDataByApiId.mock.calls[0]?.[1], { room_id: 'room-1' });
  });

  it('maps a room list returned directly as data, matching get_source_data', async () => {
    const loader = createParamInputOptionsLoader({
      getDataSourceList: async () => ({
        items: [{ id: 17, rest_api: 'cmdb/get_room_list' }],
      }),
      getSourceDataByApiId: async () => asSourceData([
        { inst_uuid: 'room-1', inst_name: '一号机房', _id: 1 },
      ]),
    });

    assert.deepEqual(
      await loader.load({
        control: 'select',
        optionsSource: {
          type: 'dynamic',
          sourceRef: { type: 'rest_api', value: 'cmdb/get_room_list' },
          valueField: 'inst_uuid',
          labelField: 'inst_name',
        },
      }).promise,
      {
        status: 'success',
        options: [{ value: 'room-1', label: '一号机房' }],
      },
    );
  });

  it('pages instance options when the response carries page, page_size and a larger count', async () => {
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(async (_id, params) => {
      const page = Number((params as { page?: number })?.page ?? 1);
      const items = page === 1
        ? [{ inst_uuid: 'a', inst_name: 'A' }]
        : [{ inst_uuid: 'b', inst_name: 'B' }];
      return asSourceData({ items, count: 2, page, page_size: 1 });
    });
    const loader = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId,
    });

    assert.deepEqual(
      await loader.load({
        control: 'select',
        optionsSource: {
          type: 'dynamic',
          sourceId: 9,
          valueField: 'inst_uuid',
          labelField: 'inst_name',
        },
      }, { resolvedParams: { analysis_mode: 'detail', model_id: 'room', page: 1, page_size: 1 } }).promise,
      {
        status: 'success',
        options: [
          { value: 'a', label: 'A' },
          { value: 'b', label: 'B' },
        ],
      },
    );
    assert.equal(getSourceDataByApiId.mock.calls.length, 2);
    assert.deepEqual(getSourceDataByApiId.mock.calls[1]?.[1], {
      analysis_mode: 'detail',
      model_id: 'room',
      page: 2,
      page_size: 1,
    });
  });

  it('treats a successful empty option list as success rather than a load failure', async () => {
    const loader = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId: async () => asSourceData([]),
    });
    assert.deepEqual(await loader.load(dynamicConfig).promise, {
      status: 'success',
      options: [],
    });
  });

  it('does not request another page for an array option source', async () => {
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(
      async () => asSourceData([{ id: 1, name: 'only' }]),
    );
    const loader = createParamInputOptionsLoader({
      getDataSourceList: async () => [],
      getSourceDataByApiId,
    });
    await loader.load(dynamicConfig).promise;
    assert.equal(getSourceDataByApiId.mock.calls.length, 1);
  });

  it('resolves a numeric source id through the same missing, forbidden, and resolved states', async () => {
    const resolveOptionSource = vi.fn()
      .mockResolvedValueOnce({ status: 'missing' })
      .mockResolvedValueOnce({ status: 'forbidden' })
      .mockResolvedValueOnce({ status: 'resolved', id: 10 });
    const getDataSourceList = vi.fn(async () => {
      throw new Error('catalog must not be called');
    });
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(
      async () => asSourceData([{ id: 1, name: '七天' }]),
    );
    const loader = createParamInputOptionsLoader({
      getDataSourceList,
      getSourceDataByApiId,
      resolveOptionSource,
    });
    const config: InputControlConfig = {
      control: 'select',
      optionsSource: {
        type: 'dynamic',
        sourceId: 10,
        builtinKey: 'builtin::days',
        sourceRef: { type: 'rest_api', value: 'demo/accept_options' },
        valueField: 'id',
        labelField: 'name',
      },
    };

    assert.deepEqual(await loader.load(config).promise, {
      status: 'error',
      options: [],
      errorMessage: 'option-source-missing',
    });
    loader.reset();
    assert.deepEqual(await loader.load(config).promise, {
      status: 'error',
      options: [],
      errorMessage: 'option-source-forbidden',
    });
    loader.reset();
    assert.equal((await loader.load(config).promise)?.status, 'success');
    assert.equal(getSourceDataByApiId.mock.calls.length, 1);
    assert.equal(getSourceDataByApiId.mock.calls[0]?.[0], 10);
    assert.deepEqual(getSourceDataByApiId.mock.calls[0]?.[2], {
      suppressErrorNotification: true,
    });
    assert.deepEqual(resolveOptionSource.mock.calls[0]?.[0], {
      sourceId: 10,
      builtinKey: 'builtin::days',
      sourceRef: 'demo/accept_options',
    });
    assert.equal(getDataSourceList.mock.calls.length, 0);
  });

  it('maps a 403 after resolve to forbidden and does not query another same-address row', async () => {
    const resolveOptionSource = vi.fn(async () => ({ status: 'resolved' as const, id: 150 }));
    const getDataSourceList = vi.fn(async () => ([
      { id: 151, rest_api: 'demo/accept_forbidden' },
    ]));
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(async () => {
      throw new HandledRequestError('无权访问当前数据源', { status: 403 });
    });
    const loader = createParamInputOptionsLoader({
      getDataSourceList,
      getSourceDataByApiId,
      resolveOptionSource,
    });

    assert.deepEqual(await loader.load({
      control: 'select',
      optionsSource: {
        type: 'dynamic',
        sourceId: 150,
        sourceRef: { type: 'rest_api', value: 'demo/accept_forbidden' },
        valueField: 'id',
        labelField: 'name',
      },
    }).promise, {
      status: 'error',
      options: [],
      errorMessage: 'option-source-forbidden',
    });
    assert.deepEqual(getSourceDataByApiId.mock.calls.map((call) => call[0]), [150]);
    assert.equal(getDataSourceList.mock.calls.length, 0);
  });

  it('does not turn a resolve network error into an empty option list or another row', async () => {
    const resolveOptionSource = vi.fn(async () => {
      throw new Error('network down');
    });
    const getDataSourceList = vi.fn(async () => ([
      { id: 8, name: '同地址', rest_api: 'demo/accept_options' },
    ]));
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>();
    const loader = createParamInputOptionsLoader({
      getDataSourceList,
      getSourceDataByApiId,
      resolveOptionSource,
    });

    const result = await loader.load({
      control: 'select',
      optionsSource: {
        type: 'dynamic',
        sourceRef: { type: 'rest_api', value: 'demo/accept_options' },
        valueField: 'id',
        labelField: 'name',
      },
    }).promise;
    assert.equal(result?.status, 'error');
    assert.equal(
      result && 'errorMessage' in result ? Boolean(result.errorMessage) : false,
      true,
    );
    assert.equal(getDataSourceList.mock.calls.length, 0);
    assert.equal(getSourceDataByApiId.mock.calls.length, 0);
  });

  it('maps a 404 after resolve to missing and does not restore by address', async () => {
    const resolveOptionSource = vi.fn(async () => ({ status: 'resolved' as const, id: 999999 }));
    const getDataSourceList = vi.fn(async () => ([
      { id: 151, name: '同地址', rest_api: 'demo/accept_missing' },
    ]));
    const getSourceDataByApiId = vi.fn<GetSourceDataByApiId>(async () => {
      throw new HandledRequestError('数据源不存在或已删除', { status: 404 });
    });
    const loader = createParamInputOptionsLoader({
      getDataSourceList,
      getSourceDataByApiId,
      resolveOptionSource,
    });

    assert.deepEqual(await loader.load({
      control: 'select',
      optionsSource: {
        type: 'dynamic',
        sourceId: 999999,
        sourceRef: { type: 'rest_api', value: 'demo/accept_missing' },
        valueField: 'id',
        labelField: 'name',
      },
    }).promise, {
      status: 'error',
      options: [],
      errorMessage: 'option-source-missing',
    });
    assert.deepEqual(getSourceDataByApiId.mock.calls.map((call) => call[0]), [999999]);
    assert.equal(getDataSourceList.mock.calls.length, 0);
  });
});
