'use client';

import { ProSection } from '../../host/layered/section-title';
import { DockerInventory } from './docker-inventory';
import type { DockerProView } from './view';

export default function DockerContainersPane({
  phase,
  view
}: {
  phase: 'loading' | 'ready';
  view: DockerProView | null;
  onRetry: () => void;
}) {
  const loading = phase !== 'ready' || !view;
  return (
    <div className="flex flex-col gap-4" data-docker-containers="">
      <ProSection title="容器清单">
        <DockerInventory
          rows={loading ? [] : view.inventory}
          stoppedCount={loading ? null : view.stoppedCount}
          loading={loading}
          emptyText={loading ? '暂无数据' : view.inventoryEmptyText}
          fitViewport
        />
      </ProSection>
    </div>
  );
}
