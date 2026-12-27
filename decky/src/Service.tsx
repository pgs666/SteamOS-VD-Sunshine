import { useState } from "react";
import { DialogButton, showModal } from "@decky/ui";
import { QRCodeSVG } from "qrcode.react";
import { idle, sessionLabels, Snapshot, useAction, useQuery, Versions, WebInfo } from "./api";
import { Actions, ask, Detail, ModalProps, Note, Result, SectionTitle, Sheet } from "./common";
import { LoginSheet } from "./Clients";
import { SettingsSheet } from "./Settings";

function Web({ running }: { running: boolean }) {
  const web = useQuery<WebInfo>("web");
  const address = web.data?.ip ? "https://" + web.data.ip + ":47990" : "";
  return <>
    <SectionTitle>Web 控制台</SectionTitle>
    {web.error && <Note alert>{web.error}</Note>}
    {web.data && <>
      <div style={{ display: "flex", gap: 18, alignItems: "center", margin: "12px 0" }}>
        {address && <QRCodeSVG value={address} size={114} marginSize={3} title="Sunshine Web 控制台" />}
        <div>
          <div style={{ overflowWrap: "anywhere" }}>{address || "未找到局域网地址"}</div>
          <Note>{running ? "同一局域网可扫码访问，管理串流应用和高级配置。" : "启动服务后可访问此地址。"}</Note>
          {running && !web.data.editing_ready && <Note alert>局域网编辑尚未就绪，请在空闲时重启 Sunshine。</Note>}
          {running && <Note alert={!web.data.valid}>{web.data.valid ?
            "Decky 登录有效" : "请检查 Web 登录信息"}</Note>}
        </div>
      </div>
    </>}
    <Actions>
      <DialogButton disabled={!running} onClick={() => showModal(<LoginSheet />, window, { fnOnClose: web.refresh })}>
        同步 Web 登录
      </DialogButton>
      <DialogButton disabled={web.loading} onClick={web.refresh}>刷新信息</DialogButton>
    </Actions>
  </>;
}

export function ServiceSheet({ closeModal }: ModalProps) {
  const [checking, setChecking] = useState(false);
  const status = useQuery<Snapshot>("status", {}, 6500);
  const versions = useQuery<Versions>("versions", {}, 0, checking);
  const task = useAction(status.refresh);
  const data = status.data;
  const running = data && data.state !== "off";
  const locked = !data || !idle(data) || task.busy;
  return <Sheet title="服务与维护" closeModal={closeModal}>
    {status.error && <Note alert>{status.error}</Note>}
    {data && <>
      <Detail label="Sunshine" value={sessionLabels[data.state]} />
      <Detail label="控制面板" value={data.version} />
      {data.pending && <Note alert>已保存新设置，等待重启 Sunshine。</Note>}
      <Actions>
        <DialogButton disabled={task.busy} onClick={() => {
          if (!running) void task.run("start");
          else ask("停止 Sunshine", "现有串流会结束。再次启动服务后才能重新连接。",
            () => void task.run("stop"), "停止");
        }}>{running ? "停止服务" : "启动服务"}</DialogButton>
        <DialogButton disabled={task.busy || !running} onClick={() => ask("重启 Sunshine",
          "服务将短暂中断，已保存的设置会在启动时加载。", () => void task.run("restart"), "重启")}>
          重启服务
        </DialogButton>
      </Actions>
      <Result task={task} />
      <Actions>
        <DialogButton onClick={() => showModal(<SettingsSheet area="logging" />, window)}>
          日志与语言
        </DialogButton>
        <DialogButton disabled={versions.loading || task.busy}
          onClick={() => checking ? versions.refresh() : setChecking(true)}>
          {versions.loading ? "正在检查…" : "检查更新"}
        </DialogButton>
      </Actions>
      {versions.error && <Note alert>{versions.error}</Note>}
      {versions.data && <>
        <Detail label="Sunshine 版本" value={versions.data.current_version || "未检测到"} />
        {versions.data.update_available ?
          <DialogButton disabled={locked} onClick={() =>
            ask("更新 Sunshine", "将通过 Flatpak 更新 Sunshine，运行中的服务会重启。",
              () => void task.run("update").then(ok => { if (ok) versions.refresh(); }), "更新")}>
            更新至 {versions.data.update_version || "可用版本"}
          </DialogButton> : <Note>未发现可用更新。</Note>}
      </>}
      <Web running={Boolean(running)} />
    </>}
  </Sheet>;
}
