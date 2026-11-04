"use client";

import { useRouter } from "next/navigation";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";

import { api, getToken, setToken, setUnauthorizedHandler, type User } from "@/lib/api";

interface AuthState {
  user: User | null;
  /** True until we know whether a saved token is still valid. */
  loading: boolean;
  signIn: (email: string, password: string) => Promise<void>;
  signOut: () => Promise<void>;
}

const AuthContext = createContext<AuthState | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const router = useRouter();
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);

  // Restore the session when the page loads.
  useEffect(() => {
    if (!getToken()) {
      setLoading(false);
      return;
    }

    api
      .me()
      .then(setUser)
      .catch(() => setToken(null))
      .finally(() => setLoading(false));
  }, []);

  // Any expired or revoked token anywhere in the app ends the session.
  useEffect(() => {
    setUnauthorizedHandler(() => {
      setToken(null);
      setUser(null);
      router.replace("/login");
    });

    return () => setUnauthorizedHandler(null);
  }, [router]);

  const signIn = useCallback(async (email: string, password: string) => {
    const token = await api.login(email, password);
    setToken(token);

    try {
      setUser(await api.me());
    } catch (error) {
      setToken(null);
      throw error;
    }
  }, []);

  const signOut = useCallback(async () => {
    try {
      // Revokes the token on the server so a stolen copy stops working.
      await api.logout();
    } catch {
      // Sign out locally even if the server cannot be reached.
    }

    setToken(null);
    setUser(null);
    router.replace("/login");
  }, [router]);

  const value = useMemo(
    () => ({ user, loading, signIn, signOut }),
    [user, loading, signIn, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth(): AuthState {
  const context = useContext(AuthContext);

  if (!context) throw new Error("useAuth must be used inside <AuthProvider>.");

  return context;
}

/** For pages that need a signed-in user: redirects to /login when there is none. */
export function useRequireUser(): { user: User | null; loading: boolean } {
  const { user, loading } = useAuth();
  const router = useRouter();

  useEffect(() => {
    if (!loading && !user) router.replace("/login");
  }, [loading, user, router]);

  return { user, loading };
}
