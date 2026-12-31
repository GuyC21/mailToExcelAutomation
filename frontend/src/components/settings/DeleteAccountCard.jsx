/**
 * Danger Zone Account Deletion Card Component ("מחק משתמש").
 */
import React, { useId } from 'react';
import { ShieldAlert, Trash2 } from 'lucide-react';

/**
 * Displays the account deletion danger-zone card and triggers the Hebrew
 * explanation & confirmation popup when the user clicks "מחק משתמש".
 * Visible in a locked, non-interactive state when `readOnly` is true.
 * @component
 * @param {{
 *   readOnly?: boolean,
 *   isDeleting?: boolean,
 *   onRequestDelete: () => void,
 * }} props
 * @returns {JSX.Element}
 */
export default function DeleteAccountCard({
  readOnly = false,
  isDeleting = false,
  onRequestDelete,
}) {
  const headingId = useId();

  const handleClick = () => {
    if (readOnly || isDeleting) return;
    onRequestDelete();
  };

  return (
    <section
      aria-labelledby={headingId}
      className={`bg-white rounded-2xl shadow-xs border border-red-200 p-4 sm:p-6 flex flex-col justify-between gap-5 ${
        readOnly ? 'opacity-75' : ''
      }`}
    >
      <div className="space-y-3">
        <div className="flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-xl bg-red-50 text-red-600 flex items-center justify-center flex-shrink-0">
            <ShieldAlert className="w-4 h-4" aria-hidden="true" />
          </div>
          <div>
            <h2 id={headingId} className="text-base sm:text-lg font-bold text-red-900">
              מחיקת משתמש ונתונים
            </h2>
            <p className="text-xs text-red-600 font-medium">אזור מסוכן — פעולה בלתי הפיכה</p>
          </div>
        </div>

        <p className="text-xs sm:text-sm text-gray-600 leading-relaxed">
          מחיקת המשתמש מסירה לצמיתות את חשבונך משרתי האימות וממסד הנתונים, יחד עם כל המסמכים,
          הקבצים, סימולציות המייל ושורות האקסל שהעלית באופן אישי למערכת.
        </p>

        <div className="p-3.5 bg-red-50/70 border border-red-100 rounded-xl text-xs text-red-900 leading-relaxed">
          לחיצה על <strong>&quot;מחק משתמש&quot;</strong> תפתח חלונית פירוט מלאה בעברית המציגה בדיוק אילו נתונים
          יימחקו לצמיתות וכיצד המחיקה תשפיע על המערכת לפני האישור הסופי.
        </div>
      </div>

      <fieldset disabled={readOnly || isDeleting} className="min-w-0 border-0 p-0 m-0">
        <button
          type="button"
          onClick={handleClick}
          disabled={readOnly || isDeleting}
          title={readOnly ? 'זמין לצפייה בלבד במצב דמו' : undefined}
          className="w-full min-h-[44px] py-2.5 px-4 bg-red-600 hover:bg-red-700 text-white font-semibold rounded-xl shadow-xs flex items-center justify-center gap-2 transition text-sm disabled:bg-gray-300 disabled:text-gray-500 disabled:cursor-not-allowed cursor-pointer"
        >
          <Trash2 className="w-4 h-4 flex-shrink-0" aria-hidden="true" />
          <span>מחק משתמש</span>
        </button>
      </fieldset>
    </section>
  );
}
