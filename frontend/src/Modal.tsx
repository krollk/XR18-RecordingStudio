import {
  Children,
  cloneElement,
  isValidElement,
  useId,
  useLayoutEffect,
  useRef,
  type ReactElement,
  type ReactNode,
} from "react";
import { X } from "lucide-react";
import { useOptionalApp } from "./store";
import { ErrorNotice } from "./Feedback";

type ContentProps = {
  children?: ReactNode;
  className?: string;
  id?: string;
  form?: string;
};
function associateForm(node: ReactNode, id: string): ReactNode {
  if (!isValidElement<ContentProps>(node)) return node;
  return cloneElement(node, {
    ...(node.type === "button" ? { form: id } : {}),
    ...(node.props.children
      ? {
          children: Children.map(node.props.children, (child) =>
            associateForm(child, id),
          ),
        }
      : {}),
  });
}

export function Modal({
  title,
  children,
  onClose,
  className,
  headerActions,
  restoreFocusFallback,
  restoreFocusOnClose,
}: {
  title: string;
  children: ReactNode;
  onClose: () => void;
  className?: string;
  headerActions?: ReactNode;
  restoreFocusFallback?: () => HTMLElement | null;
  restoreFocusOnClose?: () => boolean;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const opener = useRef<HTMLElement | null>(
    document.activeElement as HTMLElement | null,
  );
  const locationAtOpen = useRef(window.location.href);
  const close = useRef(onClose);
  close.current = onClose;
  const fallback = useRef(restoreFocusFallback);
  fallback.current = restoreFocusFallback;
  const restore = useRef(restoreFocusOnClose);
  restore.current = restoreFocusOnClose;
  const titleId = useId(),
    formId = useId();
  const app = useOptionalApp();
  const error = app?.error || "",
    errorVersion = app?.errorVersion || 0;
  const initialErrorVersion = useRef(errorVersion);
  const roots = Children.toArray(children);
  const formIndex = roots.findIndex(
    (node) => isValidElement(node) && node.type === "form",
  );
  const form =
    formIndex >= 0 ? (roots[formIndex] as ReactElement<ContentProps>) : null;
  const content = Children.toArray(form ? form.props.children : children);
  // Keep submit buttons associated with their original form while the footer
  // sits outside the scroll area, where it cannot cover focused fields.
  let footerIndex = -1;
  content.forEach((node, i) => {
    if (
      isValidElement<ContentProps>(node) &&
      node.type === "div" &&
      /\b(actions|dialog-actions)\b/.test(node.props.className || "")
    )
      footerIndex = i;
  });
  const footer = footerIndex >= 0 ? content[footerIndex] : null;
  const body = content.filter((_, i) => i !== footerIndex);
  useLayoutEffect(() => {
    const el = ref.current!;
    el.showModal();
    el.querySelector<HTMLElement>(
      ".modal-body input:not([disabled]):not([type=checkbox]), .modal-body textarea:not([disabled]), .modal-body select:not([disabled])",
    )?.focus();
    return () => {
      el.close();
      if (restore.current?.() === false) return;
      requestAnimationFrame(() => {
        const openDialogs = document.querySelectorAll("dialog[open]");
        const parent = openDialogs[openDialogs.length - 1];
        const target = opener.current;
        if (locationAtOpen.current !== window.location.href) {
          if (!parent)
            document
              .getElementById("main-content")
              ?.focus({ preventScroll: true });
          return;
        }
        if (target?.isConnected && target.getClientRects().length && (!parent || parent.contains(target)))
          target.focus({ preventScroll: true });
        else if (!parent)
          (fallback.current?.() ?? document.getElementById("main-content"))
            ?.focus({ preventScroll: true });
      });
    };
  }, []);
  useLayoutEffect(() => {
    if (error && errorVersion > initialErrorVersion.current) {
      ref.current?.querySelector(".modal-body")?.scrollTo({ top: 0 });
    }
  }, [error, errorVersion]);
  return (
    <dialog
      ref={ref}
      className={className ? `studio-modal ${className}` : "studio-modal"}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        e.stopPropagation();
        close.current();
      }}
    >
      <header>
        <h2 id={titleId}>{title}</h2>
        {headerActions}
        <button
          type="button"
          aria-label="Close dialog"
          onClick={() => close.current()}
        >
          <X size={20} />
        </button>
      </header>
      <div className="modal-body">
        {error && errorVersion > initialErrorVersion.current && (
          <ErrorNotice message={error} />
        )}
        {form
          ? roots.map((node, index) =>
              index === formIndex
                ? cloneElement(form, { id: formId, children: body })
                : node,
            )
          : body}
      </div>
      {footer && (
        <div className="modal-footer">
          {form ? associateForm(footer, formId) : footer}
        </div>
      )}
    </dialog>
  );
}
