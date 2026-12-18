"use client";

import { useEffect, useRef, useState } from "react";
import { gmFetch } from "@/utils/gmTransport";
import { replaceSigninProviderParam, toSafeRelativeCallbackUrl } from "@/utils/authRedirect";
import { createLoginAuthRequestGuard } from "./loginAuthRequestGuard";
import {
  resolveBindingsLoadState,
  resolveInitialBindingId,
  resolveSelectedBinding,
} from "./orderedBindingState";
import type {
  LoginAuthBindingItem,
  LoginAuthBindingsLoadState,
  LoginAuthLoginResult,
  LoginAuthStatusResponseData,
  LoginAuthValidationViewState,
  StartLoginAuthResponseData,
} from "./types";

interface LoginAuthValidationMessages {
  loadMethodsFailed: string;
  timedOut: string;
  cancelled: string;
  failed: string;
  incompletePayload: string;
  syncFailed: string;
  queryStatusFailed: string;
  startFailed: string;
  popupBlocked: string;
}

interface UseLoginAuthValidationOptions {
  enabled: boolean;
  callbackUrl: string;
  legacyThirdLoginCode?: string;
  preferredProviderKey?: string | null;
  followUrlProvider?: boolean;
  onOtpRequired: (loginResult: LoginAuthLoginResult) => void;
  messages: LoginAuthValidationMessages;
  onSessionSync: (loginResult: LoginAuthLoginResult) => Promise<boolean>;
}

interface ActiveRequestMeta {
  authRequestId: string;
  pollToken: string;
  expiresAt: string;
}

function isOtpChallengeResult(loginResult?: LoginAuthLoginResult): boolean {
  return Boolean(loginResult?.require_otp && loginResult?.challenge_id);
}

function isTokenReadyResult(loginResult?: LoginAuthLoginResult): boolean {
  return Boolean(loginResult?.token && (loginResult?.id || loginResult?.username));
}

