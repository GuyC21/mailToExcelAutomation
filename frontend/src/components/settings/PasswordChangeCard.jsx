/**
 * Self-Service Password Update Card Component.
 */
import React, { useId, useState } from 'react';
import { AlertCircle, CheckCircle2, Lock, RefreshCw } from 'lucide-react';

const PASSWORD_FIELDS = [
  { key: 'current', label: 'סיסמה נוכחית', autoComplete: 'current-password', minLength: 1 },
  { key: 'next', label: 'סיסמה חדשה (לפחות 8 תווים)', autoComplete: 'new-password', minLength: 8 },
  { key: 'confirm', label: 'אימות סיסמה חדשה', autoComplete: 'new-password', minLength: 8 },
];

/**
 * Isolated form allowing non-demo users to update their password after verifying
 * their current password. Visible in a locked, non-interactive state when `readOnly` is true.
 * @component
 * @param {{
 *   readOnly?: boolean,
 *   isSubmitting: boolean,
 *   serverError?: string,
 *   successMessage?: string,
 *   onSubmitPassword: (payload: { currentPassword: string, newPassword: string }) => Promise<boolean>,
 * }} props
 * @returns {JSX.Element}
 */
export default function PasswordChangeCard({
  readOnly = false,
  isSubmitting,
  serverError = '',
  successMessage = '',
  onSubmitPassword,
}) {
  const baseId = useId();
  const [values, setValues] = useState({ current: '', next: '', confirm: '' });
  const [localError, setLocalError] = useState('');

  const handleFieldChange = (key, val) => {
    setValues((prev) => ({ ...prev, [key]: val }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    if (readOnly) return;
    setLocalError('');

    if (!values.current) return setLocalError('יש להזין את הסיסמה הנוכחית');
    if (values.next.length < 8) return setLocalError('על הסיסמה החדשה להכיל לפחות 8 תווים');
    if (values.next !== values.confirm) return setLocalError('אימות הסיסמה החדשה אינו תואם');
    if (values.next === values.current) {
      return setLocalError('הסיסמה החדשה חייבת להיות שונה מהסיסמה הנוכחית');
    }

    const ok = await onSubmitPassword({
      currentPassword: values.current,
      newPassword: values.next,
    });
    if (ok) setValues({ current: '', next: '', confirm: '' });
  };

  const activeError = localError || serverError;

  return (
    <section
      aria-labelledby={`${baseId}-heading`}
      className={`bg-white rounded-2xl shadow-xs border border-gray-100 p-4 sm:p-6 flex flex-col justify-between ${
        readOnly ? 'opacity-75' : ''
      }`}
    >
      <div>
        <div className="flex items-center gap-2.5 mb-2">
          <div className="w-9 h-9 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center flex-shrink-0">
            <Lock className="w-4 h-4" aria-hidden="true" />
          </div>
          <div>
            <h2 id={`${baseId}-heading`} className="text-base sm:text-lg font-bold text-gray-900">
              שינוי סיסמה
            </h2>
            <p className="text-xs text-gray-500">עדכון סיסמת הגישה האישית שלך למערכת</p>
          </div>
        </div>

        {activeError ? (
          <div className="mt-4 p-3.5 bg-red-50 border border-red-200 rounded-xl flex items-start gap-2.5 text-red-700 text-xs sm:text-sm">
            <AlertCircle className="w-4 h-4 flex-shrink-0 mt-0.5" aria-hidden="true" />
            <span>{activeError}</span>
          </div>
        ) : null}

        {successMessage && !localError ? (
          <div className="mt-4 p-3.5 bg-emerald-50 border border-emerald-200 rounded-xl flex items-start gap-2.5 text-emerald-800 text-xs sm:text-sm">
            <CheckCircle2 className="w-4 h-4 flex-shrink-0 mt-0.5 text-emerald-600" aria-hidden="true" />
            <span>{successMessage}</span>
          </div>
        ) : null}

        <form onSubmit={handleSubmit} className="mt-4 space-y-4">
          <fieldset disabled={readOnly || isSubmitting} className="space-y-3.5 min-w-0 border-0 p-0 m-0">
            {PASSWORD_FIELDS.map((field) => (
              <div key={field.key}>
                <label htmlFor={`${baseId}-${field.key}`} className="block text-xs font-semibold text-gray-700 mb-1.5">
                  {field.label}
                </label>
                <input
                  id={`${baseId}-${field.key}`}
                  type="password"
                  dir="ltr"
                  required
                  minLength={field.minLength}
                  maxLength={128}
                  autoComplete={field.autoComplete}
                  value={values[field.key]}
                  onChange={(e) => handleFieldChange(field.key, e.target.value)}
                  placeholder="••••••••"
                  className="w-full px-3.5 py-2.5 text-sm border border-gray-200 rounded-xl focus:ring-2 focus:ring-blue-500 focus:border-blue-500 outline-none text-left disabled:bg-gray-50 disabled:cursor-not-allowed"
                />
              </div>
            ))}
          </fieldset>

          <button
            type="submit"
            disabled={readOnly || isSubmitting}
            title={readOnly ? 'זמין לצפייה בלבד במצב דמו' : undefined}
            className="w-full min-h-[44px] py-2.5 px-4 bg-blue-600 hover:bg-blue-700 text-white font-semibold rounded-xl shadow-xs flex items-center justify-center gap-2 transition text-sm disabled:bg-gray-300 disabled:text-gray-500 disabled:cursor-not-allowed cursor-pointer"
          >
            {isSubmitting ? (
              <>
                <RefreshCw className="w-4 h-4 animate-spin" aria-hidden="true" />
                <span>מעדכן סיסמה...</span>
              </>
            ) : (
              <span>עדכן סיסמה</span>
            )}
          </button>
        </form>
      </div>
    </section>
  );
}
