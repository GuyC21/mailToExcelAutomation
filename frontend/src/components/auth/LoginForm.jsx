/**
 * Credentials Login Form Component.
 */
import React, { useId, useState } from 'react';
import { ArrowLeft, Lock, Mail, RefreshCw } from 'lucide-react';

/**
 * Renders the email/password login form with an opt-in "Remember me" toggle.
 * Defaults to ephemeral sessionStorage persistence unless explicitly opted in.
 * @component
 * @param {{
 *   onSubmit: (credentials: { email: string, password: string, rememberMe: boolean }) => Promise<void>,
 *   isSubmitting: boolean,
 *   disabled?: boolean,
 * }} props - Submission callback and loading/disabled flags.
 * @returns {JSX.Element}
 */
export default function LoginForm({ onSubmit, isSubmitting, disabled = false }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [rememberMe, setRememberMe] = useState(false);
  const baseId = useId();

  const handleFormSubmit = async (e) => {
    e.preventDefault();
    await onSubmit({ email, password, rememberMe });
  };

  return (
    <form onSubmit={handleFormSubmit} className="space-y-5">
      <div>
        <label htmlFor={`${baseId}-email`} className="block text-xs font-semibold text-gray-700 mb-1.5 mr-1">
          כתובת אימייל
        </label>
        <div className="relative">
          <input
            id={`${baseId}-email`}
            type="email"
            dir="ltr"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            placeholder="name@company.com"
            className="w-full px-4 py-3 pr-10 text-sm border border-gray-200 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition outline-none text-left"
          />
          <Mail className="w-4 h-4 text-gray-400 absolute right-3.5 top-3.5 pointer-events-none" />
        </div>
      </div>

      <div>
        <label htmlFor={`${baseId}-pass`} className="block text-xs font-semibold text-gray-700 mb-1.5 mr-1">
          סיסמה
        </label>
        <div className="relative">
          <input
            id={`${baseId}-pass`}
            type="password"
            dir="ltr"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="••••••••"
            className="w-full px-4 py-3 pr-10 text-sm border border-gray-200 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-blue-500 transition outline-none text-left"
          />
          <Lock className="w-4 h-4 text-gray-400 absolute right-3.5 top-3.5 pointer-events-none" />
        </div>
      </div>

      <div className="pt-0.5">
        <label htmlFor={`${baseId}-remember`} className="flex items-start gap-2.5 cursor-pointer select-none">
          <input
            id={`${baseId}-remember`}
            type="checkbox"
            checked={rememberMe}
            onChange={(e) => setRememberMe(e.target.checked)}
            className="mt-0.5 w-4 h-4 rounded border-gray-300 text-blue-600 focus:ring-blue-500 cursor-pointer"
          />
          <span className="text-xs text-gray-700 leading-snug">
            <span className="font-medium block">השאר אותי מחובר במכשיר זה (עד 12 שעות)</span>
            <span className="text-[11px] text-gray-400 block mt-0.5">
              ללא סימון, החיבור ייסגר אוטומטית עם סגירת הדפדפן
            </span>
          </span>
        </label>
      </div>

      <button
        type="submit"
        disabled={isSubmitting || disabled}
        className="w-full min-h-[44px] py-3 px-4 bg-blue-600 hover:bg-blue-700 active:bg-blue-800 text-white font-medium rounded-xl shadow-lg shadow-blue-100 flex items-center justify-center gap-2 transition disabled:opacity-60 disabled:cursor-not-allowed text-sm cursor-pointer"
      >
        {isSubmitting ? (
          <><RefreshCw className="w-4 h-4 animate-spin" /><span>מאמת נתונים...</span></>
        ) : (
          <><span>התחבר למערכת</span><ArrowLeft className="w-4 h-4" /></>
        )}
      </button>
    </form>
  );
}
