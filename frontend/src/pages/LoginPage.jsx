/**
 * Login Page Orchestrator Component.
 */
import React, { useEffect, useState } from 'react';
import { Link, useNavigate, useLocation } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
import { useDemoAvailability } from '../hooks/useDemoAvailability';
import { isSupabaseConfigured } from '../api/supabase';
import { clearLogoutReason, readLogoutReason } from '../utils/authStorage';
import LoginForm from '../components/auth/LoginForm';
import DemoLoginCard from '../components/auth/DemoLoginCard';
import { AlertCircle, Clock, ShieldCheck } from 'lucide-react';

/**
 * Orchestrates the Hebrew RTL login screen backed by Supabase GoTrue authentication,
 * displaying session expiration notices and cold-start resilient Demo Visitor access.
 * @component
 * @returns {JSX.Element}
 */
export default function LoginPage() {
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [isDemoSubmitting, setIsDemoSubmitting] = useState(false);
  const [isSlowDemoWakeup, setIsSlowDemoWakeup] = useState(false);
  const [errorMessage, setErrorMessage] = useState('');
  const [sessionNotice, setSessionNotice] = useState(() => readLogoutReason());

  const { login, loginAsDemo, isAuthenticated } = useAuth();
  const { demoVisible, isWakingBackend, markDemoDisabled } = useDemoAvailability({
    enabled: isSupabaseConfigured,
  });
  const navigate = useNavigate();
  const location = useLocation();
  const fromPath = location.state?.from?.pathname || '/dashboard';

  useEffect(() => {
    // Clear persisted reason after mount so StrictMode double-renders still see it,
    // while future manual page refreshes start clean.
    clearLogoutReason();
  }, []);

  const redirectAfterAuth = (res) => {
    if (res?.profile && res.profile.status !== 'APPROVED') {
      navigate('/pending-approval', { replace: true });
    } else {
      navigate(fromPath, { replace: true });
    }
  };

  const handleLoginSubmit = async ({ email, password, rememberMe }) => {
    setErrorMessage('');
    setSessionNotice('');
    setIsSubmitting(true);
    try {
      const res = await login(email, password, { rememberMe });
      redirectAfterAuth(res);
    } catch (err) {
      setErrorMessage(err.message || 'שם משתמש או סיסמה שגויים');
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDemoLogin = async () => {
    setErrorMessage('');
    setSessionNotice('');
    setIsSlowDemoWakeup(isWakingBackend);
    setIsDemoSubmitting(true);
    try {
      const res = await loginAsDemo({
        onSlowWakeup: () => setIsSlowDemoWakeup(true),
      });
      redirectAfterAuth(res);
    } catch (err) {
      if (err?.status === 404) markDemoDisabled();
      setErrorMessage(err.message || 'שגיאה בכניסה לחשבון הדמו');
    } finally {
      setIsDemoSubmitting(false);
      setIsSlowDemoWakeup(false);
    }
  };

  return (
    <div className="w-full max-w-md mx-auto my-auto py-8 px-4" dir="rtl">
      <div className="bg-white rounded-2xl shadow-xl border border-gray-100 p-6 sm:p-10">
        <div className="text-center mb-8">
          <div className="w-14 h-14 bg-blue-600 rounded-2xl flex items-center justify-center text-white text-3xl font-extrabold mx-auto shadow-md shadow-blue-200 mb-4">
            B
          </div>
          <h1 className="text-2xl font-bold text-gray-900 tracking-tight">כניסה למערכת</h1>
          <p className="text-sm text-gray-500 mt-1">BillingStream AI • אוטומציה ובקרה פיננסית</p>
        </div>

        {!isSupabaseConfigured && (
          <div className="mb-6 p-4 bg-amber-50 border border-amber-200 rounded-xl flex items-start gap-3 text-amber-800 text-xs leading-relaxed">
            <AlertCircle className="w-4 h-4 flex-shrink-0 mt-0.5 text-amber-600" />
            <div>שירות האימות (Supabase) אינו מוגדר בסביבה זו. יש להגדיר <code>VITE_SUPABASE_URL</code> ו-<code>VITE_SUPABASE_ANON_KEY</code>.</div>
          </div>
        )}

        {!isAuthenticated && sessionNotice && (
          <div className="mb-6 p-4 bg-amber-50 border border-amber-200 rounded-xl flex items-start gap-3 text-amber-900 text-xs sm:text-sm animate-fade-in" role="status">
            <Clock className="w-5 h-5 flex-shrink-0 mt-0.5 text-amber-600" />
            <div className="flex-1 leading-relaxed">{sessionNotice}</div>
          </div>
        )}

        {errorMessage && (
          <div className="mb-6 p-4 bg-red-50 border border-red-200 rounded-xl flex items-start gap-3 text-red-700 text-sm animate-fade-in">
            <AlertCircle className="w-5 h-5 flex-shrink-0 mt-0.5" />
            <div className="flex-1">{errorMessage}</div>
          </div>
        )}

        <LoginForm
          onSubmit={handleLoginSubmit}
          isSubmitting={isSubmitting}
          disabled={isDemoSubmitting || !isSupabaseConfigured}
        />

        {demoVisible && isSupabaseConfigured && (
          <DemoLoginCard
            onDemoLogin={handleDemoLogin}
            isLoading={isDemoSubmitting}
            isSlowWakeup={isSlowDemoWakeup}
            isWakingBackend={isWakingBackend}
            disabled={isSubmitting || isDemoSubmitting}
          />
        )}

        <div className="mt-8 pt-6 border-t border-gray-100 text-center text-sm text-gray-600">
          עדיין אין לך חשבון?{' '}
          <Link to="/register" className="font-semibold text-blue-600 hover:text-blue-700 hover:underline">
            הרשם כאן
          </Link>
        </div>

        <div className="mt-6 flex items-center justify-center gap-1.5 text-xs text-gray-400">
          <ShieldCheck className="w-4 h-4 text-emerald-500" />
          <span>מאובטח באמצעות Supabase JWT & אישור מנהל</span>
        </div>
      </div>
    </div>
  );
}
