/**
 * User Account Settings ("הגדרות") Orchestrator Page.
 */
import React, { useState } from 'react';
import { Settings } from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useAccountSettings } from '../hooks/useAccountSettings';
import DemoReadOnlyBanner from '../components/auth/DemoReadOnlyBanner';
import AccountOverviewCard from '../components/settings/AccountOverviewCard';
import PasswordChangeCard from '../components/settings/PasswordChangeCard';
import DeleteAccountCard from '../components/settings/DeleteAccountCard';
import DeleteAccountModal from '../components/settings/DeleteAccountModal';

/**
 * Orchestrates account profile inspection, self-service password updates,
 * and permanent account + data erasure with read-only gating for Demo Visitors.
 * @component
 * @returns {JSX.Element}
 */
export default function SettingsPage() {
  const { user, profile, isAdmin, isDemo, logout } = useAuth();
  const {
    isChangingPassword,
    passwordError,
    passwordSuccess,
    isDeletingAccount,
    deleteError,
    clearDeleteError,
    changePassword,
    deleteAccount,
  } = useAccountSettings({ isDemo, logout });
  const [isDeleteModalOpen, setIsDeleteModalOpen] = useState(false);

  const displayName = profile?.full_name || 'משתמש';
  const email = profile?.email || user?.email || '';
  const roleLabel = isAdmin ? 'מנהל מערכת' : isDemo ? 'מבקר דמו' : 'משתמש מאושר';

  const handleOpenDeleteModal = () => {
    if (isDemo) return;
    clearDeleteError();
    setIsDeleteModalOpen(true);
  };

  const handleCloseDeleteModal = () => {
    if (isDeletingAccount) return;
    clearDeleteError();
    setIsDeleteModalOpen(false);
  };

  return (
    <div className="w-full max-w-5xl mx-auto space-y-6" dir="rtl">
      <header className="bg-white p-4 sm:p-6 rounded-2xl shadow-xs border border-gray-100">
        <div className="flex items-center gap-2 text-blue-600 mb-1">
          <Settings className="w-4 h-4" aria-hidden="true" />
          <span className="text-xs font-bold uppercase tracking-wider">חשבון ואבטחה</span>
        </div>
        <h1 className="text-2xl sm:text-3xl font-extrabold text-blue-900">הגדרות</h1>
        <p className="text-gray-500 mt-1 text-xs sm:text-sm md:text-base">
          ניהול סיסמת הגישה האישית שלך ומחיקת חשבון המשתמש וכל הנתונים המשויכים אליו.
        </p>
      </header>

      {isDemo ? (
        <DemoReadOnlyBanner
          message="מצב דמו (צפייה בלבד): ניתן לצפות באפשרויות הגדרות החשבון. שינוי סיסמה ומחיקת משתמש נעולים במצב דמו וזמינים למשתמשים רשומים בלבד."
        />
      ) : null}

      <AccountOverviewCard
        displayName={displayName}
        email={email}
        roleLabel={roleLabel}
        isAdmin={isAdmin}
        isDemo={isDemo}
      />

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 items-stretch">
        <PasswordChangeCard
          readOnly={isDemo}
          isSubmitting={isChangingPassword}
          serverError={passwordError}
          successMessage={passwordSuccess}
          onSubmitPassword={changePassword}
        />

        <DeleteAccountCard
          readOnly={isDemo}
          isDeleting={isDeletingAccount}
          onRequestDelete={handleOpenDeleteModal}
        />
      </div>

      <DeleteAccountModal
        isOpen={isDeleteModalOpen && !isDemo}
        email={email}
        isDeleting={isDeletingAccount}
        errorMessage={deleteError}
        onConfirm={deleteAccount}
        onCancel={handleCloseDeleteModal}
      />
    </div>
  );
}
