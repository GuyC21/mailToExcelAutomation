/**
 * Mobile & Tablet Drawer Account Footer Actions ("הגדרות" + Sign Out).
 */
import React from 'react';
import { NavLink } from 'react-router-dom';
import { Settings } from 'lucide-react';

/**
 * Renders account settings navigation and logout buttons at the bottom of MobileDrawer.
 * @component
 * @param {{
 *   isApproved?: boolean,
 *   onClose: () => void,
 *   onLogout: () => void,
 * }} props
 * @returns {JSX.Element}
 */
export default function MobileDrawerAccountFooter({
  isApproved = true,
  onClose,
  onLogout,
}) {
  return (
    <div className="p-4 sm:p-5 border-t border-gray-200 bg-gray-50 flex-shrink-0 space-y-2.5">
      {isApproved && (
        <NavLink
          to="/settings"
          onClick={onClose}
          className={({ isActive }) =>
            `w-full py-3 px-4 rounded-xl text-xs font-bold border transition flex items-center justify-center gap-2 min-h-[44px] ${
              isActive
                ? 'bg-blue-600 text-white border-blue-600 shadow-xs'
                : 'bg-white text-gray-800 hover:bg-gray-100 border-gray-200'
            }`
          }
        >
          <Settings className="w-4 h-4 flex-shrink-0" aria-hidden="true" />
          <span>הגדרות</span>
        </NavLink>
      )}
      <button
        type="button"
        onClick={onLogout}
        className="w-full py-3 px-4 rounded-xl text-xs font-bold text-red-600 bg-red-50 hover:bg-red-100 border border-red-200 transition text-center min-h-[44px] cursor-pointer"
      >
        התנתק מהמערכת
      </button>
    </div>
  );
}
