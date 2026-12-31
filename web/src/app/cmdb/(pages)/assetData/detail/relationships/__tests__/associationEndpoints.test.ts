import { describe, expect, it } from 'vitest';

import {
  excludeCurrentInstanceFromPicker,
  resolveAssociationEndpoints,
  resolveAssociationRecordEndpoints,
} from '../associationEndpoints';

describe('自关联端点赋值', () => {
  it('同模型自关联时，当前实例为源、所选对端为目标', () => {
    expect(
      resolveAssociationEndpoints({
        srcModelId: 'application',
        dstModelId: 'application',
        currentModelId: 'application',
        currentUuid: 'app-A',
        peerUuid: 'app-B',
      }),
    ).toEqual({ srcInstUuid: 'app-A', dstInstUuid: 'app-B' });
  });

  it('普通跨模型关联保持当前实例在源侧', () => {
    expect(
      resolveAssociationEndpoints({
        srcModelId: 'host',
        dstModelId: 'application',
        currentModelId: 'host',
        currentUuid: 'host-1',
        peerUuid: 'app-1',
      }),
    ).toEqual({ srcInstUuid: 'host-1', dstInstUuid: 'app-1' });
  });

  it('普通跨模型关联保持当前实例在目标侧', () => {
    expect(
      resolveAssociationEndpoints({
        srcModelId: 'host',
        dstModelId: 'application',
        currentModelId: 'application',
        currentUuid: 'app-1',
        peerUuid: 'host-1',
      }),
    ).toEqual({ srcInstUuid: 'host-1', dstInstUuid: 'app-1' });
  });

  it('列表回显优先使用后端返回的边端点 UUID', () => {
    expect(
      resolveAssociationRecordEndpoints(
        {
          inst_uuid: 'app-B',
          src_inst_uuid: 'app-A',
          dst_inst_uuid: 'app-B',
        },
        { src_model_id: 'application', dst_model_id: 'application' },
        'application',
        'app-A',
      ),
    ).toEqual({ srcInstUuid: 'app-A', dstInstUuid: 'app-B' });
  });

  it('从对端查看自关联时，取消关联仍指向真实边端点', () => {
    expect(
      resolveAssociationRecordEndpoints(
        {
          inst_uuid: 'app-A',
          src_inst_uuid: 'app-A',
          dst_inst_uuid: 'app-B',
        },
        { src_model_id: 'application', dst_model_id: 'application' },
        'application',
        'app-B',
      ),
    ).toEqual({ srcInstUuid: 'app-A', dstInstUuid: 'app-B' });
  });

  it('自关联选择器排除当前实例自身', () => {
    expect(
      excludeCurrentInstanceFromPicker(
        [{ inst_uuid: 'app-A' }, { inst_uuid: 'app-B' }],
        'app-A',
        'application',
        'application',
      ),
    ).toEqual([{ inst_uuid: 'app-B' }]);
  });

  it('普通跨模型选择器不过滤当前实例 UUID', () => {
    const rows = [{ inst_uuid: 'app-A' }, { inst_uuid: 'app-B' }];
    expect(
      excludeCurrentInstanceFromPicker(rows, 'app-A', 'host', 'application'),
    ).toEqual(rows);
  });
});
