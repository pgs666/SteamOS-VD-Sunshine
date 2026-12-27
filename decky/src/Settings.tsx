import { useState } from "react";
import { DialogButton, Dropdown, Field, TextField, ToggleField } from "@decky/ui";
import { idle, Setting, Settings, Snapshot, useAction, useQuery } from "./api";
import { Actions, ask, Detail, Flag, ModalProps, Note, Result, SectionTitle, Sheet, Tabs } from "./common";

const pages = {
  display: { title: "显示与虚拟屏", tabs: { display: "显示" } },
  video: { title: "画质与网络", tabs: { video: "视频", vaapi: "VAAPI", network: "网络", software: "软件编码" } },
  audio: { title: "音频与输入", tabs: { audio: "音频", input: "手柄与触控", keyboard: "键盘与鼠标" } },
  logging: { title: "日志与语言", tabs: { logging: "设置" } },
};

function Timing({ field, value, change, disabled }: {
  field: Setting; value: string; change: (v: string) => void; disabled: boolean;
}) {
  const options = field.options || {};
  const [custom, setCustom] = useState(!(value in options));
  const parts = value === "client" ? ["3840", "2160", "60"] : value.split(/[x@]/);
  const edit = (index: number, input: string) => {
    const next = [...parts];
    next[index] = input.replace(/[^0-9]/g, "").slice(0, index === 2 ? 3 : 4);
    change(next[0] + "x" + next[1] + "@" + next[2]);
  };
  const manual = (custom && value !== "client") || !(value in options);
  return <>
    <Field label={field.title} description={field.hint}>
      <Dropdown disabled={disabled} selectedOption={manual ? "custom" : value}
        rgOptions={Object.entries({ ...options, custom: "自定义" }).map(([data, label]) => ({ data, label }))}
        onChange={item => {
          setCustom(item.data === "custom");
          if (item.data !== "custom") change(item.data);
          else if (value === "client") change("3840x2160@60");
        }} />
    </Field>
    {manual && <Actions>{["宽度", "高度", "刷新率 Hz"].map((label, index) =>
      <TextField key={label} label={label} style={{ width: 112 }} mustBeNumeric
        value={parts[index] || ""} onChange={event => edit(index, event.currentTarget.value)}
        disabled={disabled} />
    )}</Actions>}
  </>;
}

function Control({ field, value, change, disabled }: {
  field: Setting; value: string; change: (v: string) => void; disabled: boolean;
}) {
  if (field.key === "timing") {
    return <Timing field={field} value={value} change={change} disabled={disabled} />;
  }
  if (field.kind === "switch") {
    return <ToggleField label={field.title} description={field.hint || undefined} checked={value === "enabled"}
      disabled={disabled} onChange={on => change(on ? "enabled" : "disabled")} />;
  }
  if (field.kind === "choice") {
    const options = Object.entries(field.options || {}).map(([data, label]) => ({ data, label }));
    if (!options.some(option => option.data === value)) options.push({ data: value, label: value + " · 当前配置" });
    return <Field label={field.title} description={field.hint || undefined}>
      <div style={{ maxWidth: "min(310px, 40vw)", overflowWrap: "anywhere" }}>
        <Dropdown rgOptions={options} selectedOption={value} disabled={disabled}
          menuLabel={field.title} onChange={selection => change(selection.data)} />
      </div>
    </Field>;
  }
  const numeric = field.kind === "number";
  const limits = numeric ? String(field.low) + "–" + field.high : "";
  const hint = field.key === "fec_percentage" && field.value === "0" && value !== "0"
    ? "数值越高，冗余和带宽开销越大。" : field.hint;
  return <Field label={field.title} description={[limits, hint].filter(Boolean).join(" · ")}>
    <TextField value={value} style={{ width: numeric ? 125 : 220 }}
      disabled={disabled} bShowClearAction
      mustBeNumeric={numeric && field.low! >= 0 && field.key !== "key_repeat_frequency"}
      onChange={event => change(event.currentTarget.value)} />
  </Field>;
}

export function DisplayInfo({ snapshot }: { snapshot: Snapshot }) {
  const { scope, screen, ports, stream } = snapshot;
  const mismatch = screen?.mode && scope.steam && !screen.mode.startsWith(scope.steam + "@");
  return <>
    <SectionTitle>实际输出</SectionTitle>
    <Detail label="显示输出" value={screen ? screen.port + " · " + (screen.mode || "待检测") : "未启用"} />
    <Detail label="Steam 界面 · :0" value={scope.steam} />
    <Detail label="游戏显示 · :1" value={scope.game} />
    <Detail label="前台游戏窗口" value={scope.window || "未检测到"} />
    <Detail label="显示器 HDR 能力" value={<Flag value={scope.supportsHdr} />} />
    <Detail label="HDR 输出" value={<Flag value={scope.hdr} />} />
    <Detail label="Gamescope 强制合成" value={<Flag value={scope.composite} />} />
    {stream.connector && <Detail label="采集接口 ID" value={stream.connector} ok={stream.connector === screen?.id} />}
    {mismatch && <Note alert>Steam 与显示输出尺寸不同。可在 Steam 显示设置里关闭自动分辨率，选择目标模式。</Note>}
    <SectionTitle>显卡接口</SectionTitle>
    {ports.map(port => {
      const status = port.enabled ? "输出中" : port.force === "off" ? "停止输出"
        : port.available ? "可用" : port.connected ? "已连接" : "未连接";
      const extra = port.override ? " · EDID " + port.override + " B" : "";
      return <Detail key={port.card + port.port} label={port.port + " · " + port.id}
        value={status + (port.power ? " · DPMS " + port.power : "") + extra} />;
    })}
  </>;
}

