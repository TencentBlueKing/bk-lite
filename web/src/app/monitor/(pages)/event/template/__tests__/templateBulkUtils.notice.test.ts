import { describe, expect, it } from 'vitest';
import { applyPushAlertCenterToNotice, pickAlertCenterChannelIds } from '../templateBulkUtils';

const channels = [
  { id: 5, channel_type: 'email' },
  { id: 7, channel_type: 'nats' }
];
const defaults = {
  channels,
  noticeUsers: ['operator'],
  alertCenterChannelIds: pickAlertCenterChannelIds(channels)
};

describe('批量应用策略模板时推送告警中心', () => {
  it('仅 NATS 通道不保留通知人，字符串与数字通道 ID 按同一项处理', () => {
    expect(applyPushAlertCenterToNotice({
      ...defaults,
      pushAlertCenter: true,
      noticeTypeIds: ['7']
    })).toEqual({
      notice: true,
      notice_type_ids: ['7'],
      notice_type: 'nats',
      notice_users: []
    });
  });

  it('混合通道保留主通道和通知人，关闭推送只移除告警中心', () => {
    const notice = applyPushAlertCenterToNotice({
      ...defaults,
      pushAlertCenter: true,
      noticeTypeIds: [5]
    });
    expect(notice).toEqual({
      notice: true,
      notice_type_ids: [5, 7],
      notice_type: 'email',
      notice_users: ['operator']
    });
    expect(applyPushAlertCenterToNotice({
      ...defaults,
      pushAlertCenter: false,
      noticeTypeIds: [5, '7']
    })).toEqual({
      notice_type_ids: [5],
      notice_type: 'email',
      notice_users: ['operator']
    });
  });
});
