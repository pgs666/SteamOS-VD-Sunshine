import { useEffect, useState } from "react";
import { DialogButton, Dropdown, Field, ToggleField, showModal } from "@decky/ui";
import { Diagnostics, Metrics, useAction, useQuery } from "./api";
import { Actions, ask, Detail, ModalProps, Note, Result, SectionTitle, Sheet, Tabs, accent, muted, warning } from "./common";
import { DisplayInfo, SettingsSheet } from "./Settings";

const sources = [
  { data: "sunshine", label: "Sunshine" },
  { data: "svd", label: "虚拟屏服务" },
  { data: "gpu", label: "显卡与 PCIe" },
];

function rate(now: number | null | undefined, before: number | null | undefined, seconds: number) {
  if (before == null || now == null || now < before || seconds <= 0) return null;
  return (now - before) / seconds;
}

function bandwidth(value: number | null) {
  return value == null ? "采样中…" : (value * 8 / 1e6).toFixed(2) + " Mbps";
}

function Monitor() {
  const { data, error } = useQuery<Metrics>("metrics", {}, 2000);
  const [samples, setSamples] = useState<Metrics[]>([]);
  useEffect(() => {
    if (data) setSamples(history => [...history.slice(-30), data]);
  }, [data]);
  const current = samples[samples.length - 1];
  const previous = samples[samples.length - 2];
  if (error) return <Note alert>{error}</Note>;
  if (!current) return <Note>正在读取主机数据…</Note>;
  const seconds = previous ? current.time - previous.time : 0;
  return <>
    <Note>每 2 秒采样一次。网卡流量包含主机上所有应用。错误和丢弃计数从接口启动时累计。</Note>
    {!current.links.length && <Note>未检测到活动的实体网卡。</Note>}
    {current.links.map(link => {
      const before = previous?.links.find(item => item.name === link.name);
      const history = samples.slice(1).map((sample, index) => {
        const bytes = (item: Metrics) => item.links.find(value => value.name === link.name)?.tx_bytes;
        return rate(bytes(sample), bytes(samples[index]), sample.time - samples[index].time);
      });
      const peak = Math.max(1, ...history.map(value => value ?? 0));
      return <div key={link.name}>
        <SectionTitle>{link.name}{link.speed ? " · " + link.speed + " Mbps" : ""}{link.mtu ? " · MTU " + link.mtu : ""}</SectionTitle>
        <Detail label="实时上行" value={bandwidth(rate(link.tx_bytes, before?.tx_bytes, seconds))} />
        {history.length > 1 && <>
          <div aria-label="上行速率趋势" style={{ display: "flex", height: 50, alignItems: "flex-end",
            gap: 3, padding: "8px 8px 0", backgroundColor: "#121f2a", borderRadius: 4 }}>
            {history.map((value, i) => <div key={i} style={{
              width: "calc((100% - 87px) / 30)", height: Math.max(1, 48 * (value ?? 0) / peak),
              background: accent, opacity: .4 + (i + 1) / history.length * .6, borderRadius: "2px 2px 0 0",
            }} />)}
          </div>
          <Note>最近 {Math.round(current.time - samples[0].time)} 秒 · 上行峰值 {bandwidth(peak)}</Note>
        </>}
        <Detail label="实时下行" value={bandwidth(rate(link.rx_bytes, before?.rx_bytes, seconds))} />
        <Detail label="发送 / 接收错误" value={[link.tx_errors ?? "—", link.rx_errors ?? "—"].join(" / ")} />
        <Detail label="发送 / 接收丢弃" value={[link.tx_dropped ?? "—", link.rx_dropped ?? "—"].join(" / ")} />
      </div>;
    })}
    {current.cards.map(card => {
      const before = previous?.cards.find(item => item.name === card.name);
      const power = rate(card.energy, before?.energy, seconds) ?? card.power;
      return <div key={card.name}>
        <SectionTitle>{card.name} · {card.driver}</SectionTitle>
        {card.gpu != null && <Detail label="GPU 温度" value={(card.gpu / 1000).toFixed(1) + " °C"} />}
        {card.memory != null && <Detail label="显存温度" value={(card.memory / 1000).toFixed(1) + " °C"} />}
        {power != null && <Detail label="显卡平均功耗" value={(power / 1e6).toFixed(1) + " W"} />}
        {card.clocks?.length && <Detail label="GT 频率" value={card.clocks.join(" / ") + " MHz"} />}
        {card.fans?.length && <Detail label="显卡风扇" value={card.fans.join(" / ") + " RPM"} />}
        {card.gpu == null && power == null && !card.clocks?.length && <Note>驱动未报告传感器读数。</Note>}
      </div>;
    })}
  </>;
}

function Logs() {
  const [source, setSource] = useState("sunshine");
  const [live, setLive] = useState(true);
  const [problems, setProblems] = useState(false);
  const log = useQuery<string[]>("logs", { source }, live ? 5000 : 0);
  const issue = /warn|fatal|error|fail|hang|unsupreq|couldn't|timedout|exceed/i;
  const lines = (log.data || []).filter(line => !problems || issue.test(line));
  return <>
    <Field label="日志来源">
      <Dropdown rgOptions={sources} selectedOption={source} onChange={item => setSource(item.data)} />
    </Field>
    <ToggleField label="每 5 秒刷新" checked={live} onChange={setLive} />
    <ToggleField label="仅显示警告和异常" checked={problems} onChange={setProblems} />
    <Actions>
      <DialogButton disabled={log.loading} onClick={log.refresh}>立即刷新</DialogButton>
      <DialogButton onClick={() => showModal(<SettingsSheet area="logging" />, window)}>日志级别</DialogButton>
    </Actions>
    <Note>最近 60 条运行事件，最新在前。启动时会探测多个编码器。</Note>
    {log.error && <Note alert>{log.error}</Note>}
    {!lines.length && !log.error && <Note>{log.loading ? "正在读取…" : "暂无匹配事件。"}</Note>}
    {lines.map((line, index) =>
      <Field key={index} padding="compact" focusable label={
        <div style={{ wordBreak: "break-word", font: "13px/1.55 monospace", color: issue.test(line) ? warning : muted }}>
          {line}
        </div>
      } />
    )}
  </>;
}

