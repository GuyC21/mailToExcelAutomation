/**
 * Authentication Context Provider.
 *
 * Manages Supabase GoTrue identity state, adaptive storage persistence,
 * idle/max-age timeout enforcement, and approval status synchronization.
 */
import React, { useState, useCallback, useMemo } from 'react';
import { isSupabaseConfigured, supabase } from '../api/supabase';
import { setAuthToken } from '../api/client';
import { AuthContext } from './contexts';
import { useAuthSessionSync } from '../hooks/useAuthSessionSync';
import { useSessionMonitor } from '../hooks/useSessionMonitor';
import {
  clearAllAuthStorage, clearLogoutReason, initSessionMeta,
  setPersistenceMode, stashLogoutReason, updateSessionMetaFlags,
} from '../utils/authStorage';
import {
  assertSupabaseConfigured, fetchCurrentUserProfile,
  requestDemoSession, syncRegisteredProfile, translateAuthError,
} from '../utils/authHelpers';

/**
 * Provides global authentication state, session timeout warning controls, and auth actions.
 * @component
 * @param {{ children: React.ReactNode }} props - Child tree to wrap with auth context.
 * @returns {JSX.Element}
 */
export function AuthProvider({ children }) {
  const [session, setSession] = useState(null);
  const [user, setUser] = useState(null);
  const [profile, setProfile] = useState(null);
  const [isLoading, setIsLoading] = useState(isSupabaseConfigured);
  const [authError, setAuthError] = useState(null);

  const fetchUserProfile = useCallback(async (token) => {
    const data = await fetchCurrentUserProfile(token);
    setProfile(data);
    return data;
  }, []);

  const logout = useCallback(async (options = {}) => {
    const reason = typeof options?.reason === 'string' ? options.reason : null;
    try { await supabase.auth.signOut({ scope: 'local' }); } catch { /* Ignore signout errors */ }
    clearAllAuthStorage();
    if (reason) stashLogoutReason(reason);
    else clearLogoutReason();
    setSession(null);
    setUser(null);
    setProfile(null);
    setAuthToken(null);
    setAuthError(null);
    window.dispatchEvent(new CustomEvent('billingstream:logged_out'));
  }, []);

  useAuthSessionSync({ fetchUserProfile, logout, setSession, setUser, setProfile, setIsLoading });

  const login = useCallback(async (email, password, { rememberMe = false } = {}) => {
    setAuthError(null);
    try {
      assertSupabaseConfigured(isSupabaseConfigured);
      clearLogoutReason();
      setPersistenceMode(rememberMe ? 'local' : 'session');
      const { data, error } = await supabase.auth.signInWithPassword({ email: email.trim(), password });
      if (error) throw new Error(translateAuthError(error, 'שגיאה בהתחברות למערכת'));
      if (data.session) {
        initSessionMeta({ userId: data.user?.id || null, isDemo: false });
        setSession(data.session);
        setUser(data.user);
        const fetchedProfile = await fetchUserProfile(data.session.access_token);
        updateSessionMetaFlags({ userId: data.user?.id || null, isDemo: Boolean(fetchedProfile?.is_demo) });
        return { user: data.user, profile: fetchedProfile };
      }
      return { user: data.user, profile: null };
    } catch (err) { setAuthError(err.message); throw err; }
  }, [fetchUserProfile]);

  const register = useCallback(async (email, password, fullName) => {
    setAuthError(null);
    try {
      assertSupabaseConfigured(isSupabaseConfigured);
      clearLogoutReason();
      setPersistenceMode('session');
      const { data, error } = await supabase.auth.signUp({
        email: email.trim(), password, options: { data: { full_name: fullName.trim() } },
      });
      if (error) throw new Error(translateAuthError(error, 'שגיאה ביצירת החשבון'));
      if (data.session) {
        initSessionMeta({ userId: data.user?.id || null, isDemo: false });
        const synced = await syncRegisteredProfile(data.session.access_token, fullName);
        if (synced) setProfile(synced);
        return { user: data.user, profile: synced };
      }
      return { user: data.user, profile: null };
    } catch (err) { setAuthError(err.message); throw err; }
  }, []);

  const refreshProfile = useCallback(async () => (
    session?.access_token ? fetchUserProfile(session.access_token) : null
  ), [session, fetchUserProfile]);

  const loginAsDemo = useCallback(async (options = {}) => {
    setAuthError(null);
    try {
      assertSupabaseConfigured(isSupabaseConfigured);
      clearLogoutReason();
      setPersistenceMode('session');
      const demoData = await requestDemoSession(options);
      initSessionMeta({ userId: demoData.profile?.id || null, isDemo: true });
      setAuthToken(demoData.access_token);
      const { data, error } = await supabase.auth.setSession({
        access_token: demoData.access_token, refresh_token: demoData.refresh_token,
      });
      if (error) throw new Error(translateAuthError(error, 'שגיאה בכניסה למצב דמו'));
      const activeSession = data?.session || { access_token: demoData.access_token, refresh_token: demoData.refresh_token };
      const activeUser = data?.user || activeSession?.user || null;
      const activeProfile = demoData.profile || (activeSession?.access_token ? await fetchUserProfile(activeSession.access_token) : null);
      setSession(activeSession); setUser(activeUser); setProfile(activeProfile);
      return { user: activeUser, profile: activeProfile };
    } catch (err) { setAuthError(err.message); throw err; }
  }, [fetchUserProfile]);

  const handleSessionExpire = useCallback((reason) => logout({ reason }), [logout]);
  const { isWarningOpen, remainingSeconds, staySignedIn } = useSessionMonitor({
    isAuthenticated: Boolean(user && session),
    isDemo: Boolean(profile?.is_demo),
    userId: user?.id || null,
    onExpire: handleSessionExpire,
  });

  const value = useMemo(() => ({
    session, user, profile, isLoading, authError,
    isAuthenticated: Boolean(user && session),
    isApproved: profile?.status === 'APPROVED',
    isAdmin: profile?.role === 'ADMIN',
    isDemo: Boolean(profile?.is_demo),
    sessionWarning: { isOpen: isWarningOpen, remainingSeconds, staySignedIn },
    login, loginAsDemo, register, logout, refreshProfile,
  }), [
    session, user, profile, isLoading, authError, isWarningOpen, remainingSeconds,
    staySignedIn, login, loginAsDemo, register, logout, refreshProfile,
  ]);
  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
