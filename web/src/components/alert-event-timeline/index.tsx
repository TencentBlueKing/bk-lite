'use client';

import React, { useEffect, useRef } from 'react';
import { Spin } from 'antd';
import VirtualList from 'rc-virtual-list';
import type { ListRef } from 'rc-virtual-list';

const TIMELINE_ITEM_HEIGHT = 48;

interface TimelineEvent {
  id?: string | number;
  event_time?: string;
  content?: string;
}

interface AlertEventTimelineProps<T extends TimelineEvent> {
  data: T[];
  loading: boolean;
  timelineRef: React.Ref<ListRef>;
  renderContent: (item: T) => React.ReactNode;
  dotColor: (index: number) => string;
  height: number;
  onHeightChange: (height: number) => void;
}

export default function AlertEventTimeline<T extends TimelineEvent>({
  data,
  loading,
  timelineRef,
  renderContent,
  dotColor,
  height,
  onHeightChange
}: AlertEventTimelineProps<T>) {
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;
    const observer = new ResizeObserver((entries) => {
      for (const entry of entries) {
        const nextHeight = Math.floor(entry.contentRect.height);
        if (nextHeight > 0) onHeightChange(nextHeight);
      }
    });
    observer.observe(container);
    return () => observer.disconnect();
  }, [onHeightChange]);

  return (
    <div
      ref={containerRef}
      className="flex-1 min-h-0 pl-[4px] pt-[10px] overflow-hidden"
    >
      <Spin spinning={loading}>
        <VirtualList
          ref={timelineRef}
          data={data}
          height={height - 10}
          itemHeight={TIMELINE_ITEM_HEIGHT}
          itemKey={(item) => item.id || item.event_time || item.content!}
        >
          {(item, index, props) => {
            const isLast = index === data.length - 1;
            return (
              <div style={props.style} className="relative">
                {!isLast && (
                  <div
                    className="absolute start-[7px] top-[16px] bottom-0 w-[2px] bg-[var(--color-fill-2)]"
                  />
                )}
                <div
                  className="absolute start-[3px] top-[6px] box-border size-[10px] rounded-full border-[3px] border-solid bg-[var(--color-bg)]"
                  style={{ borderColor: dotColor(index) }}
                />
                <div
                  className={`ms-[26px] [word-break:break-word] text-[14px] leading-[22px] ${isLast ? 'pb-0' : 'pb-[20px]'}`}
                >
                  {renderContent(item)}
                </div>
              </div>
            );
          }}
        </VirtualList>
      </Spin>
    </div>
  );
}
