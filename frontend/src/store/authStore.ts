import { create } from "zustand";

import type { User } from "../types/auth";

const TOKEN_KEY = "webmind_access_token";
const USER_KEY = "webmind_auth_user";

function loadSessionToken(): string | null {
  try {
    return window.sessionStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

function loadSessionUser(): User | null {
  try {
    const raw = window.sessionStorage.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

interface AuthState {
  token: string | null;
  user: User | null;
  setSession: (token: string, user: User) => void;
  setUser: (user: User) => void;
  clearSession: () => void;
}

export const useAuthStore = create<AuthState>((set) => ({
  token: loadSessionToken(),
  user: loadSessionUser(),
  setSession: (token, user) => {
    try {
      window.sessionStorage.setItem(TOKEN_KEY, token);
      window.sessionStorage.setItem(USER_KEY, JSON.stringify(user));
    } catch {
      // Memory state remains active if sessionStorage is restricted.
    }
    set({ token, user });
  },
  setUser: (user) => {
    try {
      window.sessionStorage.setItem(USER_KEY, JSON.stringify(user));
    } catch {
      // Ignore storage errors.
    }
    set({ user });
  },
  clearSession: () => {
    try {
      window.sessionStorage.removeItem(TOKEN_KEY);
      window.sessionStorage.removeItem(USER_KEY);
    } catch {
      // Ignore storage errors.
    }
    set({ token: null, user: null });
  },
}));
