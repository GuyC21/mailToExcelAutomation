/**
 * Supabase Auth Lifecycle Synchronization Hook.
 *
 * Restores initial sessions, subscribes to GoTrue auth state transitions,
 * and bridges backend 401 expiration events to AuthProvider logout.
 */
import { useEffect } from 'react';
import { isSupabaseConfigured, supabase } from '../api/supabase';
import { setAuthToken } from '../api/client';

/**
 * Synchronizes React auth state with Supabase GoTrue lifecycle events.
 * @param {{
 *   fetchUserProfile: (token: string) => Promise<object|null>,
 *   logout: (options?: { reason?: string }) => Promise<void>,
 *   setSession: (session: object|null) => void,
 *   setUser: (user: object|null) => void,
 *   setProfile: (profile: object|null) => void,
 *   setIsLoading: (loading: boolean) => void,
 * }} params - State setters and callbacks from AuthProvider.
 */
export function useAuthSessionSync({
  fetchUserProfile,
  logout,
  setSession,
  setUser,
  setProfile,
  setIsLoading,
}) {
  useEffect(() => {
    if (!isSupabaseConfigured) return undefined;
    let isMounted = true;
    let bootHandled = false;

    async function initializeAuth() {
      try {
        const { data: { session: initialSession } } = await supabase.auth.getSession();
        bootHandled = true;
        if (isMounted && initialSession) {
          setSession(initialSession);
          setUser(initialSession.user);
          await fetchUserProfile(initialSession.access_token);
        }
      } catch (err) {
        console.error('Error restoring session:', err);
      } finally {
        if (isMounted) setIsLoading(false);
      }
    }

    initializeAuth();

    const { data: { subscription } } = supabase.auth.onAuthStateChange(async (event, newSession) => {
      if (!isMounted || (event === 'INITIAL_SESSION' && bootHandled)) return;
      setSession(newSession);
      setUser(newSession?.user || null);
      if (newSession?.access_token) await fetchUserProfile(newSession.access_token);
      else {
        setAuthToken(null);
        setProfile(null);
      }
      setIsLoading(false);
    });

    const handleExpired = (e) => logout({ reason: e?.detail?.reason || 'token_expired' });
    window.addEventListener('billingstream:auth_expired', handleExpired);
    return () => {
      isMounted = false;
      subscription?.unsubscribe();
      window.removeEventListener('billingstream:auth_expired', handleExpired);
    };
  }, [fetchUserProfile, logout, setIsLoading, setProfile, setSession, setUser]);
}
