import { ReactNode } from "react";
import { definePlugin, useQuickAccessVisible } from "@decky/api";
import {
  ButtonItem, ConfirmModal, DialogButton, Dropdown, Field, Focusable, ModalRoot,
  PanelSection, PanelSectionRow, TextField, ToggleField, showModal, staticClasses,
} from "@decky/ui";
import { FaSun } from "react-icons/fa";
import { FiActivity, FiChevronRight, FiCpu, FiMonitor, FiSettings, FiSmartphone, FiVolume2 } from "react-icons/fi";
import { request, sessionLabels, Snapshot, useAction, useQuery } from "./api";
import { accent, ask, muted, Note, Result, warning } from "./common";
import { ClientsSheet } from "./Clients";
import { DiagnosticsSheet } from "./Diagnostics";
import { ServiceSheet } from "./Service";
import { SettingsSheet } from "./Settings";

function Hero({ data }: { data: Snapshot }) {
  const { state, screen, stream } = data;
  const [mode, rate] = (screen?.mode || "").split("@");
  const live = state === "streaming";
  const color = live ? accent : state === "idle" ? "#81c6ff" : state === "off" ? muted : warning;
  const codec = stream.encoder?.replace("_", " · ").toUpperCase();
  const bitrate = stream.bitrate && "目标 " + (Number(stream.bitrate) / 1e6).toFixed(1) + " Mbps";
  const hdr = live ? stream.color : data.scope.hdr === 1 ? "HDR" : "";
  const format = [hdr, live && stream.bits && stream.bits + " 位"].filter(Boolean).join(" · ");
  const details = live && codec ? [codec, bitrate].filter(Boolean).join("  /  ")
    : [screen?.driver, screen?.port, data.active ? "虚拟屏" : "实体屏"].filter(Boolean).join("  /  ");
  return <div style={{
    background: "linear-gradient(118deg, #18394b, #142839 69%, #173d43)",
    border: "1px solid #365368", borderRadius: 7, padding: "13px 14px", margin: "2px 0 8px",
    color: "#f6fafc", fontVariantNumeric: "tabular-nums",
  }}>
    <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", fontSize: 13 }}>
      <span style={{ color, display: "flex", gap: 7, alignItems: "center" }}>
        <span style={{ width: 8, height: 8, borderRadius: "50%", backgroundColor: color }} />
        {data.restoring ? "切换显示中" : sessionLabels[state]}
      </span>
      <span style={{ color: "#f6d699" }}>{format}</span>
    </div>
    <div style={{ display: "flex", gap: 7, alignItems: "baseline", margin: "7px 0 5px", flexWrap: "wrap" }}>
      <span style={{ fontSize: 24, fontWeight: 650, letterSpacing: "-.5px" }}>
        {mode ? mode.replace("x", " × ") : screen?.port || "显示待检测"}
      </span>
      {rate && <span style={{ color: muted, fontSize: 15 }}>{rate} Hz</span>}
    </div>
    {screen && <div style={{ fontSize: 12, color: "#c4d8e3", lineHeight: 1.45 }}>{details}</div>}
  </div>;
}

function Link({ label, icon, open, disabled }: {
  label: string; icon: ReactNode; open: () => void; disabled?: boolean;
}) {
  return <PanelSectionRow>
    <ButtonItem layout="below" disabled={disabled} onClick={open}>
      <span style={{ display: "flex", alignItems: "center", gap: 11 }}>
        {icon}<span style={{ flexGrow: 1, textAlign: "left" }}>{label}</span><FiChevronRight />
      </span>
    </ButtonItem>
  </PanelSectionRow>;
}

