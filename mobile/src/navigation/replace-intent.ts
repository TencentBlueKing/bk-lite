let pendingReplaceLocation: string | null = null;

function canonicalMobileLocation(href: string) {
  const [rawPath, rawSearch = ''] = href.split('?');
  const pathname = ((rawPath || '/').split('#', 1)[0] || '/').replace(/\/+$/, '') || '/';
  const search = rawSearch.split('#', 1)[0];
  if (!search) return pathname;
  const params = new URLSearchParams(search);
  const normalized = [...params.entries()]
    .sort(([leftKey, leftValue], [rightKey, rightValue]) => (
      leftKey === rightKey ? leftValue.localeCompare(rightValue) : leftKey.localeCompare(rightKey)
    ))
    .map(([key, value]) => `${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
    .join('&');
  return normalized ? `${pathname}?${normalized}` : pathname;
}

/** 在 router.replace 之前标记，返回栈按替换而不是再推一层记账。 */
export function markNextMobileReplace(href: string) {
  pendingReplaceLocation = canonicalMobileLocation(href);
}

export function consumeMobileReplaceIntent(location: string) {
  const matched = pendingReplaceLocation === canonicalMobileLocation(location);
  pendingReplaceLocation = null;
  return matched;
}