function DisplayTools({ snapshot, refresh }: { snapshot: Snapshot; refresh: () => void }) {
  const task = useAction(refresh);
  const ports = snapshot.ports.filter(port => port.available).map(port => ({ data: port.port, label: port.port }));
  if (snapshot.port && !ports.some(port => port.data === snapshot.port)) {
    ports.push({ data: snapshot.port, label: snapshot.port });
  }
  const locked = !idle(snapshot) || snapshot.active || snapshot.restoring || task.busy;
  return <>
    <SectionTitle>显示控制</SectionTitle>
    <Field label="备用接口" description="空闲时切换。Intel xe 自动优先选择 HDMI，其他驱动优先选择 DP。">
      <Dropdown disabled={locked} selectedOption={snapshot.port}
        rgOptions={[{ data: "", label: "自动选择" }, ...ports]}
        onChange={item => {
          if (item.data !== snapshot.port) ask("切换备用接口", "将重启虚拟屏服务并应用接口偏好。",
            () => void task.run("port", { name: item.data }));
        }} />
    </Field>
    <ToggleField label="实体屏强制合成" disabled={locked} checked={snapshot.composition}
      description="修正直接扫描输出时的颜色或画面拉伸。虚拟屏已自动管理合成。"
      onChange={enabled => void task.run("composition", { enabled })} />
    <DisplayInfo snapshot={snapshot} />
    <Actions>
      <DialogButton disabled={task.busy} onClick={() => void task.run("power")}>读取显示器电源状态</DialogButton>
    </Actions>
    <Result task={task} />
  </>;
}

function Editor({ group, snapshot, refresh, onDirty }: {
  group: string; snapshot: Snapshot; refresh: () => void; onDirty: (dirty: boolean) => void;
}) {
  const page = useQuery<Settings>("settings", { group });
  const [changes, setChanges] = useState<Record<string, string>>({});
  const task = useAction();
  const dirty = Object.keys(changes).length > 0;
  const display = group === "display";
  const locked = task.busy || page.loading || Boolean(page.error);
  const items = page.data?.items || [];

  function update(next: Record<string, string>) {
    setChanges(next);
    onDirty(Object.keys(next).length > 0);
  }

  function change(field: Setting, value: string) {
    const next = { ...changes, [field.key]: value };
    if (field.value === value) delete next[field.key];
    update(next);
  }

  function reset() {
    update(Object.fromEntries(items.filter(field => field.explicit).map(field => [field.key, ""])));
  }

  function current(field: Setting) {
    if (!(field.key in changes)) return field.value;
    if (field.kind === "number" || field.kind === "text") return changes[field.key];
    return changes[field.key] || field.default;
  }

  function testMode() {
    const selected = (key: string) => current(items.find(item => item.key === key)!);
    const timing = selected("timing");
    const hdr = selected("hdr");
    void task.run("edid", {
      timing: timing === "client" ? "3840x2160@60" : timing,
      hdr: hdr === "hdr" || (hdr === "client" && snapshot.scope.hdr === 1),
    });
  }

  async function save() {
    const saved = await task.run("save", { group, changes, revision: page.data?.revision });
    if (saved) {
      update({});
      page.refresh();
      refresh();
    }
  }

  if (page.error) return <><Note alert>{page.error}</Note>
    <DialogButton onClick={page.refresh}>重新读取</DialogButton></>;
  if (!page.data) return <Note>正在读取配置…</Note>;

  return <>
    <Note>{display ? "下次在 Moonlight 启动应用时生效。续连沿用本次显示模式。" :
      "保存后重启 Sunshine 生效。清空数值可恢复该项默认值。"}</Note>
    {items.map(field => <Control key={field.key} field={field} disabled={locked}
      value={current(field)} change={value => change(field, value)} />)}
    <Actions>
      <DialogButton disabled={locked} onClick={reset}>本页默认值</DialogButton>
      {display && <DialogButton disabled={locked} onClick={testMode}>校验 EDID</DialogButton>}
      <DialogButton disabled={!dirty || locked} onClick={() => void save()}>保存设置</DialogButton>
    </Actions>
    {display && <Note>校验不会切屏。跟随客户端时按 4K60 和当前 HDR 状态检查。</Note>}
    <Result task={task} />
    {display && <DisplayTools snapshot={snapshot} refresh={refresh} />}
  </>;
}

export function SettingsSheet({ area, closeModal }: ModalProps & { area: keyof typeof pages }) {
  const { title, tabs } = pages[area];
  const [group, setGroup] = useState(Object.keys(tabs)[0]);
  const [dirty, setDirty] = useState(false);
  const snapshot = useQuery<Snapshot>("status", {}, 7000);
  function changePage(next?: string) {
    const change = () => {
      setDirty(false);
      if (next) setGroup(next);
      else closeModal?.();
    };
    if (dirty) ask("放弃本页修改？", "还有尚未保存的设置。", change, "放弃修改");
    else change();
  }
  return <Sheet title={title} closeModal={() => changePage()}>
    {Object.keys(tabs).length > 1 &&
      <Tabs choices={tabs} selected={group} select={next => next !== group && changePage(next)} />}
    {snapshot.error && <Note alert>{snapshot.error}</Note>}
    {snapshot.data ? <Editor key={group} group={group} snapshot={snapshot.data}
      refresh={snapshot.refresh} onDirty={setDirty} /> : <Note>正在读取主机状态…</Note>}
  </Sheet>;
}
