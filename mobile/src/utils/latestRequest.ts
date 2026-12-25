/** 一个请求槽对应一种可互相替换的请求。即使传输层忽略取消，迟到的响应也能通过 signal.aborted 识别。 */
export function createLatestRequest() {
  let active: AbortController | undefined;
  return {
    start() {
      active?.abort();
      active = new AbortController();
      return active.signal;
    },
    cancel() {
      active?.abort();
      active = undefined;
    },
  };
}
