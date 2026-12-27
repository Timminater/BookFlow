import { useRef, type ReactNode } from 'react';

import { useMountEffect } from '../../hooks/useMountEffect';

interface Props {
  labelledBy: string;
  busy?: boolean;
  onDismiss: () => void;
  children: ReactNode;
}

/** Use the browser's modal top layer so clipped or transformed parents cannot hide controls. */
export function ModalDialog({ labelledBy, busy, onDismiss, children }: Props) {
  const ref = useRef<HTMLDialogElement>(null);
  useMountEffect(() => {
    const dialog = ref.current;
    if (!dialog) return undefined;
    const opener = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (opener instanceof HTMLElement && opener.isConnected) opener.focus();
    };
  });
  return (
    <dialog
      ref={ref}
      aria-labelledby={labelledBy}
      className="m-auto max-h-[90dvh] w-[calc(100%-2rem)] max-w-md overflow-y-auto rounded-xl bg-(--bg) p-0 text-(--text) shadow-2xl backdrop:bg-black/60"
      onCancel={(event) => {
        event.preventDefault();
        if (!busy) onDismiss();
      }}
      onKeyDown={(event) => {
        if (event.key !== 'Tab') return;
        const items = [
          ...event.currentTarget.querySelectorAll<HTMLElement>(
            'a[href], summary, button:enabled, input:enabled, textarea:enabled, select:enabled',
          ),
        ].filter((element) => element.getClientRects().length > 0);
        const first = items[0];
        const last = items[items.length - 1];
        if (!first || event.target === (event.shiftKey ? first : last)) {
          event.preventDefault();
          (event.shiftKey ? last : first)?.focus();
        }
      }}
    >
      {children}
    </dialog>
  );
}
