/** antd Table / Drawer 在 jsdom 里会读 matchMedia。只给测试用，不进生产模块。 */
export const installNginxMatchMedia = () => {
  if (typeof window === 'undefined' || typeof window.matchMedia === 'function') return;
  Object.defineProperty(window, 'matchMedia', {
    writable: true,
    configurable: true,
    value: (query: string) => ({
      matches: false,
      media: query,
      onchange: null,
      addListener: () => undefined,
      removeListener: () => undefined,
      addEventListener: () => undefined,
      removeEventListener: () => undefined,
      dispatchEvent: () => false
    })
  });
};

installNginxMatchMedia();
