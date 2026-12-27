/**
 * One-Click Demo Visitor Login Callout Card.
 */
import React from 'react';
import { Loader2 } from 'lucide-react';

/**
 * Renders an optional one-click Demo Visitor access section below the login form.
 * Displays non-blocking cold-start wake-up feedback when the free-tier backend
 * container is spinning up, while never storing or exposing credentials on the client.
 * @component
 * @param {{
 *   onDemoLogin: () => Promise<void> | void,
 *   isLoading: boolean,
 *   isSlowWakeup?: boolean,
 *   isWakingBackend?: boolean,
 *   disabled?: boolean,
 * }} props - Callback handler and loading/cold-start state flags.
 * @returns {JSX.Element}
 */
export default function DemoLoginCard({
  onDemoLogin,
  isLoading,
  isSlowWakeup = false,
  isWakingBackend = false,
  disabled = false,
}) {
  const buttonLabel = isLoading
    ? (isSlowWakeup ? 'מעיר את שרת ההדגמה...' : 'מתחבר לחשבון דמו...')
    : 'כניסה מהירה כמשתמש דמו';

  return (
    <div className="mt-6 space-y-4">
      <div className="flex items-center gap-3">
        <div className="border-t border-gray-200 flex-1" aria-hidden="true" />
        <span className="text-xs font-medium text-gray-400 whitespace-nowrap">
          או התנסות מיידית ללא הרשמה
        </span>
        <div className="border-t border-gray-200 flex-1" aria-hidden="true" />
      </div>

      <div className="bg-emerald-50/70 border border-emerald-200 rounded-xl p-4 space-y-3 text-right">
        <div className="flex items-center justify-between gap-2 flex-wrap">
          <span className="text-xs font-bold text-emerald-800">
            כניסת משתמש דמה
          </span>
          <div className="flex items-center gap-1.5 flex-wrap">
            {isWakingBackend && !isLoading && (
              <span
                className="inline-flex items-center gap-1 text-[11px] font-medium bg-amber-50 text-amber-800 border border-amber-200 px-2 py-0.5 rounded-full"
                role="status"
              >
                <Loader2 className="w-3 h-3 animate-spin text-amber-600" />
                <span>מעיר שרת...</span>
              </span>
            )}
            <span className="text-[11px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200 px-2 py-0.5 rounded-full">
              USER מאושר בלבד
            </span>
          </div>
        </div>

        <p className="text-xs text-emerald-900/80 leading-relaxed">
          גישה מיידית לחשבון הדגמה מאושר מראש (ללא הרשאות ניהול) — להרצת חשבוניות חיה ב-Sandbox (Mock או BYOK), צפייה ב-Dashboard, Review ו-Regression.
        </p>

        <button
          type="button"
          onClick={onDemoLogin}
          disabled={disabled || isLoading}
          className="w-full min-h-[44px] py-2.5 px-4 bg-emerald-600 hover:bg-emerald-700 active:bg-emerald-800 text-white font-semibold rounded-xl shadow-sm flex items-center justify-center gap-2 transition disabled:opacity-60 disabled:cursor-not-allowed text-sm cursor-pointer"
        >
          {isLoading && <Loader2 className="w-4 h-4 animate-spin flex-shrink-0" />}
          <span>{buttonLabel}</span>
        </button>

        {isLoading && isSlowWakeup && (
          <p className="text-[11px] text-emerald-900/90 bg-emerald-100/70 border border-emerald-200/80 rounded-lg px-3 py-2 leading-relaxed" role="status">
            השרת מתעורר ממצב המתנה (כניסה ראשונה עשויה להימשך כ-30–50 שניות). החיבור יתבצע אוטומטית מיד עם סיום ההפעלה.
          </p>
        )}
      </div>
    </div>
  );
}
