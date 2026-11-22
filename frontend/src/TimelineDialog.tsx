import { createContext, useState, type ComponentProps } from "react";
import { Modal } from "./Modal";

export const TimelineSaveTarget = createContext<HTMLDivElement | null>(null);
export const TimelineHeadingTarget = createContext<((title: string) => void) | null>(null);

type TimelineDialogProps = Omit<ComponentProps<typeof Modal>, "className" | "headerActions">;

export function TimelineDialog({ children, ...props }: TimelineDialogProps) {
  const [saveTarget, setSaveTarget] = useState<HTMLDivElement | null>(null);
  const [heading, setHeading] = useState("");
  return (
    <Modal
      {...props}
      title={heading || props.title}
      className="timeline-dialog"
      headerActions={<div className="timeline-header-actions" ref={setSaveTarget} />}
    >
      <TimelineSaveTarget.Provider value={saveTarget}>
        <TimelineHeadingTarget.Provider value={setHeading}>{children}</TimelineHeadingTarget.Provider>
      </TimelineSaveTarget.Provider>
    </Modal>
  );
}
