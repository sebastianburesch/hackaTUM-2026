/** DrawerShell – right-hand drawer (480–640 px) with focus trap and `Esc` (Radix Dialog, Abschnitt 28.11). */
import * as Dialog from "@radix-ui/react-dialog";
import { X } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

export function DrawerShell({ open, onClose, title, children, actions }: { open: boolean; onClose: () => void; title: ReactNode; children: ReactNode; actions?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <Dialog.Root open={open} onOpenChange={(next) => (next ? undefined : onClose())}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-brand-900/30" />
        <Dialog.Content
          aria-describedby={undefined}
          className="fixed inset-y-0 right-0 z-50 flex w-full max-w-[640px] min-w-0 flex-col border-l border-border bg-surface shadow-lg sm:w-[560px]"
        >
          <header className="flex items-start justify-between gap-3 border-b border-border px-5 py-4">
            <Dialog.Title className="min-w-0 text-h2 text-fg">{title}</Dialog.Title>
            <div className="flex items-center gap-2">
              {actions}
              <Dialog.Close aria-label={t("drawer.close")} className="rounded-md p-1.5 text-fg-secondary hover:bg-surface-subtle hover:text-fg">
                <X aria-hidden className="size-5" />
              </Dialog.Close>
            </div>
          </header>
          <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">{children}</div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
