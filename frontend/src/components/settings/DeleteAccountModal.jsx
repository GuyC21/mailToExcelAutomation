/**
 * Hebrew Account Deletion Explanation & Explicit Confirmation Popup Modal.
 */
import React, { useEffect, useId, useState } from 'react';
import { AlertCircle, RefreshCw, ShieldAlert } from 'lucide-react';
import DeleteAccountImpactList from './DeleteAccountImpactList';

const CONFIRM_KEYWORD = 'מחק';

/**
 * Accessible RTL confirmation dialog explaining every deleted artifact and
 * system impact in Hebrew before permanently deleting the user account.
 * @component
 * @param {{
 *   isOpen: boolean,
 *   email?: string,
 *   isDeleting: boolean,
 *   errorMessage?: string,
 *   onConfirm: () => void,
 *   onCancel: () => void,
 * }} props
 * @returns {JSX.Element|null}
 */
export default function DeleteAccountModal({
  isOpen,
  email = '',
  isDeleting,
  errorMessage = '',
  onConfirm,
  onCancel,
}) {
  const titleId = useId();
  const inputId = useId();
  const [confirmText, setConfirmText] = useState('');

  useEffect(() => {
    if (!isOpen) return undefined;
    const onKeyDown = (e) => {
      if (e.key === 'Escape' && !isDeleting) {
        setConfirmText('');
        onCancel();
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
  }, [isOpen, isDeleting, onCancel]);

  if (!isOpen) return null;

  const isConfirmed = confirmText.trim() === CONFIRM_KEYWORD;
  const handleDismiss = () => {
    if (isDeleting) return;
    setConfirmText('');
    onCancel();
  };

  const handleFormSubmit = (e) => {
    e.preventDefault();
    if (!isConfirmed || isDeleting) return;
    onConfirm();
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 p-3 sm:p-4 animate-fade-in"
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
      dir="rtl"
      onClick={handleDismiss}
    >
      <div
        className="bg-white rounded-2xl shadow-2xl border border-gray-200 w-full max-w-xl max-h-[90vh] flex flex-col overflow-hidden"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="p-4 sm:p-6 border-b border-gray-100 flex items-start gap-3">
          <div className="w-10 h-10 rounded-xl bg-red-100 text-red-600 flex items-center justify-center flex-shrink-0">
            <ShieldAlert className="w-5 h-5" aria-hidden="true" />
          </div>
          <div className="min-w-0">
            <h3 id={titleId} className="text-lg sm:text-xl font-extrabold text-gray-900">
              מחיקת משתמש וכל הנתונים המשויכים אליו
            </h3>
            <p className="text-xs sm:text-sm text-gray-500 mt-0.5 truncate">
              משתמש למחיקה: <strong dir="ltr" className="text-gray-800">{email || '—'}</strong>
            </p>
          </div>
        </div>

        <form onSubmit={handleFormSubmit} className="flex-1 overflow-y-auto p-4 sm:p-6 space-y-4">
          <DeleteAccountImpactList />

          {errorMessage ? (
            <div className="p-3.5 bg-red-50 border border-red-200 rounded-xl flex items-start gap-2.5 text-red-700 text-xs sm:text-sm">
              <AlertCircle className="w-4 h-4 flex-shrink-0 mt-0.5" aria-hidden="true" />
              <span>{errorMessage}</span>
            </div>
          ) : null}

          <div className="pt-1">
            <label htmlFor={inputId} className="block text-xs sm:text-sm font-semibold text-gray-800 mb-1.5">
              לאישור סופי של המחיקה, הקלד <span className="text-red-600 font-extrabold">&quot;{CONFIRM_KEYWORD}&quot;</span> בתיבה למטה:
            </label>
            <input
              id={inputId}
              type="text"
              value={confirmText}
              disabled={isDeleting}
              onChange={(e) => setConfirmText(e.target.value)}
              placeholder={`הקלד "${CONFIRM_KEYWORD}" לאישור`}
              autoComplete="off"
              className="w-full px-3.5 py-2.5 text-sm border border-gray-300 rounded-xl focus:ring-2 focus:ring-red-500 focus:border-red-500 outline-none"
            />
          </div>

          <div className="pt-2 flex flex-col-reverse sm:flex-row justify-end gap-2.5">
            <button
              type="button"
              onClick={handleDismiss}
              disabled={isDeleting}
              className="w-full sm:w-auto min-h-[44px] px-4 py-2.5 border border-gray-300 rounded-xl text-gray-700 hover:bg-gray-50 transition text-xs sm:text-sm font-semibold disabled:opacity-50 cursor-pointer"
            >
              ביטול
            </button>
            <button
              type="submit"
              disabled={!isConfirmed || isDeleting}
              className="w-full sm:w-auto min-h-[44px] px-5 py-2.5 bg-red-600 hover:bg-red-700 text-white rounded-xl transition text-xs sm:text-sm font-bold shadow-xs flex items-center justify-center gap-2 disabled:bg-gray-300 disabled:text-gray-500 disabled:cursor-not-allowed cursor-pointer"
            >
              {isDeleting ? (
                <>
                  <RefreshCw className="w-4 h-4 animate-spin" aria-hidden="true" />
                  <span>מוחק משתמש ונתונים...</span>
                </>
              ) : (
                <span>אני מבין, מחק משתמש לצמיתות</span>
              )}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
