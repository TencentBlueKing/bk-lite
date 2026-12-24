'use client';

import React, { useEffect, useRef, useState } from 'react';
import { Empty } from 'antd';
import {
  STANDARD_EMPTY_IMAGE_DEFAULT,
  resolveStandardEmptyImageHeight,
} from './resolveImageHeight';

export interface StandardEmptyStateProps {
  description: React.ReactNode;
  className?: string;
  children?: React.ReactNode;
  fill?: boolean;
}

const StandardEmptyState: React.FC<StandardEmptyStateProps> = ({
  description,
  className = '',
  children,
  fill = false,
}) => {
  const containerRef = useRef<HTMLDivElement>(null);
  const [imageHeight, setImageHeight] = useState(STANDARD_EMPTY_IMAGE_DEFAULT);

  useEffect(() => {
    const node = containerRef.current;
    if (!node) {
      return undefined;
    }

    const measure = () => {
      const target = fill ? node : (node.parentElement ?? node);
      const rect = target.getBoundingClientRect();
      setImageHeight(resolveStandardEmptyImageHeight(rect.width, rect.height));
    };

    measure();
    if (typeof ResizeObserver === 'undefined') {
      return undefined;
    }

    const observer = new ResizeObserver(measure);
    observer.observe(fill ? node : (node.parentElement ?? node));
    return () => observer.disconnect();
  }, [fill]);

  return (
    <div
      ref={containerRef}
      className={`${fill ? 'flex h-full min-h-0 w-full flex-1 items-center justify-center' : ''} ${className}`.trim()}
    >
      <Empty
        className="!my-0"
        image={Empty.PRESENTED_IMAGE_DEFAULT}
        styles={{
          image: {
            height: imageHeight,
            marginBottom: 8,
          },
        }}
        description={(
          <span className="text-sm leading-5 text-[var(--color-text-3)]">
            {description}
          </span>
        )}
      >
        {children}
      </Empty>
    </div>
  );
};

export default StandardEmptyState;
