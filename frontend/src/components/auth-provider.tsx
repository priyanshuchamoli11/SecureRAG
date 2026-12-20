"use client";

import * as React from "react";

import { getMe, login as apiLogin, registerOrganization as apiRegisterOrg } from "@/lib/api";
import type {
  LoginPayload,
  Organization,
  RegisterOrganizationPayload,
  TokenResponse,
  User,
} from "@/types/auth";

// Note: Access tokens are kept in localStorage during early local development.
// Migrate to HttpOnly, Secure, SameSite cookies during Phase 7 security hardening.
const TOKEN_STORAGE_KEY = "securerag_access_token";

interface AuthContextValue {
  token: string | null;
  user: User | null;
  organization: Organization | null;
  isLoading: boolean;
  login: (payload: LoginPayload) => Promise<void>;
  registerOrganization: (payload: RegisterOrganizationPayload) => Promise<void>;
  logout: () => void;
}

const AuthContext = React.createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [token, setToken] = React.useState<string | null>(null);
  const [user, setUser] = React.useState<User | null>(null);
  const [organization, setOrganization] = React.useState<Organization | null>(null);
  const [isLoading, setIsLoading] = React.useState(true);

  const applySession = React.useCallback((response: TokenResponse) => {
    window.localStorage.setItem(TOKEN_STORAGE_KEY, response.access_token);
    setToken(response.access_token);
    setUser(response.user);
    setOrganization(response.organization);
  }, []);

  const logout = React.useCallback(() => {
    window.localStorage.removeItem(TOKEN_STORAGE_KEY);
    setToken(null);
    setUser(null);
    setOrganization(null);
  }, []);

  React.useEffect(() => {
    let active = true;
    const savedToken = window.localStorage.getItem(TOKEN_STORAGE_KEY);

    async function hydrate() {
      if (!savedToken) {
        if (active) setIsLoading(false);
        return;
      }

      try {
        const me = await getMe(savedToken);
        if (!active) return;
        setToken(savedToken);
        setUser(me.user);
        setOrganization(me.organization);
      } catch {
        if (!active) return;
        window.localStorage.removeItem(TOKEN_STORAGE_KEY);
        setToken(null);
        setUser(null);
        setOrganization(null);
      } finally {
        if (active) setIsLoading(false);
      }
    }

    void hydrate();
    return () => {
      active = false;
    };
  }, []);

  const login = React.useCallback(
    async (payload: LoginPayload) => {
      const response = await apiLogin(payload);
      applySession(response);
    },
    [applySession],
  );

  const registerOrganization = React.useCallback(
    async (payload: RegisterOrganizationPayload) => {
      const response = await apiRegisterOrg(payload);
      applySession(response);
    },
    [applySession],
  );

  const value = React.useMemo<AuthContextValue>(
    () => ({
      token,
      user,
      organization,
      isLoading,
      login,
      registerOrganization,
      logout,
    }),
    [token, user, organization, isLoading, login, registerOrganization, logout],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthContextValue {
  const ctx = React.useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used within an AuthProvider.");
  }
  return ctx;
}
