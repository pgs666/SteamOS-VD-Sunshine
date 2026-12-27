"""Decky Sunshine with Game Mode display controls, tuning and diagnostics."""

import asyncio
import json
import re

import decky
from decky_sunshine import Plugin as SunshinePlugin
from sunshine import SunshineController
import panel_host as host
import panel_settings as settings
from panel_settings import PanelError


class SteamOSController(SunshineController):
    def getLanIp(self):
        # A full-tunnel VPN can own the route to the upstream TEST-NET probe.
        return host.lan_address() or super().getLanIp()


class Plugin(SunshinePlugin):
    def __init__(self):
        super().__init__()
        self._changes = asyncio.Lock()
        self._ready = asyncio.Event()
        self._missing_controls = None

    async def _main(self):
        if self.sunshineController is None:
            self.sunshineController = SteamOSController(decky.logger)
        await super()._main()
        if self.settingManager and self.sunshineController:
            self._ready.set()
            decky.logger.info("Sunshine control panel ready, state=%s, hook=%s",
                              await asyncio.to_thread(host.session), host.hook_state())

    async def _unload(self):
        await self._cancel_crash_watch()
        await super()._unload()

    async def panel(self, operation, args):
        """Decky RPC for fixed operations. Never run a command supplied by the client."""
        try:
            if not isinstance(operation, str) or not isinstance(args, dict):
                raise PanelError("请求格式无效。")
            if operation == "frontend":
                names = args.get("missing")
                if not isinstance(names, list) or len(names) > 24 or not all(
                        isinstance(name, str) and re.fullmatch(r"[A-Za-z]{1,32}", name) for name in names):
                    raise PanelError("控件列表无效。")
                self._missing_controls = names
                decky.logger.info("Game Mode panel connected, missing controls: %s", ", ".join(names) or "none")
                return {"ok": True, "data": None}
            if not self._ready.is_set():
                await asyncio.wait_for(self._ready.wait(), 12)
            if operation in ("status", "settings", "logs", "diagnostics", "metrics", "clients",
                             "pairings", "apps", "web", "power", "versions", "edid", "export"):
                data = await self._query(operation, args)
            else:
                async with self._changes:
                    data = await self._change(operation, args)
            return {"ok": True, "data": data}
        except PanelError as exc:
            return {"ok": False, "error": str(exc)}
        except asyncio.TimeoutError:
            return {"ok": False, "error": "服务尚未就绪，请稍后刷新。"}
        except Exception as exc:
            # Never log request arguments, PINs, credentials, or raw API responses.
            decky.logger.error("Panel operation failed (%s)", type(exc).__name__)
            return {"ok": False, "error": "操作未完成，请检查服务状态与日志。"}

    async def _api(self, path, data=None, method=None):
        result = await self.sunshineController._request_async(path, data, method=method)
        if result.is_unauthorized():
            raise PanelError("Web 控制台登录已失效，请在服务与维护中更新登录信息。")
        if not result.ok or result.data.get("status") is False:
            raise PanelError("Sunshine API 未完成请求，请检查服务及 Web 登录状态。")
        return result.data

    async def _status(self):
        data = await asyncio.to_thread(host.panel_status)
        data["composition"] = await self.get_force_composition()
        pid = self.settingManager.getSetting("panelPendingPid", "")
        data["pending"] = bool(pid and pid == await asyncio.to_thread(host.command, "pgrep", "-x", "sunshine"))
        data["version"] = decky.DECKY_PLUGIN_VERSION
        return data

    async def _query(self, operation, args):
        if operation == "status":
            return await self._status()
        if operation == "settings":
            group = args["group"]
            sinks = await asyncio.to_thread(host.sinks) if group == "audio" else {}
            return settings.get_settings(group, sinks)
        if operation == "logs":
            return await asyncio.to_thread(host.logs, args["source"])
        if operation == "diagnostics":
            data = await asyncio.to_thread(host.diagnostics)
            data["details"]["Decky Loader"] = decky.DECKY_VERSION
            data["details"]["Decky Sunshine"] = decky.DECKY_PLUGIN_VERSION
            if self._missing_controls is not None:
                data["checks"].append({"title": "Decky 控件", "ok": not self._missing_controls,
                                       "message": ", ".join(self._missing_controls) or "加载正常"})
            return data
        if operation == "metrics":
            return await asyncio.to_thread(host.metrics)
        if operation == "power":
            return await asyncio.to_thread(host.monitor_power)
        if operation == "export":
            return await asyncio.to_thread(host.export_report, decky.DECKY_PLUGIN_LOG_DIR)
        if operation == "edid":
            return await asyncio.to_thread(host.check_edid, args["timing"], args["hdr"])
        if operation == "pairings":
            return (await self._api("/api/pin")).get("pairings", [])
        if operation == "clients":
            clients = (await self._api("/api/clients/list")).get("named_certs", [])
            return [{"name": str(client.get("name", ""))[:128], "uuid": client["uuid"],
                     "enabled": client.get("enabled", True)} for client in clients]
        if operation == "versions":
            return await self.get_sunshine_version_info()
        if operation == "apps":
            apps = (await self._api("/api/apps"))["apps"]
            return {"items": [{"name": app.get("name", ""),
                               "hooks": not app.get("exclude-global-prep-cmd", False),
                               "desktop": not any(app.get(k) for k in ("cmd", "detached", "prep-cmd"))}
                              for app in apps],
                    "revision": self._app_revision(apps)}
        if operation == "web":
            info = await self.get_web_ui_info()
            info["valid"] = await self.are_credentials_valid()
            return info
        raise PanelError("未知查询。")

    async def _mark_config(self, changed):
        if not changed:
            return "配置已经是目标值。"
        pid = await asyncio.to_thread(host.command, "pgrep", "-x", "sunshine")
        self.settingManager.setSetting("panelPendingPid", pid)
        return "配置已保存，重启 Sunshine 后生效。" if pid else "配置已保存，启动 Sunshine 后生效。"

    async def _service(self, action):
        if action == "stop":
            success = await self.stop_sunshine()
        elif action == "start":
            success = await self.start_sunshine()
        else:
            success = await self.restart_sunshine()
        if not success:
            raise PanelError("服务操作失败，请查看 Sunshine 日志。")
        for _ in range(12):
            state = await asyncio.to_thread(host.session)
            if (action == "stop" and state == "off") or (action != "stop" and state in ("idle", "paused", "streaming")):
                return {"start": "Sunshine 已启动。", "stop": "Sunshine 已停止。",
                        "restart": "Sunshine 已重启。"}[action]
            await asyncio.sleep(0.5)
        raise PanelError("服务已响应操作，尚未确认最终状态，请刷新。")

    async def _change(self, operation, args):
        if operation in ("start", "stop", "restart"):
            return await self._service(operation)
        if operation == "close":
            await self._api("/api/apps/close", method="POST")
            for _ in range(20):
                if not (settings.RUNTIME / "display.json").exists() and await asyncio.to_thread(host.session) == "idle":
                    return "串流应用已退出。"
                await asyncio.sleep(0.5)
            raise PanelError("已发出退出请求。显示仍在切换，请检查虚拟屏状态。")
        if operation == "virtual":
            if type(args["enabled"]) is not bool:
                raise PanelError("开关值无效。")
            page = settings.get_settings("display", {})
            value = "enabled" if args["enabled"] else "disabled"
            return await self._save("display", {"virtual": value}, page["revision"])
        if operation == "save":
            return await self._save(args["group"], args["changes"], args["revision"])
        if operation == "restore":
            return await self._mark_config(settings.restore_settings())
        if operation == "port":
            await asyncio.to_thread(host.set_port, args["name"])
            return "虚拟接口偏好已保存。"
        if operation == "composition":
            if type(args["enabled"]) is not bool:
                raise PanelError("开关值无效。")
            await asyncio.to_thread(host.require_idle)
            await self.set_force_composition(args["enabled"])
            return "实体屏合成偏好已更新。"
        if operation in ("recover", "repair", "restart_display"):
            return await asyncio.to_thread(host.maintain, operation)
        if operation == "test_encoder":
            return await asyncio.to_thread(host.test_encoder, args["codec"])
        if operation == "app":
            return await self._app(args)
        if operation == "update":
            await asyncio.to_thread(host.require_idle)
            if not await self.update_sunshine():
                raise PanelError("更新未完成，请检查 Flatpak 日志。")
            return "Sunshine 更新完成。"
        if operation == "login":
            return await self._login(args)
        if operation == "pair":
            name = args["name"].strip()
            if not re.fullmatch(r"[0-9]{4}", args["pin"]) or not name or len(name.encode()) > 128:
                raise PanelError("请输入设备名称与 Moonlight 显示的四位 PIN。")
            if not await self.sunshineController.pair_async(args["id"], args["pin"], name):
                raise PanelError("配对失败，请从客户端重新发起配对。")
            return "客户端配对成功。"
        if operation == "cancel_pairing":
            if not await self.cancel_pairing(args["id"]):
                raise PanelError("配对请求已失效，请刷新。")
            return "配对请求已取消。"
        if operation == "client":
            client_id = args["uuid"]
            action = args["action"]
            if not isinstance(client_id, str) or not client_id or action not in ("enable", "disable", "unpair"):
                raise PanelError("客户端操作无效。")
            if action == "unpair":
                await self._api("/api/clients/unpair", {"uuid": client_id})
            else:
                await self._api("/api/clients/update", {"uuid": client_id, "enabled": action == "enable"})
            return "客户端状态已更新。"
        raise PanelError("未知控制操作。")

    @staticmethod
    def _app_revision(apps):
        return settings.version(json.dumps(apps, sort_keys=True))

    async def _app(self, args):
        """Manage desktop shortcuts and hook opt-outs without accepting commands."""
        await asyncio.to_thread(host.require_idle)
        apps = (await self._api("/api/apps"))["apps"]
        if self._app_revision(apps) != args["revision"]:
            raise PanelError("应用列表已更新，请刷新后重试。")
        index = args["index"]
        if type(index) is not int or index < -1 or index >= len(apps):
            raise PanelError("应用已失效，请刷新。")
        if index == -1:
            app = {"image-path": "desktop.png"}
        else:
            app = dict(apps[index])
        if args["action"] == "delete":
            if index < 0 or len(apps) <= 1 or app.get("cmd") or app.get("detached") or app.get("prep-cmd"):
                raise PanelError("请在 Web 控制台中管理带命令的应用。")
            await self._api(f"/api/apps/{index}", method="DELETE")
            return "已移除桌面入口。"
        if args["action"] != "save":
            raise PanelError("未知应用操作。")
        name = args["name"].strip()
        if not name or not name.isprintable() or len(name) > 100 or type(args["hooks"]) is not bool:
            raise PanelError("请输入有效的应用名称。")
        if any(n != index and item.get("name") == name for n, item in enumerate(apps)):
            raise PanelError("已有同名应用。")
        app.update({"name": name, "exclude-global-prep-cmd": not args["hooks"], "index": index})
        await self._api("/api/apps", app)
        return "应用已保存，请在 Moonlight 刷新列表。"

    async def _save(self, group, changes, revision):
        if group == "display" and not host.hook_state():
            raise PanelError("请先安装或修复支持控制面板的 SVD 启动钩子。")
        if group == "display" and ("timing" in changes or "hdr" in changes):
            selected = {**settings.values(settings.read(settings.PREFERENCES)), **changes}
            timing = selected.get("timing")
            if timing and timing != "client":
                await asyncio.to_thread(host.check_edid, timing, selected.get("hdr") != "sdr", True)
        sinks = await asyncio.to_thread(host.sinks) if group == "audio" else {}
        changed = settings.save_settings(group, changes, revision, sinks)
        if group == "display":
            return "已保存，下次启动串流应用时生效。"
        return await self._mark_config(changed)

    async def _login(self, args):
        username = args["username"]
        password = args["password"]
        if not username or not password or ":" in username:
            raise PanelError("请输入有效的 Web 用户名和密码。")
        controller = self.sunshineController
        previous = controller.authHeader
        try:
            header = controller.setCredentials(username, password)
            if await self.are_credentials_valid() is not True:
                raise PanelError("登录验证失败，请检查 Web 账号和服务状态。")
            self.settingManager.setSetting("lastAuthHeader", header)
        except BaseException:
            controller.authHeader = previous
            raise
        return "已同步 Web 登录信息。"
