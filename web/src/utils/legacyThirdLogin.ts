import { gmFetch } from '@/utils/gmTransport';

interface AuthorizeLegacyThirdLoginOptions {
  callbackUrl: string;
  thirdLoginCode: string;
  token: string;
}

export type LegacyAuthorizeResult =
  | { status: 'redirect'; url: string }
  | { status: 'unauthenticated' }
  | { status: 'rejected' };

export async function requestLegacyThirdLoginAuthorize({
  callbackUrl,
  thirdLoginCode,
  token,
}: AuthorizeLegacyThirdLoginOptions): Promise<LegacyAuthorizeResult> {
  if (!callbackUrl || !thirdLoginCode || !token) {
    return { status: 'rejected' };
  }

  try {
    const response = await gmFetch('/api/proxy/core/api/legacy_third_login/authorize/', {
      method: 'POST',
      headers: {
        'Content-Type': 'application/json',
        Authorization: `Bearer ${token}`,
      },
      body: JSON.stringify({
        callback_url: callbackUrl,
        third_login_code: thirdLoginCode,
      }),
    });
    if (response.status === 401) {
      return { status: 'unauthenticated' };
    }
    if (!response.ok) {
      return { status: 'rejected' };
    }

    const payload: unknown = await response.json();
    const redirectUrl =
      payload && typeof payload === 'object' && 'redirect_url' in payload
        ? (payload as { redirect_url?: unknown }).redirect_url
        : undefined;
    if (typeof redirectUrl !== 'string' || !redirectUrl) {
      return { status: 'rejected' };
    }
    return { status: 'redirect', url: redirectUrl };
  } catch {
    return { status: 'rejected' };
  }
}
