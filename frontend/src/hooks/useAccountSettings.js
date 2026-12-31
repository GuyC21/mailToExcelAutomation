/**
 * Custom hook encapsulating self-service password updates and complete account erasure.
 */
import { useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { apiRequest, setAuthToken } from '../api/client';
import { isSupabaseConfigured, supabase } from '../api/supabase';

/**
 * Manages network state and session lifecycle transitions for `/settings`.
 * @param {{
 *   isDemo: boolean,
 *   logout: (options?: { reason?: string }) => Promise<void>,
 * }} params - Active auth flags and sign-out callback from `useAuth()`.
 * @returns {{
 *   isChangingPassword: boolean,
 *   passwordError: string,
 *   passwordSuccess: string,
 *   isDeletingAccount: boolean,
 *   deleteError: string,
 *   clearDeleteError: () => void,
 *   changePassword: (payload: { currentPassword: string, newPassword: string }) => Promise<boolean>,
 *   deleteAccount: () => Promise<boolean>,
 * }}
 */
export function useAccountSettings({ isDemo, logout }) {
  const navigate = useNavigate();
  const [isChangingPassword, setIsChangingPassword] = useState(false);
  const [passwordError, setPasswordError] = useState('');
  const [passwordSuccess, setPasswordSuccess] = useState('');
  const [isDeletingAccount, setIsDeletingAccount] = useState(false);
  const [deleteError, setDeleteError] = useState('');

  const clearDeleteError = useCallback(() => {
    setDeleteError('');
  }, []);

  const changePassword = useCallback(
    async ({ currentPassword, newPassword }) => {
      if (isDemo) return false;
      setPasswordError('');
      setPasswordSuccess('');
      setIsChangingPassword(true);
      try {
        const res = await apiRequest('/api/account/password', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            current_password: currentPassword,
            new_password: newPassword,
          }),
        });

        if (isSupabaseConfigured && res?.access_token && res?.refresh_token) {
          setAuthToken(res.access_token);
          await supabase.auth.setSession({
            access_token: res.access_token,
            refresh_token: res.refresh_token,
          });
        }

        setPasswordSuccess(res?.message || 'הסיסמה עודכנה בהצלחה.');
        return true;
      } catch (err) {
        setPasswordError(err?.message || 'שגיאה בעדכון הסיסמה');
        return false;
      } finally {
        setIsChangingPassword(false);
      }
    },
    [isDemo],
  );

  const deleteAccount = useCallback(async () => {
    if (isDemo) return false;
    setDeleteError('');
    setIsDeletingAccount(true);
    try {
      await apiRequest('/api/account', { method: 'DELETE' });
      await logout({ reason: 'account_deleted' });
      navigate('/login', { replace: true });
      return true;
    } catch (err) {
      setDeleteError(err?.message || 'שגיאה במחיקת המשתמש. נסה שוב בעוד מספר רגעים.');
      setIsDeletingAccount(false);
      return false;
    }
  }, [isDemo, logout, navigate]);

  return {
    isChangingPassword,
    passwordError,
    passwordSuccess,
    isDeletingAccount,
    deleteError,
    clearDeleteError,
    changePassword,
    deleteAccount,
  };
}
