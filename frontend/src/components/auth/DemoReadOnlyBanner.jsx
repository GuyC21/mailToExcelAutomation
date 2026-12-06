/**
 * Reusable Read-Only Demo Mode Banner Component.
 */
import React from 'react';
import { Lock } from 'lucide-react';

/**
 * Displays a concise RTL advisory banner explaining which controls are locked
 * in Demo Visitor mode while keeping the surrounding interface visible.
 * @component
 * @param {{
 *   message: string,
 *   className?: string,
 * }} props - Banner message copy and optional extra container classes.
 * @returns {JSX.Element}
 */
export default function DemoReadOnlyBanner({ message, className = '' }) {
  return (
    <div
      role="status"
      className={`bg-amber-50 border border-amber-200 text-amber-900 rounded-xl px-4 py-3 text-xs sm:text-sm flex items-start gap-2.5 leading-relaxed shadow-2xs ${className}`.trim()}
    >
      <Lock className="w-4 h-4 text-amber-600 flex-shrink-0 mt-0.5" aria-hidden="true" />
      <span className="min-w-0 flex-1">{message}</span>
    </div>
  );
}
