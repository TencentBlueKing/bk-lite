import React from 'react';
import { Checkbox, Tag } from 'antd';
import Icon from '@/components/icon';
import { useTranslation } from '@/utils/i18n';
import type { ChannelItem } from '@/app/monitor/types/event';

interface ChannelSelectProps {
  channels: ChannelItem[];
  value?: (string | number)[];
  onChange?: (value: (string | number)[]) => void;
  cardWidth?: number;
  showCheckbox?: boolean;
}

const CHANNEL_TYPES: Record<string, { icon: string; label: string }> = {
  email: { icon: 'youjian', label: 'monitor.events.channelTypeEmail' },
  enterprise_wechat_bot: { icon: 'qiwei2', label: 'monitor.events.channelTypeWechatBot' },
  feishu_bot: { icon: 'feishu', label: 'monitor.events.channelTypeFeishuBot' },
  dingtalk_bot: { icon: 'dingding', label: 'monitor.events.channelTypeDingtalkBot' },
  custom_webhook: { icon: 'webhook', label: 'monitor.events.channelTypeCustomWebhook' },
  nats: { icon: 'dongzuo1', label: 'monitor.events.channelTypeNats' }
};

const ChannelSelect: React.FC<ChannelSelectProps> = ({
  channels,
  value = [],
  onChange,
  cardWidth,
  showCheckbox = false
}) => {
  const { t } = useTranslation();
  const selected = value || [];
  const toggle = (id: number) => {
    onChange?.(selected.includes(id) ? selected.filter((v) => v !== id) : [...selected, id]);
  };

  return (
    <div
      className={cardWidth ? 'grid gap-4' : 'grid grid-cols-3 gap-4'}
      style={{
        gridAutoRows: '1fr',
        ...(cardWidth
          ? { gridTemplateColumns: `repeat(auto-fill, ${cardWidth}px)` }
          : {})
      }}
    >
      {channels.map((item, index) => {
        const isSelected = selected.includes(item.id);
        const type = CHANNEL_TYPES[item.channel_type];
        const tag = type?.label ? t(type.label) : item.channel_type;
        return (
          <div
            key={index}
            onClick={() => toggle(item.id)}
            style={{
              width: cardWidth ? `${cardWidth}px` : undefined,
              backgroundColor: isSelected
                ? 'color-mix(in srgb, var(--color-primary) 4%, transparent)'
                : undefined
            }}
            className={`relative bg-[var(--color-bg-1)] border-2 ${
              isSelected
                ? 'border-[var(--color-primary)] shadow-[0_8px_24px_rgba(0,112,243,0.2)]'
                : 'border-transparent'
            } shadow-md transition-all duration-300 ease-in-out rounded-lg p-3 cursor-pointer group hover:shadow-lg`}
          >
            {showCheckbox ? (
              <Checkbox
                checked={isSelected}
                className="pointer-events-none absolute right-2 top-2"
              />
            ) : null}
            <div className={`flex gap-3 h-full ${showCheckbox ? 'pr-6' : ''}`}>
              <Icon
                type={type?.icon || 'jiqiren3'}
                className="text-2xl flex-shrink-0 mt-1"
              />
              <div className="flex-1 min-w-0 flex flex-col">
                <h2
                  className="text-[14px] font-bold m-0 truncate"
                  title={item.name}
                >
                  {item.name}
                </h2>
                {tag && (
                  <div className="mt-1">
                    <Tag color="blue" className="text-[12px]">
                      {tag}
                    </Tag>
                  </div>
                )}
                <p
                  className="text-[var(--color-text-3)] text-[12px] m-0 mt-1 line-clamp-2 flex-1"
                  title={item.description || '--'}
                >
                  {item.description || '--'}
                </p>
              </div>
            </div>
          </div>
        );
      })}
    </div>
  );
};

export default ChannelSelect;
