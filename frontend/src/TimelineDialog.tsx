import { createContext, useState, type ComponentProps } from "react";
import { Modal } from "./Modal";

export const TimelineSaveTarget = createContext<HTMLDivElement | null>(null);

type TimelineDialogProps = Omit<ComponentProps<typeof Modal>, "className" | "headerActions">;

export function TimelineDialog({ children, ...props }: TimelineDialogProps) {
  const [saveTarget, setSaveTarget] = useState<HTMLDivElement | null>(null);
  return (
    <Modal
      {...props}
      className="timeline-dialog"
      headerActions={<div className="timeline-header-actions" ref={setSaveTarget} />}
    >
      <TimelineSaveTarget.Provider value={saveTarget}>
        {children}
      </TimelineSaveTarget.Provider>
    </Modal>
  );
}
