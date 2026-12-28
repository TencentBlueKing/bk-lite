'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Empty } from 'antd';
import {
  CHART_EMPTY_IMAGE_DEFAULT,
  resolveChartEmptyImageHeight,
} from './resolveImageHeight';

export interface ChartEmptyStateProps {
  title?: string;
  description?: React.ReactNode;
  variant?: 'plain' | 'decorated';
  compact?: boolean;
  className?: string;
  style?: React.CSSProperties;
}

const ChartEmptyState: React.FC<ChartEmptyStateProps> = ({
  title,
  description,
  variant = 'plain',
  compact = false,
  className = '',
  style,
}) => {
  const decorated = variant === 'decorated';
  const containerRef = useRef<HTMLDivElement>(null);
  const [imageHeight, setImageHeight] = useState(CHART_EMPTY_IMAGE_DEFAULT);

  useEffect(() => {
    const node = containerRef.current;
    if (!node) {
      return undefined;
    }

    const measure = () => {
      const rect = node.getBoundingClientRect();
      setImageHeight(resolveChartEmptyImageHeight(rect.width, rect.height));
    };

    measure();
    if (typeof ResizeObserver === 'undefined') {
      return undefined;
    }

    const observer = new ResizeObserver(measure);
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  return (
    <div
      ref={containerRef}
      className={`flex h-full min-h-0 w-full items-center justify-center overflow-hidden ${
        decorated
          ? 'bg-[linear-gradient(180deg,rgba(244,248,255,0.98)_0%,rgba(255,255,255,1)_100%)]'
          : ''
      }`}
      style={
        decorated
          ? {
            ...style,
            backgroundImage:
              'linear-gradient(180deg, rgba(244, 248, 255, 0.98) 0%, rgba(255, 255, 255, 1) 100%)',
          }
          : style
      }
    >
      <div
        className={`${className} relative z-[1] flex flex-col items-center justify-center text-center ${
          compact ? 'px-3' : 'gap-1.5 px-5 py-4'
        }`}
      >
        <Empty
          className="!my-0"
          image={imageHeight > 0 ? Empty.PRESENTED_IMAGE_SIMPLE : false}
          styles={{
            image: {
              height: imageHeight,
              marginBottom: imageHeight > 0 ? 4 : 0,
            },
          }}
          description={title || description ? (
            <span className="text-xs leading-4 text-[var(--color-text-3)]">
              {title ? (
                <span className="mb-0.5 block text-xs font-semibold leading-4 text-[var(--color-text-2)]">
                  {title}
                </span>
              ) : null}
              {description}
            </span>
          ) : undefined}
        />
      </div>
    </div>
  );
};

export default ChartEmptyState;
