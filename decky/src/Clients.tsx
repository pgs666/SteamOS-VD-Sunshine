import { useEffect, useState } from "react";
import { DialogButton, Dropdown, Field, TextField, ToggleField } from "@decky/ui";
import { AppList, Client, Pairing, useAction, useQuery } from "./api";
import { Actions, ask, ModalProps, Note, Result, SectionTitle, Sheet, Tabs } from "./common";

export function ClientsSheet({ closeModal }: ModalProps) {
  const [tab, setTab] = useState("clients");
  return <Sheet title="客户端与应用" closeModal={closeModal}>
    <Tabs choices={{ clients: "配对与设备", apps: "串流应用" }} selected={tab} select={setTab} />
    {tab === "clients" ? <Clients /> : <Apps />}
  </Sheet>;
}

function Apps() {
  const apps = useQuery<AppList>("apps");
  const task = useAction();
  const [index, setIndex] = useState(0);
  const [name, setName] = useState("");
  const [hooks, setHooks] = useState(true);
  const items = apps.data?.items;
  const current = items?.[index];
  useEffect(() => {
    setName(current?.name || "");
    setHooks(current?.hooks ?? true);
  }, [index, current]);
  async function change(action: string) {
    if (await task.run("app", { index: current ? index : -1, action, name, hooks, revision: apps.data?.revision })) {
      setIndex(0);
      apps.refresh();
    }
  }
  const options = (items || []).map((app, i) => ({ data: i, label: app.name }));
  options.push({ data: -1, label: "＋ 新建桌面入口" });
  return <>
    <Note>在 Moonlight 中可以为同一台主机保留两个入口。开启全局虚拟屏后，关闭某个入口的启动钩子即可始终使用实体屏。</Note>
    {apps.error && <Note alert>{apps.error}</Note>}
    {items && <>
      <Field label="应用">
        <Dropdown rgOptions={options} selectedOption={current ? index : -1} disabled={task.busy}
          onChange={item => setIndex(item.data)} />
      </Field>
      <Field label="显示名称">
        <TextField value={name} disabled={task.busy} onChange={event => setName(event.currentTarget.value.slice(0, 100))} />
      </Field>
      <ToggleField label="使用全局启动钩子" checked={hooks} disabled={task.busy} onChange={setHooks}
        description="关闭会跳过虚拟屏和其他全局准备命令。修改需在主机空闲时保存。" />
      <Actions>
        <DialogButton disabled={task.busy || apps.loading || !name.trim()}
          onClick={() => void change("save")}>{current ? "保存应用" : "添加桌面入口"}</DialogButton>
        {current?.desktop && items.length > 1 &&
          <DialogButton disabled={task.busy} onClick={() => ask("移除桌面入口",
            "从 Moonlight 列表中移除「" + current.name + "」。", () => void change("delete"), "移除")}>
            移除入口
          </DialogButton>}
      </Actions>
    </>}
    <Actions><DialogButton disabled={task.busy || apps.loading} onClick={apps.refresh}>刷新应用</DialogButton></Actions>
    <Result task={task} />
  </>;
}

function Clients() {
  const [id, setId] = useState("");
  const [pin, setPin] = useState("");
  const [name, setName] = useState("");
  const task = useAction();
  const pending = useQuery<Pairing[]>("pairings", {}, 3000, !task.busy);
  const clients = useQuery<Client[]>("clients", {}, 15000, !task.busy);
  const requests = pending.data || [];
  const selected = requests.find(r => r.id === id) || requests[requests.length - 1];
  useEffect(() => {
    if (selected?.id !== id) {
      setId(selected?.id || "");
      setName(selected?.name || "");
      setPin("");
    }
  }, [id, selected?.id, selected?.name]);

  async function pair() {
    if (!selected || selected.id !== id) return;
    const success = await task.run("pair", { id: selected.id, pin, name: name.trim() || selected.name });
    setPin("");
    if (success) setName("");
  }

  function clientAction(client: Client, action: "enable" | "disable" | "unpair") {
    const send = () => void task.run("client", { uuid: client.uuid, action });
    if (action === "enable") send();
    else if (action === "disable") ask("停用 " + client.name, "此设备的串流会结束，之后可重新启用。", send, "停用");
    else ask("解除配对", client.name + " 需要重新配对才能连接。", send, "解除配对");
  }

  return <>
    <SectionTitle>Moonlight 配对请求</SectionTitle>
    {pending.error && <Note alert>{pending.error}</Note>}
    {!pending.error && !selected && <Note>{pending.loading && !pending.data ?
      "正在检查配对请求…" : "在 Moonlight 里选择这台主机，配对请求会自动出现在这里。"}</Note>}
    {selected && <>
      <Field label="申请设备">
        <Dropdown rgOptions={requests.map(r => ({ data: r.id, label: r.name + " · " + r.address }))}
          disabled={task.busy} selectedOption={selected.id}
          onChange={option => {
            setId(option.data);
            setName(requests.find(r => r.id === option.data)?.name || "");
            setPin("");
          }} />
      </Field>
      <Field label="设备名称">
        <TextField value={name} disabled={task.busy}
          onChange={event => setName(event.currentTarget.value.slice(0, 64))} />
      </Field>
      <Field label="四位 PIN" description="填写 Moonlight 显示的数字。">
        <TextField value={pin} mustBeNumeric bIsPassword disabled={task.busy}
          onChange={event => setPin(event.currentTarget.value.replace(/[^0-9]/g, "").slice(0, 4))} />
      </Field>
      <Actions>
        <DialogButton disabled={task.busy} onClick={() => {
          void task.run("cancel_pairing", { id: selected.id });
          setPin("");
        }}>取消请求</DialogButton>
        <DialogButton disabled={task.busy || pin.length !== 4} onClick={() => void pair()}>确认配对</DialogButton>
      </Actions>
    </>}
    <Result task={task} />
    <SectionTitle>已配对设备</SectionTitle>
    {clients.error && clients.error !== pending.error && <Note alert>{clients.error}</Note>}
    {clients.data?.length === 0 && <Note>尚未配对设备。</Note>}
    {clients.data?.map(client =>
      <div key={client.uuid}>
        <ToggleField label={client.name || "未命名设备"} description={client.enabled ? "允许连接" : "已停用"}
          checked={client.enabled} disabled={task.busy}
          onChange={enabled => clientAction(client, enabled ? "enable" : "disable")} />
        <DialogButton disabled={task.busy} onClick={() => clientAction(client, "unpair")}>解除配对</DialogButton>
      </div>
    )}
    <Actions><DialogButton disabled={task.busy} onClick={() => { clients.refresh(); pending.refresh(); }}>
      刷新设备
    </DialogButton></Actions>
  </>;
}

export function LoginSheet({ closeModal }: ModalProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const task = useAction();
  async function login() {
    if (await task.run("login", { username, password })) setPassword("");
  }
  return <Sheet title="同步 Web 登录" closeModal={closeModal}>
    <Note>输入现有 Sunshine Web 控制台的账号和密码。验证通过后，Decky 将使用这组登录信息处理配对和设备管理。</Note>
    <Field label="用户名">
      <TextField value={username} disabled={task.busy} onChange={e => setUsername(e.currentTarget.value)} />
    </Field>
    <Field label="密码">
      <TextField value={password} disabled={task.busy} bIsPassword onChange={e => setPassword(e.currentTarget.value)} />
    </Field>
    <Actions><DialogButton disabled={task.busy || !username || !password} onClick={() => void login()}>
      验证并保存
    </DialogButton></Actions>
    <Result task={task} />
  </Sheet>;
}
