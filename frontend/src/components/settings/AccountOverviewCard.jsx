/**
 * Account Profile Summary Header Card for the Settings Page.
 */
import React from 'react';
import { Mail, Shield, User } from 'lucide-react';

/**
 * Displays the authenticated user's identity, email address, and role badge.
 * @component
 * @param {{
 *   displayName: string,
 *   email: string,
 *   roleLabel: string,
 *   isAdmin: boolean,
 *   isDemo: boolean,
 * }} props
 * @returns {JSX.Element}
 */
export default function AccountOverviewCard({
  displayName,
  email,
  roleLabel,
  isAdmin,
  isDemo,
}) {
  const userInitial = ((displayName || email || 'U')[0] || 'U').toUpperCase();
  const badgeClasses = isAdmin
    ? 'bg-purple-50 text-purple-700 border-purple-200'
    : isDemo
      ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
      : 'bg-blue-50 text-blue-700 border-blue-200';

  return (
    <section
      aria-label="פרטי חשבון"
      className="bg-white rounded-2xl shadow-xs border border-gray-100 p-4 sm:p-6 flex flex-col sm:flex-row sm:items-center justify-between gap-4"
    >
      <div className="flex items-center gap-3.5 min-w-0">
        <div className="w-12 h-12 rounded-2xl bg-blue-600 text-white flex items-center justify-center text-lg font-extrabold shadow-xs select-none flex-shrink-0">
          {userInitial}
        </div>
        <div className="min-w-0 space-y-1">
          <div className="flex items-center gap-2 text-gray-900 font-bold text-base sm:text-lg truncate">
            <User className="w-4 h-4 text-blue-600 flex-shrink-0" aria-hidden="true" />
            <span className="truncate">{displayName}</span>
          </div>
          <div className="flex items-center gap-2 text-xs sm:text-sm text-gray-500 truncate">
            <Mail className="w-3.5 h-3.5 text-gray-400 flex-shrink-0" aria-hidden="true" />
            <span dir="ltr" className="truncate">{email || '—'}</span>
          </div>
        </div>
      </div>

      <div className="flex items-center gap-2 self-start sm:self-center flex-shrink-0">
        <span className={`inline-flex items-center gap-1.5 text-xs font-semibold px-3 py-1 rounded-full border ${badgeClasses}`}>
          <Shield className="w-3.5 h-3.5" aria-hidden="true" />
          <span>{roleLabel}</span>
        </span>
      </div>
    </section>
  );
}
