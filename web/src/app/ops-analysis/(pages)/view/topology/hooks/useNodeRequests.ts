import { useCallback, useEffect, useRef } from 'react';
import {
  beginMappedOwnerRequest,
  finishMappedOwnerRequest,
  isStartedOwnerRequest,
} from '@/app/ops-analysis/utils/canvasRefreshTimer';

// 图表和单值节点各自调用一次，按节点 ID 隔离请求、取消和响应时序。
export const useNodeRequests = () => {
  const latest = useRef(new Map<string, number>());
  const inflight = useRef(new Map<string, number>());
  const controllers = useRef(new Map<string, AbortController>());
  const lifecycle = useRef(0);

  const beginNodeRequest = useCallback((nodeId: string, silent: boolean) => {
    const gate = beginMappedOwnerRequest(latest.current, inflight.current, nodeId, silent);
    if (!isStartedOwnerRequest(gate)) return null;

    controllers.current.get(nodeId)?.abort();
    const controller = new AbortController();
    controllers.current.set(nodeId, controller);
    return {
      signal: controller.signal,
      isCurrent: () => latest.current.get(nodeId) === gate.generation,
      finish: () => {
        if (controllers.current.get(nodeId) === controller) {
          controllers.current.delete(nodeId);
        }
        finishMappedOwnerRequest(latest.current, inflight.current, nodeId, gate.generation);
      },
    };
  }, []);

  const abortInflightRequests = useCallback(() => {
    controllers.current.forEach((controller) => controller.abort());
    controllers.current.clear();
    latest.current.forEach((generation, nodeId) => {
      latest.current.set(nodeId, generation + 1);
    });
  }, []);

  useEffect(() => {
    const current = ++lifecycle.current;
    return () => {
      const pending = Array.from(controllers.current.values());
      // Strict Mode 会在同一轮内重新挂载 effect。
      queueMicrotask(() => {
        if (current === lifecycle.current) {
          pending.forEach((controller) => controller.abort());
        }
      });
    };
  }, []);

  return { beginNodeRequest, abortInflightRequests };
};
