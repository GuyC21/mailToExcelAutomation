import React from 'react';

/**
 * PromptCard Component
 *
 * Displays a single prompt version with actions to duplicate, activate, delete,
 * or inspect the full wrapped system envelope.
 * @component
 * @param {{
 *   prompt: { id: number, name: string, content: string, version_notes?: string, is_active: boolean },
 *   readOnly?: boolean,
 *   onDuplicate: (prompt: object) => void,
 *   onActivate: (id: number) => void,
 *   onDelete: (prompt: object) => void,
 *   onViewTechnical: (id: number) => void,
 * }} props
 * @returns {JSX.Element}
 */
const PromptCard = ({ prompt, readOnly = false, onDuplicate, onActivate, onDelete, onViewTechnical }) => (
  <div className={`p-4 md:p-5 rounded-lg shadow-sm border transition flex flex-col ${prompt.is_active ? 'border-green-400 bg-green-50' : 'border-gray-200 bg-white hover:border-gray-300'}`}>
    <div className="flex flex-col sm:flex-row justify-between items-start sm:items-center mb-3 gap-2 sm:gap-0">
      <h3 className="font-bold text-lg text-gray-800">{prompt.name}</h3>
      <div className="flex gap-2 w-full sm:w-auto flex-wrap justify-end">
        <button
          type="button"
          onClick={() => onDuplicate(prompt)}
          disabled={readOnly}
          title={readOnly ? 'זמין לצפייה בלבד במצב דמו' : undefined}
          className="flex-1 sm:flex-none text-sm bg-gray-100 text-gray-700 border border-gray-300 hover:bg-gray-200 px-3 py-1 rounded transition font-medium disabled:opacity-50 disabled:cursor-not-allowed"
        >
          שכפל לעריכה
        </button>
        {prompt.is_active ? (
          <span className="bg-green-500 text-white px-3 py-1 rounded text-xs font-bold w-full sm:w-auto text-center shadow-sm flex items-center justify-center">פעיל כעת</span>
        ) : (
          <>
            <button
              type="button"
              onClick={() => onActivate(prompt.id)}
              disabled={readOnly}
              title={readOnly ? 'זמין לצפייה בלבד במצב דמו' : undefined}
              className="flex-1 sm:flex-none text-sm bg-blue-50 text-blue-700 border border-blue-200 hover:bg-blue-100 px-3 py-1 rounded transition font-medium disabled:opacity-50 disabled:cursor-not-allowed"
            >
              הגדר כפעיל
            </button>
            <button
              type="button"
              onClick={() => onDelete(prompt)}
              disabled={readOnly}
              title={readOnly ? 'זמין לצפייה בלבד במצב דמו' : undefined}
              className="text-sm bg-red-50 text-red-600 border border-red-200 hover:bg-red-100 px-3 py-1 rounded transition font-medium disabled:opacity-50 disabled:cursor-not-allowed"
            >
              מחק
            </button>
          </>
        )}
      </div>
    </div>
    <div className="bg-gray-50 p-3 rounded border border-gray-100 mb-3">
      <p className="text-gray-600 text-sm whitespace-pre-wrap max-h-32 overflow-y-auto">{prompt.content}</p>
    </div>
    {prompt.version_notes && (
      <div className="text-xs bg-yellow-50 border border-yellow-200 p-2 rounded text-yellow-800 mb-3">
        <span className="font-bold">הערות: </span> {prompt.version_notes}
      </div>
    )}
    <div className="mt-auto border-t border-gray-200/60 pt-3 text-left">
      <button type="button" onClick={() => onViewTechnical(prompt.id)} className="text-xs text-blue-600 hover:text-blue-800 underline font-medium focus:outline-none">
        הצג פרומפט טכני (מלא)
      </button>
    </div>
  </div>
);

export default PromptCard;