function Checks() {
  const report = useQuery<Diagnostics>("diagnostics");
  const task = useAction();
  const stream = report.data?.status.stream;
  return <>
    <Actions>
      <DialogButton disabled={report.loading} onClick={report.refresh}>重新检测</DialogButton>
      <DialogButton disabled={task.busy} onClick={() => void task.run("export")}>导出诊断报告</DialogButton>
    </Actions>
    <Result task={task} />
    {report.loading && <Note>正在检查显示接口、虚拟屏服务与编码能力…</Note>}
    {report.error && <Note alert>{report.error}</Note>}
    {report.data && <>
      {report.data.checks.map(check =>
        <Detail key={check.title} label={check.title} value={check.message} ok={check.ok} />)}
      {stream?.encoder && <>
        <SectionTitle>当前串流</SectionTitle>
        <Detail label="采集 / 编码" value={[stream.capture, stream.encoder].filter(Boolean).join(" / ")} />
        <Detail label="颜色 / 位深" value={[stream.color, stream.bits && stream.bits + " 位"].filter(Boolean).join(" · ")} />
        {stream.bitrate && <Detail label="编码目标码率" value={(Number(stream.bitrate) / 1e6).toFixed(1) + " Mbps"} />}
        {stream.minimum && <Detail label="最低发送目标" value={stream.minimum + " FPS"} />}
      </>}
      <DisplayInfo snapshot={report.data.status} />
      <SectionTitle>系统与编码能力</SectionTitle>
      {Object.entries(report.data.details).map(([label, value]) =>
        <Detail key={label} label={label} value={value} />)}
    </>}
  </>;
}

function Recovery() {
  const [codec, setCodec] = useState("hevc10");
  const snapshot = useQuery<Diagnostics>("diagnostics", {}, 10000);
  const task = useAction(snapshot.refresh);
  const state = snapshot.data?.status.state;
  const locked = task.busy || (state !== "off" && state !== "idle");
  return <>
    {locked && !task.busy && <Note alert>等待主机空闲。请在 Moonlight 退出应用，或从面板首页结束会话。</Note>}
    <SectionTitle>4K 硬件编码测试</SectionTitle>
    <Field label="编码模式" description="通过 FFmpeg 与 VAAPI 编码 60 帧合成图像。">
      <Dropdown selectedOption={codec} onChange={item => setCodec(item.data)}
        rgOptions={[{data: "h264", label: "H.264"}, {data: "hevc", label: "HEVC"},
          {data: "hevc10", label: "HEVC 10 位"}, {data: "av1", label: "AV1"},
          {data: "av110", label: "AV1 10 位"}]} />
    </Field>
    <DialogButton disabled={locked} onClick={() => void task.run("test_encoder", { codec })}>运行测试</DialogButton>
    <Result task={task} />
    <SectionTitle>显示恢复</SectionTitle>
    <Note>串流应用已退出，实体屏仍然没有信号时，先尝试恢复实体屏。</Note>
    <DialogButton disabled={locked} onClick={() => void task.run("recover")}>恢复实体屏</DialogButton>
    <SectionTitle>虚拟屏服务</SectionTitle>
    <Note>重启显示守护进程和连接监听器。修复会重新部署 SVD、检查启动钩子并启用自动修复。</Note>
    <Actions>
      <DialogButton disabled={locked} onClick={() => void task.run("restart_display")}>重启虚拟屏服务</DialogButton>
      <DialogButton disabled={locked} onClick={() =>
        ask("修复虚拟屏", "重新应用本机安装的 SVD 并重启显示服务。",
          () => void task.run("repair"), "开始修复")}>修复 SVD</DialogButton>
    </Actions>
    <SectionTitle>配置回退</SectionTitle>
    <Note>还原上次在面板保存前的 Sunshine 设置，随后重启 Sunshine 生效。</Note>
    <DialogButton disabled={task.busy || !snapshot.data?.status.backup} onClick={() =>
      ask("还原上次配置", "这会还原面板管理的音视频、网络、输入和日志选项。",
        () => void task.run("restore"), "还原")}>还原上次配置</DialogButton>
    {snapshot.error && <Note alert>{snapshot.error}</Note>}
    <Actions><DialogButton disabled={task.busy} onClick={snapshot.refresh}>刷新主机状态</DialogButton></Actions>
  </>;
}

export function DiagnosticsSheet({ closeModal }: ModalProps) {
  const [tab, setTab] = useState("checks");
  return <Sheet title="诊断与日志" closeModal={closeModal}>
    <Tabs choices={{ checks: "自检", monitor: "性能监测", logs: "实时日志", tools: "测试与恢复" }} selected={tab} select={setTab} />
    {tab === "checks" && <Checks />}
    {tab === "monitor" && <Monitor />}
    {tab === "logs" && <Logs />}
    {tab === "tools" && <Recovery />}
  </Sheet>;
}
