/**
 * One-Click Demo Visitor Login Callout Card.
 */
import React from 'react';

/**
 * Renders an optional one-click Demo Visitor access section below the login form
 * when enabled on the backend. Never stores or exposes credentials on the client.
 * @component
 * @param {{
 *   onDemoLogin: () => Promise<void> | void,
 *   isLoading: boolean,
 *   disabled?: boolean,
 * }} props - Callback handler and loading/disabled state flags.
 * @returns {JSX.Element}
 */
export default function DemoLoginCard({ onDemoLogin, isLoading, disabled = false }) {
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
          <span className="text-[11px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-200 px-2 py-0.5 rounded-full">
            USER מאושר בלבד
          </span>
        </div>

        <p className="text-xs text-emerald-900/80 leading-relaxed">
          גישה מיידית לחשבון הדגמה מאושר מראש (ללא הרשאות ניהול) — להרצת חשבוניות חיה ב-Sandbox (Mock או BYOK), צפייה ב-Dashboard, Review ו-Regression.
        </p>

        <button
          type="button"
          onClick={onDemoLogin}
          disabled={disabled || isLoading}
          className="w-full min-h-[44px] py-2.5 px-4 bg-emerald-600 hover:bg-emerald-700 active:bg-emerald-800 text-white font-semibold rounded-xl shadow-sm flex items-center justify-center transition disabled:opacity-60 disabled:cursor-not-allowed text-sm cursor-pointer"
        >
          <span>{isLoading ? 'מתחבר לחשבון דמו...' : 'כניסה מהירה כמשתמש דמו'}</span>
        </button>
      </div>
    </div>
  );
}