export function useLoginAuthValidation({
  enabled,
  callbackUrl,
  legacyThirdLoginCode,
  preferredProviderKey,
  followUrlProvider = false,
  messages,
  onOtpRequired,
  onSessionSync,
}: UseLoginAuthValidationOptions) {
  const [bindings, setBindings] = useState<LoginAuthBindingItem[]>([]);
  const [bindingsLoadState, setBindingsLoadState] = useState<LoginAuthBindingsLoadState>("loading-bindings");
  const [isLoadingBindings, setIsLoadingBindings] = useState(false);
  const [viewState, setViewState] = useState<LoginAuthValidationViewState>("idle");
  const [errorMessage, setErrorMessage] = useState("");
  const [urlProvider, setUrlProvider] = useState<string | null>(preferredProviderKey ?? null);
  const [manualBindingId, setManualBindingId] = useState<number | null>(null);
  const [activeBindingId, setActiveBindingId] = useState<number | null>(null);
  const [activeBindingName, setActiveBindingName] = useState("");
  const [activeRequest, setActiveRequest] = useState<ActiveRequestMeta | null>(null);
  const pollingTimerRef = useRef<number | null>(null);
  const pollingInFlightRef = useRef(false);
  const [requestGuard] = useState(createLoginAuthRequestGuard);
  const selectedBindingId = followUrlProvider
    ? resolveInitialBindingId(bindings, urlProvider)
    : (manualBindingId ?? resolveInitialBindingId(bindings));
  const selectedBinding = resolveSelectedBinding(bindings, selectedBindingId);

  useEffect(() => {
    if (!followUrlProvider) {
      return;
    }

    const syncFromUrl = () => {
      setUrlProvider(new URLSearchParams(window.location.search).get('provider'));
    };

    window.addEventListener('popstate', syncFromUrl);
    return () => window.removeEventListener('popstate', syncFromUrl);
  }, [followUrlProvider]);

  const stopPolling = () => {
    if (pollingTimerRef.current !== null) {
      window.clearInterval(pollingTimerRef.current);
      pollingTimerRef.current = null;
    }
    pollingInFlightRef.current = false;
  };

  const resetFlow = () => {
    stopPolling();
    setActiveRequest(null);
    setActiveBindingName("");
    setErrorMessage("");
    setViewState("idle");
  };

  const resetSelectionState = (nextState: Extract<LoginAuthValidationViewState, "failed" | "cancelled" | "expired">, nextErrorMessage: string) => {
    stopPolling();
    setActiveRequest(null);
    setActiveBindingName("");
    setViewState(nextState);
    setErrorMessage(nextErrorMessage);
  };

  const fetchBindings = async () => {
    setIsLoadingBindings(true);
    setBindingsLoadState("loading-bindings");
    setErrorMessage("");

    try {
      const response = await gmFetch("/api/proxy/core/api/get_login_auth_bindings/", {
        method: "GET",
        headers: {
          "Content-Type": "application/json",
        },
        credentials: "include",
      });
      const responseData = await response.json();

      if (!response.ok || !responseData?.result || !Array.isArray(responseData?.data)) {
        throw new Error(responseData?.message || messages.loadMethodsFailed);
      }

      const nextBindings = responseData.data as LoginAuthBindingItem[];
      setBindings(nextBindings);
      setBindingsLoadState(resolveBindingsLoadState(nextBindings, false));
    } catch (error) {
      console.error("Failed to fetch login auth bindings:", error);
      setBindings([]);
      setBindingsLoadState("bindings-error");
      setErrorMessage(messages.loadMethodsFailed);
      setManualBindingId(null);
    } finally {
      setIsLoadingBindings(false);
    }
  };

  useEffect(() => {
    if (!enabled) {
      return;
    }

    const loadBindings = async () => {
      await fetchBindings();
    };

    void loadBindings();
  }, [enabled]);

  useEffect(() => {
    return () => {
      requestGuard.invalidate();
      if (pollingTimerRef.current !== null) {
        window.clearInterval(pollingTimerRef.current);
      }
    };
  }, [requestGuard]);

  const resolveTerminalStatus = async (statusData: LoginAuthStatusResponseData, generation: number) => {
    if (!requestGuard.shouldContinue(generation)) {
      return;
    }

    const status = statusData.status;

    if (status === "expired" || status === "failed" || status === "cancelled") {
      resetSelectionState(
        status,
        statusData.error_message
          || (status === "expired"
            ? messages.timedOut
            : status === "cancelled"
              ? messages.cancelled
              : messages.failed),
      );
      return;
    }

    if (status !== "success") {
      return;
    }

    setViewState("syncing-session");

    const loginResult = statusData.login_result;
    if (isOtpChallengeResult(loginResult)) {
      if (!requestGuard.shouldContinue(generation)) {
        return;
      }
      onOtpRequired(loginResult as LoginAuthLoginResult);
      return;
    }

    if (!isTokenReadyResult(loginResult)) {
      resetSelectionState("failed", messages.incompletePayload);
      return;
    }

    if (!requestGuard.shouldContinue(generation)) {
      return;
    }
    const synced = await onSessionSync(loginResult as LoginAuthLoginResult);
    if (!requestGuard.shouldContinue(generation)) {
      return;
    }
    if (!synced) {
      resetSelectionState("failed", messages.syncFailed);
    }
  };

  const pollStatus = async (requestMeta: ActiveRequestMeta, generation: number) => {
    if (pollingInFlightRef.current) {
      return;
    }

    pollingInFlightRef.current = true;
    try {
      const response = await gmFetch(
        `/api/proxy/core/api/login_auth_requests/${requestMeta.authRequestId}/status?poll_token=${encodeURIComponent(requestMeta.pollToken)}`,
        {
          method: "GET",
          headers: {
            "Content-Type": "application/json",
          },
          credentials: "include",
          cache: "no-store",
        },
      );
      const responseData = await response.json();
      if (!requestGuard.shouldContinue(generation)) {
        return;
      }

      if (!response.ok || !responseData?.result) {
        stopPolling();
        resetSelectionState("failed", responseData?.message || messages.queryStatusFailed);
        return;
      }

      const statusData = responseData.data as LoginAuthStatusResponseData;
      if (statusData.status === "pending") {
        return;
      }

      stopPolling();
      await resolveTerminalStatus(statusData, generation);
    } catch (error) {
      if (!requestGuard.shouldContinue(generation)) {
        return;
      }
      console.error("Failed to poll login auth status:", error);
      resetSelectionState("failed", messages.queryStatusFailed);
    } finally {
      pollingInFlightRef.current = false;
    }
  };

  const selectBinding = (bindingId: number) => {
    if (viewState === "starting" || viewState === "waiting" || viewState === "syncing-session") {
      return;
    }

    const binding = bindings.find((item) => item.id === bindingId);
    if (!binding) {
      return;
    }

    if (followUrlProvider) {
      const nextSearch = replaceSigninProviderParam(window.location.search, binding.provider_key);
      window.history.replaceState(window.history.state, '', `${window.location.pathname}${nextSearch}${window.location.hash}`);
      setUrlProvider(binding.provider_key);
    } else {
      setManualBindingId(binding.id);
    }
    setErrorMessage("");
  };

  const startLoginAuth = async (binding: LoginAuthBindingItem) => {
    stopPolling();
    requestGuard.invalidate();
    const generation = requestGuard.begin();
    setErrorMessage("");
    if (followUrlProvider) {
      const nextSearch = replaceSigninProviderParam(window.location.search, binding.provider_key);
      window.history.replaceState(window.history.state, '', `${window.location.pathname}${nextSearch}${window.location.hash}`);
      setUrlProvider(binding.provider_key);
    } else {
      setManualBindingId(binding.id);
    }
    setActiveBindingId(binding.id);
    setActiveBindingName(binding.name);
    setViewState("starting");

    try {
      const safeCallbackUrl = toSafeRelativeCallbackUrl(callbackUrl);
      const response = await gmFetch("/api/proxy/core/api/start_login_auth/", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        credentials: "include",
        body: JSON.stringify({
          binding_id: binding.id,
          callback_url: safeCallbackUrl,
          redirect_origin: window.location.origin,
          ...(legacyThirdLoginCode
            ? {
              legacy_external_callback_url: callbackUrl,
              legacy_third_login_code: legacyThirdLoginCode,
            }
            : {}),
        }),
      });
      const responseData = await response.json();
      if (!requestGuard.shouldContinue(generation)) {
        return;
      }

      if (!response.ok || !responseData?.result) {
        resetSelectionState("failed", responseData?.message || messages.startFailed);
        return;
      }

      const startData = responseData.data as StartLoginAuthResponseData;
      if (!requestGuard.shouldContinue(generation)) {
        return;
      }
      const openedWindow = window.open(startData.login_url, "_blank");
      if (!openedWindow) {
        resetSelectionState("failed", messages.popupBlocked);
        return;
      }

      openedWindow.focus();

      const nextRequest = {
        authRequestId: startData.auth_request_id,
        pollToken: startData.poll_token,
        expiresAt: startData.expires_at,
      };
      setActiveRequest(nextRequest);
      setViewState("waiting");

      void pollStatus(nextRequest, generation);
      if (!requestGuard.shouldContinue(generation)) {
        return;
      }
      pollingTimerRef.current = window.setInterval(() => {
        void pollStatus(nextRequest, generation);
      }, 3000);
    } catch (error) {
      if (!requestGuard.shouldContinue(generation)) {
        return;
      }
      console.error("Failed to start login auth:", error);
      resetSelectionState("failed", messages.startFailed);
    }
  };

  const startSelectedBindingLogin = async () => {
    if (!selectedBinding) {
      return;
    }

    await startLoginAuth(selectedBinding);
  };

  return {
    bindings,
    bindingsLoadState,
    isLoadingBindings,
    viewState,
    errorMessage,
    selectedBinding,
    selectedBindingId,
    activeBindingId,
    activeBindingName,
    activeRequest,
    selectBinding,
    reloadBindings: fetchBindings,
    startLoginAuth,
    startSelectedBindingLogin,
    resetFlow,
  };
}
