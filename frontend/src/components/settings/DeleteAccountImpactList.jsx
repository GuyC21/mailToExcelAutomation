/**
 * Detailed Hebrew Breakdown of Deleted User Data and System Impact.
 */
import React from 'react';
import { Info, Trash2 } from 'lucide-react';

const DELETED_ITEMS = [
  {
    title: 'חשבון המשתמש והרשאות הגישה',
    detail: 'מחיקה מוחלטת של המשתמש, הסיסמה וכל החיבורים הפעילים משרתי האימות (Supabase Auth) ומטבלת המשתמשים במסד הנתונים.',
  },
  {
    title: 'כל המסמכים, הקבצים וסימולציות המייל שהעלית',
    detail: 'מחיקת כל החשבוניות וטופסי ההתחשבנות שהעלית ב-Sandbox, הקבצים הפיזיים באחסון (מקומי וענן), וכל סימולציות המייל שיצרת.',
  },
  {
    title: 'הרשומות שלך בקובץ האקסל הראשי (BillingStream_Master.xlsx)',
    detail: 'הסרה אוטומטית של כל המסמכים ושורות החיוב שהעלית מגיליונות "מסמכים" ו-"שורות חיוב".',
  },
  {
    title: 'נתוני התחברות ומפתחות BYOK בדפדפן',
    detail: 'ניקוי מיידי של טוקני הגישה ומפתחות ה-API האישיים (Gemini / OpenAI) מהדפדפן הנוכחי.',
  },
];

const SYSTEM_EFFECTS = [
  {
    title: 'מסמכי חברה משותפים שערכת יישמרו ללא שמך',
    detail: 'חשבוניות אמת של החברה שהתקבלו ב-Webhook ונערכו על ידך לא יימחקו כדי לשמור על שלמות המידע הפיננסי, אך שמך וכתובת האימייל שלך יוסרו משדה "עורך אחרון" במסד הנתונים ובקובץ האקסל.',
  },
  {
    title: 'המשך פעילות תקינה של המערכת',
    detail: 'משתמשים אחרים שאישרת (במידה והינך מנהל מערכת), גרסאות פרומפטים ובדיקות רגרסיה משותפות ימשיכו לפעול כרגיל ללא שיוך פרטים מזהים שלך.',
  },
  {
    title: 'ניתוק מיידי וללא אפשרות שחזור',
    detail: 'מיד עם האישור תנותק מהמערכת באופן אוטומטי, ולא ניתן יהיה לשחזר את המשתמש או את המסמכים שנמחקו.',
  },
];

/**
 * Renders two structured Hebrew explanation cards inside `DeleteAccountModal`:
 * (1) everything deleted in addition to the account, and (2) system-wide effects.
 * @component
 * @returns {JSX.Element}
 */
export default function DeleteAccountImpactList() {
  return (
    <div className="space-y-4 text-right">
      <div className="rounded-xl border border-red-200 bg-red-50/70 p-3.5 sm:p-4">
        <div className="flex items-center gap-2 text-red-900 font-bold text-xs sm:text-sm mb-2.5">
          <Trash2 className="w-4 h-4 text-red-600 flex-shrink-0" aria-hidden="true" />
          <span>מה יימחק לצמיתות בנוסף לחשבונך:</span>
        </div>
        <ul className="space-y-2 text-xs text-red-950 leading-relaxed">
          {DELETED_ITEMS.map((item) => (
            <li key={item.title} className="pr-3 border-r-2 border-red-300">
              <strong className="font-bold">{item.title}:</strong> {item.detail}
            </li>
          ))}
        </ul>
      </div>

      <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 sm:p-4">
        <div className="flex items-center gap-2 text-amber-950 font-bold text-xs sm:text-sm mb-2.5">
          <Info className="w-4 h-4 text-amber-600 flex-shrink-0" aria-hidden="true" />
          <span>כיצד הפעולה משפיעה על המערכת:</span>
        </div>
        <ul className="space-y-2 text-xs text-amber-950 leading-relaxed">
          {SYSTEM_EFFECTS.map((item) => (
            <li key={item.title} className="pr-3 border-r-2 border-amber-300">
              <strong className="font-bold">{item.title}:</strong> {item.detail}
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}
