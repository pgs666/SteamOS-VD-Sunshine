import { ReactNode } from "react";
import { ConfirmModal, DialogButton, Field, Focusable, ModalRoot, showModal } from "@decky/ui";
import { FaCheckCircle, FaExclamationTriangle } from "react-icons/fa";
import { useAction } from "./api";

export interface ModalProps { closeModal?: () => void }

export const accent = "#68e6d2";
export const muted = "#b1c4d3";
export const warning = "#ffc779";

export function ask(title: string, description: string, accept: () => void, label = "确认") {
  showModal(<ConfirmModal
    strTitle={title} strDescription={description}
    strOKButtonText={label} strCancelButtonText="取消"
    onOK={accept}
  />, window);
}

export function Sheet({ title, closeModal, children }: ModalProps & { title: string; children: ReactNode }) {
  return (
    <ModalRoot onCancel={closeModal} bDisableBackgroundDismiss>
      <div style={{ width: "min(610px, 76vw)", maxWidth: "100%", color: "#edf5fb" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 10 }}>
          <div style={{ fontWeight: 650, fontSize: 23 }}>{title}</div>
          <DialogButton onClick={closeModal} style={{ minWidth: 0, width: 80, fontSize: 15 }}>返回</DialogButton>
        </div>
        <div style={{ maxHeight: "64vh", overflowY: "auto", overflowX: "hidden", padding: "4px 7px 9px" }}>
          {children}
        </div>
      </div>
    </ModalRoot>
  );
}

export function Actions({ children }: { children: ReactNode }) {
  return <Focusable flow-children="horizontal" style={{ display: "flex", gap: 8, margin: "10px 0" }}>
    {children}
  </Focusable>;
}

export function Tabs({ choices, selected, select, disabled }: {
  choices: Record<string, string>; selected: string; select: (key: string) => void; disabled?: boolean;
}) {
  return <Actions>{Object.entries(choices).map(([key, label]) =>
    <DialogButton key={key} disabled={disabled}
      style={{ flex: "1 1 0", minWidth: 0, padding: "0 5px", fontSize: 15,
        boxShadow: selected === key ? "inset 0 -3px " + accent : undefined }}
      onClick={() => select(key)}>{label}</DialogButton>
  )}</Actions>;
}

export function Note({ children, alert = false }: { children: ReactNode; alert?: boolean }) {
  if (!children) return null;
  return <div role={alert ? "alert" : "status"} style={{
    fontSize: 14, lineHeight: 1.5, margin: "6px 0", color: alert ? warning : muted, overflowWrap: "anywhere",
  }}>{children}</div>;
}

export function Result({ task }: { task: ReturnType<typeof useAction> }) {
  if (task.busy) return <Note>正在处理…</Note>;
  if (task.error) return <Note alert>{task.error}</Note>;
  return <Note>{task.message}</Note>;
}

export function Detail({ label, value, ok }: { label: string; value: ReactNode; ok?: boolean }) {
  const check = ok ? <FaCheckCircle color={accent} /> : <FaExclamationTriangle color={warning} />;
  return <Field label={label} icon={ok === undefined ? undefined : check} padding="compact" focusable>
    <div style={{ fontSize: 14, color: ok === false ? warning : muted, maxWidth: "min(330px, 40vw)",
      overflowWrap: "anywhere", textAlign: "right" }}>{value || "—"}</div>
  </Field>;
}

export function SectionTitle({ children }: { children: ReactNode }) {
  return <div style={{ fontSize: 15, fontWeight: 650, color: accent, margin: "18px 0 6px" }}>{children}</div>;
}

export function Flag({ value }: { value: number | null }) {
  return <>{value === 1 ? "开启" : value === 0 ? "关闭" : "未知"}</>;
}
