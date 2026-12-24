'use client';
import React, { useState, useEffect, memo } from 'react';
import { Tooltip as Tip } from 'antd';
import { useChartTime } from '@/hooks/useChartTime';
import type { TableDataItem } from '@/app/monitor/types';
import { LEVEL_MAP } from '@/app/monitor/constants';
import { isNumber } from 'lodash';

interface EventBarProps {
  eventData: TableDataItem[];
  minTime: number;
  maxTime: number;
}

const timeToSecond = (time: string) => Math.floor(new Date(time).getTime() / 1000);

const compareEvents = (left: TableDataItem, right: TableDataItem) => {
  if (left.value > right.value) return 1;
  if (left.value < right.value) return -1;
  return timeToSecond(left.created_at) > timeToSecond(right.created_at) ? 1 : -1;
};

const EventBar: React.FC<EventBarProps> = memo(
  ({ eventData, minTime, maxTime }) => {
    const { formatTime } = useChartTime('seconds');
    const [boxItems, setBoxItems] = useState<TableDataItem[]>([]);
    const singlePoint = maxTime === minTime;
    const minutes = singlePoint ? 120 : Math.ceil((maxTime - minTime) / 60);
    const slots = Math.min(24, Math.ceil(minutes / 5));
    const step = Math.ceil(eventData.length / slots);

    useEffect(() => {
      if (!eventData.length) return;

      const visible = singlePoint
        ? eventData
        : eventData.filter((item) => {
          const time = timeToSecond(item.created_at);
          return time >= minTime && time <= maxTime;
        });

      // 先按完整序列计算分段宽度，再从末尾分段，每段取数值最大、时间最新的事件。
      visible.reverse();
      const groups: TableDataItem[] = [];
      for (let i = 0; i < visible.length; i += step) {
        const group = visible.slice(i, i + step).sort(compareEvents);
        groups.push(group[group.length - 1]);
      }
      setBoxItems(groups);
    }, [eventData, minTime, maxTime, singlePoint, step]);

    if (!eventData?.length || !boxItems?.length) {
      return null;
    }

    return (
      <div className="flex w-[100%] pl-14 pr-[15px] justify-between">
        {boxItems?.map((item, index) => {
          return (
            <Tip
              key={index}
              title={`${formatTime(
                Date.parse(item.created_at) / 1000,
                minTime,
                maxTime
              )} ${isNumber(item.value) ? item.value.toFixed(2) : item.value}`}
            >
              <span
                className="flex-1 mr-1 h-2"
                style={{
                  backgroundColor: LEVEL_MAP[item.level] as string,
                }}
              ></span>
            </Tip>
          );
        })}
      </div>
    );
  }
);

EventBar.displayName = 'EventBar';

export default EventBar;
