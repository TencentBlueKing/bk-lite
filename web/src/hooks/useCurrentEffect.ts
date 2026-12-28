import { useEffect, type DependencyList } from 'react';

interface EffectScope {
  isCurrent: () => boolean;
  guard: <Args extends unknown[], Result>(
    callback: (...args: Args) => Result
  ) => (...args: Args) => Result | undefined;
}

// 每次 effect 各自失效。guard 在回调开始时检查，跨 await 时用 isCurrent 再检查。
// 只阻止过期回写，不取消请求。需要释放外部资源时仍用原生 useEffect。
export default function useCurrentEffect(
  run: (scope: EffectScope) => void | undefined,
  dependencies: DependencyList
) {
  useEffect(() => {
    let current = true;
    run({
      isCurrent: () => current,
      guard: (callback) => (...args) => current ? callback(...args) : undefined,
    });
    return () => {
      current = false;
    };
  }, dependencies);
}