function Content() {
  const visible = useQuickAccessVisible();
  const status = useQuery<Snapshot>("status", {}, visible ? 5000 : 0);
  const task = useAction(status.refresh);
  const data = status.data;
  const active = data?.state === "streaming" || data?.state === "paused";
  const running = data?.state !== "off";
  const open = (element: ReactNode) => showModal(element, window, { fnOnClose: status.refresh });
  const service = (on: boolean) => {
    if (on) void task.run("start");
    else ask("停止 Sunshine", "当前串流会中断。需要在主机上重新启动服务才能连接。",
      () => void task.run("stop"), "停止");
  };

  return <>
    <PanelSection>
      <PanelSectionRow>
        {data && <Hero data={data} />}
        {!data && !status.error && <Note>正在读取主机状态…</Note>}
        {status.error && <Note alert>{status.error}</Note>}
        {status.error && <ButtonItem layout="below" onClick={status.refresh}>重新连接</ButtonItem>}
      </PanelSectionRow>
      {data && <>
        <PanelSectionRow>
          <ToggleField label="Sunshine 服务" checked={running} disabled={task.busy} onChange={service} />
        </PanelSectionRow>
        <PanelSectionRow>
          <ToggleField label="使用虚拟屏幕" checked={data.installed && data.virtual}
            disabled={task.busy || !data.installed}
            description={!data.installed ? "请检查 SVD 安装和启动钩子" :
              active && data.virtual !== data.active ? "当前为" + (data.active ? "虚拟屏" : "实体屏") + "，下次启动时按偏好和应用钩子执行" :
              data.virtual ? data.timing + " · 实体屏停止输出" : "串流当前实体屏"}
            onChange={enabled => void task.run("virtual", { enabled })} />
        </PanelSectionRow>
        {active && <PanelSectionRow>
          <ButtonItem layout="below" disabled={task.busy} onClick={() => ask("退出串流应用",
            "将结束当前应用及续连会话，并释放虚拟屏。请先保存游戏进度。",
            () => void task.run("close"), "退出应用")}>
            {data.active ? "退出应用并恢复实体屏" : "退出串流应用"}
          </ButtonItem>
        </PanelSectionRow>}
        {data.pending && <PanelSectionRow>
          <ButtonItem layout="below" disabled={task.busy} onClick={() => ask("应用已保存的设置",
            "将重启 Sunshine 并中断当前串流。", () => void task.run("restart"), "重启")}>
            重启以应用新设置
          </ButtonItem>
        </PanelSectionRow>}
        {(task.message || task.error || task.busy) && <PanelSectionRow><Result task={task} /></PanelSectionRow>}
      </>}
    </PanelSection>
    <PanelSection>
      <Link label="显示与虚拟屏" icon={<FiMonitor />} open={() => open(<SettingsSheet area="display" />)} />
      <Link label="画质与网络" icon={<FiCpu />} open={() => open(<SettingsSheet area="video" />)} />
      <Link label="音频与输入" icon={<FiVolume2 />} open={() => open(<SettingsSheet area="audio" />)} />
      <Link label="配对与应用" icon={<FiSmartphone />} disabled={!running}
        open={() => open(<ClientsSheet />)} />
      <Link label="诊断与日志" icon={<FiActivity />} open={() => open(<DiagnosticsSheet />)} />
      <Link label="服务与维护" icon={<FiSettings />} open={() => open(<ServiceSheet />)} />
    </PanelSection>
  </>;
}

export default definePlugin(() => {
  // Decky resolves Steam UI exports at runtime. Record any missing components
  // in the backend log even if the affected dialog cannot be opened.
  const controls = {
    ButtonItem, ConfirmModal, DialogButton, Dropdown, Field, Focusable, ModalRoot, PanelSection,
    PanelSectionRow, TextField, ToggleField, showModal, staticClasses, useQuickAccessVisible,
  };
  const missing = Object.entries(controls).filter(([, control]) => !control).map(([name]) => name);
  void request("frontend", { missing }).catch(() => console.warn("Sunshine panel backend unavailable at load"));
  return {
    name: "Decky Sunshine",
    titleView: <div className={staticClasses?.Title}>Sunshine 控制台</div>,
    content: <Content />,
    icon: <FaSun />,
  };
});
