/**
 * Idle Session Timeout Warning Modal Component.
 */
import React, { useId } from 'react';
import { Clock, LogOut, ShieldCheck } from 'lucide-react';
import { useAuth } from '../../hooks/useAuth';

/**
 * Formats remaining seconds into a zero-padded MM:SS countdown string.
 * @param {number} totalSeconds - Whole seconds remaining before logout.
 * @returns {string} Formatted MM:SS string.
 */
function formatCountdown(totalSeconds) {
  const safe = Math.max(0, Math.floor(totalSeconds || 0));
  const mins = String(Math.floor(safe / 60)).padStart(2, '0');
  const secs = String(safe % 60).padStart(2, '0');
  return `${mins}:${secs}`;
}

/**
 * Accessible RTL warning modal displayed shortly before an idle auto-logout,
 * allowing the user to extend their session or sign out immediately.
 * @component
 * @returns {JSX.Element|null}
 */
export default function SessionTimeoutModal() {
  const { sessionWarning, logout } = useAuth();
  const titleId = useId();

  if (!sessionWarning?.isOpen) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center p-[0.75rem] sm:p-[1rem] bg-gray-900/60 backdrop-blur-sm animate-fade-in"
      dir="rtl"
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
    >
      <div className="bg-white rounded-2xl shadow-2xl border border-gray-100 w-full max-w-[min(94vw,28rem)] overflow-hidden">
        <div className="p-5 sm:p-6 space-y-4 text-right">
          <div className="flex items-start gap-3">
            <div className="w-11 h-11 rounded-xl bg-amber-100 text-amber-700 flex items-center justify-center flex-shrink-0">
              <Clock className="w-6 h-6" />
            </div>
            <div className="min-w-0 flex-1">
              <h2 id={titleId} className="text-lg font-bold text-gray-900">
                החיבור עומד להסתיים עקב חוסר פעילות
              </h2>
              <p className="text-xs text-gray-500 mt-0.5">
                לשמירה על אבטחת המידע הפיננסי, המערכת מנתקת חיבורים שאינם פעילים.
              </p>
            </div>
          </div>

          <div className="bg-amber-50 border border-amber-200 rounded-xl p-4 flex items-center justify-between gap-3">
            <span className="text-xs sm:text-sm font-medium text-amber-900">
              זמן שנותר עד לניתוק אוטומטי:
            </span>
            <span
              dir="ltr"
              className="font-mono text-lg sm:text-xl font-bold text-amber-800 bg-white px-3 py-1 rounded-lg border border-amber-200 shadow-2xs"
            >
              {formatCountdown(sessionWarning.remainingSeconds)}
            </span>
          </div>
        </div>

        <div className="bg-gray-50 px-5 sm:px-6 py-4 flex flex-col-reverse sm:flex-row justify-end gap-3 border-t border-gray-100">
          <button
            type="button"
            onClick={() => logout()}
            className="w-full sm:w-auto min-h-[44px] px-4 py-2.5 border border-gray-300 rounded-xl text-gray-700 hover:bg-gray-100 transition text-sm font-medium flex items-center justify-center gap-2 cursor-pointer"
          >
            <LogOut className="w-4 h-4 text-gray-500" />
            <span>התנתק עכשיו</span>
          </button>
          <button
            type="button"
            onClick={sessionWarning.staySignedIn}
            className="w-full sm:w-auto min-h-[44px] px-5 py-2.5 bg-blue-600 hover:bg-blue-700 active:bg-blue-800 text-white rounded-xl transition text-sm font-semibold shadow-sm flex items-center justify-center gap-2 cursor-pointer"
          >
            <ShieldCheck className="w-4 h-4" />
            <span>הישאר מחובר</span>
          </button>
        </div>
      </div>
    </div>
  );
}
