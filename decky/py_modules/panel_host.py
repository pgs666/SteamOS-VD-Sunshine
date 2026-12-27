"""Read SteamOS display, stream and service state without changing the session."""

from datetime import datetime
import http.client
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from panel_settings import (APP, BASE, CONFIG, HOOK, MODE_OPTIONS, PANEL_BACKUP, PORT_CONFIG,
                            PREFERENCES, RUNTIME, SVD, VD, PanelError, parse_timing, patch_lines, read, values)
from svd_merge import split_prep_cmd, write_config

DRM = Path("/sys/class/drm")
DEBUG = Path("/sys/kernel/debug/dri")
NETWORK = Path("/sys/class/net")
LOG = CONFIG.parent / "sunshine.log"
UNITS = ("sunshineVD", "vd-watcher", "svd-watchdog", "svd-heal")
PORT = re.compile(r"(?:HDMI-A|DP)-[0-9]+")
# Decky bundles native libraries for its Python runtime. Host commands need
# the host's libraries and PATH, including when started from the loader.
HOST_ENV = {
    "PATH": "/usr/bin:/usr/sbin:/bin:/sbin",
    "HOME": "/root", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
}


def command(*args, timeout=5, check=False):
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=timeout, env=HOST_ENV)
    except (OSError, subprocess.TimeoutExpired):
        if check:
            raise PanelError(f"{Path(args[0]).name} 无响应，请查看诊断日志。") from None
        return ""
    if check and result.returncode != 0:
        raise PanelError(f"{Path(args[0]).name} 操作失败，请查看诊断日志。")
    return result.stdout.strip()


def desktop(*args):
    return command("runuser", "-u", "deck", "--", "env", "XDG_RUNTIME_DIR=/run/user/1000",
                   "DISPLAY=:0", *args, timeout=3)


def sinks():
    raw = desktop("pactl", "-f", "json", "list", "sinks")
    try:
        devices = json.loads(raw)
    except ValueError:
        return {}
    return {item["name"]: item.get("description") or item["name"] for item in devices
            if re.fullmatch(r"[\w./:-]+", item.get("name", ""))}


def lan_address():
    """Prefer the active physical LAN for the Web UI, even with a TUN default route."""
    try:
        addresses = json.loads(command("ip", "-j", "-4", "address", "show", "up", "scope", "global"))
        defaults = json.loads(command("ip", "-j", "-4", "route", "show", "default") or "[]")
    except ValueError:
        return None
    physical = {}
    for link in addresses:
        name = link["ifname"]
        if not (NETWORK / name / "device").exists():
            continue
        for address in link.get("addr_info", []):
            if address.get("scope") == "global" and address.get("local"):
                physical.setdefault(name, address["local"])
    for route in sorted(defaults, key=lambda item: item.get("metric", 0)):
        if route.get("dev") in physical:
            return physical[route["dev"]]
    return next(iter(physical.values()), None)


def tail(path, size=65536):
    try:
        with path.open("rb") as file:
            file.seek(max(0, file.seek(0, os.SEEK_END) - size))
            return file.read().decode(errors="replace")
    except OSError:
        return ""


def session():
    """Sunshine keeps an app resumable after the last client disconnects."""
    connection = http.client.HTTPConnection("127.0.0.1", 47989, timeout=1.5)
    try:
        connection.request("GET", "/serverinfo")
        response = connection.getresponse()
        if response.status != 200:
            return "unknown"
        # Decky's bundled Python omits xml.etree. Match the two fixed ASCII
        # fields in Sunshine's serverinfo reply and fail closed on other data.
        body = response.read(65536)
        state = re.search(rb"<state>\s*SUNSHINE_SERVER_(FREE|BUSY)\s*</state>", body)
        if not state:
            return "unknown"
        if state[1] == b"FREE" and re.search(rb"<currentgame>\s*0\s*</currentgame>", body):
            return "idle"
        if state[1] != b"BUSY":
            return "unknown"
        for path in (Path("/proc/net/udp"), Path("/proc/net/udp6")):
            for line in read(path).splitlines()[1:]:
                # Video socket exists only while the stream listener is live.
                fields = line.split()
                if len(fields) > 1 and fields[1].endswith(f":{47998:04X}"):
                    return "streaming"
        return "paused"
    except (OSError, http.client.HTTPException):
        return "unknown" if command("pgrep", "-x", "sunshine") else "off"
    finally:
        connection.close()


def require_idle(allow_stale=False):
    if session() not in ("idle", "off"):
        raise PanelError("请先在 Moonlight 退出应用，等 Sunshine 空闲后重试。")
    if not allow_stale and (RUNTIME / "display.json").exists():
        raise PanelError("请等待虚拟屏释放，或先尝试恢复实体屏。")


def get_stream(text):
    # Skip capability tests before the real client connects.
    start = text.rfind("CLIENT CONNECTED")
    if start < 0 or text.rfind("CLIENT DISCONNECTED") > start:
        return {}
    text = text[start:]
    patterns = {
        "encoder": r"Creating encoder \[([\w.-]+)\]",
        "color": r"Color coding: (HDR|SDR)",
        "bits": r"Color depth: (\d+)-bit",
        "bitrate": r"Streaming bitrate is (\d+)",
        "connector": r"Found connector ID \[(\d+)\]",
        "capture": r"Screencasting with (\w+)",
        "minimum": r"Minimum FPS target set to ~([\d.]+)fps",
    }
    result = {"fbErrors": text.count("get drm fb")}
    for key, pattern in patterns.items():
        matches = re.findall(pattern, text)
        if matches:
            result[key] = matches[-1]
    return result


def _value(path):
    try:
        return read(path).strip()
    except OSError:
        return ""


def _counter(path):
    value = _value(path)
    return int(value) if value.isascii() and value.isdigit() else None


def metrics():
    """Sample kernel counters on demand. No traffic inspection or background worker."""
    links = []
    for interface in sorted(NETWORK.iterdir()):
        if not (interface / "device").exists() or _value(interface / "operstate") != "up":
            continue
        counters = {key: _counter(interface / "statistics" / key) for key in
                    ("tx_bytes", "rx_bytes", "tx_errors", "rx_errors", "tx_dropped", "rx_dropped")}
        links.append({"name": interface.name, "speed": _counter(interface / "speed"),
                      "mtu": _counter(interface / "mtu"), **counters})

    cards = []
    for card in sorted(DRM.glob("card[0-9]*")):
        if not re.fullmatch(r"card\d+", card.name):
            continue
        device = card / "device"
        info = {"name": card.name, "driver": (device / "driver").resolve().name}
        for sensor in device.glob("hwmon/hwmon*"):
            for label in sensor.glob("temp*_label"):
                field = {"pkg": "gpu", "edge": "gpu", "vram": "memory", "mem": "memory"}.get(_value(label))
                if field:
                    info[field] = _counter(label.with_name(label.name.replace("_label", "_input")))
            for label in sensor.glob("energy*_label"):
                if _value(label) == "card":
                    info["energy"] = _counter(label.with_name(label.name.replace("_label", "_input")))
            info["power"] = _counter(sensor / "power1_average")
            for fan in sorted(sensor.glob("fan*_input")):
                rpm = _counter(fan)
                if rpm is not None:
                    info.setdefault("fans", []).append(rpm)
        for clock in sorted(device.glob("tile*/gt*/freq*/cur_freq")):
            value = _counter(clock)
            if value is not None:
                info.setdefault("clocks", []).append(value)
        cards.append(info)
    return {"time": time.monotonic(), "links": links, "cards": cards}


def drm_modes(text):
    modes = {}
    connectors = {}
    for part in re.split(r"(?m)(?=^[a-z]+\[\d+\]: )", text):
        header = re.match(r"(crtc|connector)\[\d+\]: (.+)", part)
        if not header:
            continue
        kind, name = header.groups()
        if kind == "crtc" and re.search(r"\bactive=1\b", part):
            mode = re.search(r'mode: "(\d+x\d+)":\s+(\d+)', part)
            if mode:
                modes[name] = mode[1] + "@" + mode[2]
        if kind == "connector":
            pipe = re.search(r"\bcrtc=(.+)", part)
            if pipe:
                connectors[name] = pipe[1]
    return {name: modes[pipe] for name, pipe in connectors.items() if pipe in modes}


def outputs():
    devices = []
    for card in sorted(DRM.glob("card[0-9]*")):
        if not re.fullmatch(r"card\d+", card.name):
            continue
        minor = _value(card / "dev").partition(":")[2]
        debug = DEBUG / minor
        if not debug.is_dir():
            debug = DEBUG / (card / "device").resolve().name
        driver = (card / "device/driver").resolve().name
        modes = drm_modes(_value(debug / "state"))
        for output in sorted(DRM.glob(card.name + "-*")):
            if not (output / "status").exists():
                continue
            name = output.name[len(card.name) + 1:]
            status = _value(output / "status")
            enabled = _value(output / "enabled") == "enabled"
            force = _value(debug / name / "force")
            override = debug / name / "edid_override"
            try:
                size = len(override.read_bytes())
            except OSError:
                size = None
            free = (bool(PORT.fullmatch(name)) and status == "disconnected" and not enabled
                    and force == "unspecified" and size == 0 and os.access(override, os.W_OK))
            devices.append({
                "card": card.name, "driver": driver, "port": name,
                "id": _value(output / "connector_id"), "connected": status == "connected",
                "enabled": enabled, "power": _value(output / "dpms"),
                "force": force, "override": size, "available": free, "mode": modes.get(name, ""),
            })
    return devices


def gamescope():
    props = desktop("xprop", "-root", "GAMESCOPE_HDR_OUTPUT_FEEDBACK",
                    "GAMESCOPE_DISPLAY_SUPPORTS_HDR", "GAMESCOPE_COMPOSITE_FORCE",
                    "GAMESCOPE_FOCUSED_WINDOW")
    def prop(name):
        found = re.search(name + r"\(CARDINAL\) = (\d+)", props)
        return int(found[1]) if found else None

    result = {
        "hdr": prop("GAMESCOPE_HDR_OUTPUT_FEEDBACK"), "supportsHdr": prop("GAMESCOPE_DISPLAY_SUPPORTS_HDR"),
        "composite": prop("GAMESCOPE_COMPOSITE_FORCE"), "window": "",
    }
    for key, server in (("steam", ":0"), ("game", ":1")):
        raw = desktop("xrandr", "--display", server, "--current")
        mode = re.search(r"(?m)^gamescope connected (\d+x\d+)[+-]", raw)
        result[key] = mode[1] if mode else ""
    focused = prop("GAMESCOPE_FOCUSED_WINDOW")
    if focused and result["game"]:
        info = desktop("xwininfo", "-display", ":1", "-id", str(focused))
        window = re.search(r"Width: (\d+)\s+Height: (\d+)", info)
        if window and "IsViewable" in info:
            result["window"] = f"{window[1]}x{window[2]}"
    return result


def hook_state():
    try:
        entries = split_prep_cmd(read(CONFIG))[1]
    except ValueError:
        return False
    return (sum(entry.get("do") == f"sh {HOOK}" and entry.get("undo") == f"sh {HOOK} --disconnect"
                for entry in entries) == 1 and "svd-stream.conf" in read(HOOK))


def panel_status():
    state = session()
    ports = outputs()
    current = next((p for p in ports if p["enabled"] and p["mode"]), None)
    if not current:
        current = next((p for p in ports if p["enabled"]), None)
    preferences = values(read(PREFERENCES))
    timing = preferences.get("timing", "client")
    return {
        "state": state, "virtual": preferences.get("virtual") != "disabled",
        "timing": MODE_OPTIONS.get(timing, timing), "active": (RUNTIME / "active").exists(),
        "restoring": (RUNTIME / "display.json").exists() and not (RUNTIME / "active").exists(),
        "installed": SVD.exists() and hook_state(), "screen": current, "ports": ports,
        "scope": gamescope(), "stream": get_stream(tail(LOG)) if state == "streaming" else {},
        "port": values(read(PORT_CONFIG)).get("SVD_PORT", ""),
        "backup": PANEL_BACKUP.exists(),
    }


def set_port(name):
    require_idle()
    if not isinstance(name, str):
        raise PanelError("接口名称无效。")
    before = read(PORT_CONFIG)
    if name and not any(p["port"] == name and p["available"] for p in outputs()):
        raise PanelError("接口已占用或不支持虚拟屏。")
    after = patch_lines(before, {"SVD_PORT": name}, "=")
    if before == after:
        return
    write_config(PORT_CONFIG, after)
    try:
        command("systemctl", "restart", "sunshineVD", timeout=35, check=True)
    except PanelError:
        write_config(PORT_CONFIG, before)
        command("systemctl", "restart", "sunshineVD", timeout=35)
        raise


def monitor_power():
    results = []
    for item in outputs():
        if item["override"] or not (item["connected"] or item["force"] == "off"):
            continue
        output = DRM / (item["card"] + "-" + item["port"])
        bus = re.fullmatch(r"i2c-(\d+)", (output / "ddc").resolve().name)
        if not bus:
            continue
        text = command("ddcutil", "--bus", bus[1], "getvcp", "D6", timeout=7)
        response = re.search(r"sl=0x([0-9a-fA-F]{2})", text)
        states = {"01": "开启", "02": "待机", "03": "挂起", "04": "关闭"}
        mode = states.get(response[1], "未知") if response else "未响应，无法确认待机"
        results.append(f"{item['port']} · {mode}")
    return " / ".join(results) or "未找到可查询的实体屏。"


def _diagnose(status):
    checks = []

    def check(title, passed, message):
        checks.append({"title": title, "ok": bool(passed), "message": message})

    for unit in UNITS:
        query = "is-enabled" if unit == "svd-heal" else "is-active"
        value = command("systemctl", query, unit)
        check(unit, value in ("enabled", "active"), value or "未安装")
    check("启动钩子", status["installed"], "已安装" if status["installed"] else "请更新或修复 SVD")
    fifo = (BASE / "trigger.fifo").is_fifo() and (RUNTIME / "sunshineVD.sock").is_socket()
    check("虚拟屏通信", fifo, "FIFO 和套接字就绪" if fifo else "检查 vd-watcher 和 sunshineVD")
    free = any(p["available"] and (not status["port"] or p["port"] == status["port"]) for p in status["ports"])
    if status["virtual"] and not status["active"]:
        check("虚拟接口", free, "有可用接口" if free else "检查备用接口和 EDID 覆盖权限")
    if status["screen"]:
        screen = status["screen"]
        output = screen["mode"].partition("@")[0]
        scope = status["scope"]
        same = bool(output) and scope["steam"] == output
        check("Steam 界面", same, scope["steam"] if same else "检查 Steam 显示设置的自动分辨率")
        if status["active"]:
            check("强制合成", scope["composite"] == 1, f"GAMESCOPE_COMPOSITE_FORCE = {scope['composite']}")
        stream = status["stream"]
        if stream:
            if "connector" in stream:
                check("采集接口", stream["connector"] == screen["id"],
                      f"KMS {stream['connector']} / DRM {screen['id']}")
            check("帧缓冲", stream["fbErrors"] == 0, f"近期采集错误 {stream['fbErrors']}")
    if values(read(CONFIG)).get("fec_percentage") == "0":
        check("FEC", False, "当前配置为 0，Sunshine 2026.914 会沿用默认值 20%。")
    return checks


def diagnostics():
    status = panel_status()
    details = {
        "SteamOS": values(read(Path("/etc/os-release"))).get("VERSION_ID", "").strip('"'),
        "Linux": os.uname().release,
        "Gamescope PID": command("pgrep", "-x", "gamescope-wl") or "未检测到",
        "Sunshine PID": command("pgrep", "-x", "sunshine") or "未运行",
        "默认音频设备": desktop("pactl", "get-default-sink") or "不可用",
    }
    match = re.search(r"Version:\s+([\w.-]+)", command("flatpak", "info", "--system", APP))
    details["Sunshine"] = match[1] if match else "未安装"
    for render in sorted(Path("/dev/dri").glob("renderD[0-9]*")):
        info = command("vainfo", "--display", "drm", "--device", str(render))
        encoders = sorted(set(re.findall(r"VAProfile(\w+)\s*:\s*VAEntrypointEnc", info)))
        details[render.name] = ", ".join(encoders) or "未检测到 VAAPI 编码能力"
    return {"checks": _diagnose(status), "details": details, "status": status}


# Only display operational events. Exclude command lines, client identities,
# authorization headers and raw configuration dumps from logs and exports.
EVENTS = re.compile(
    r"CLIENT (?:DIS)?CONNECTED|Found connector ID|Mapped '.{1,24}' to kmsgrab|Screencasting with|"
    r"Creating encoder|Color coding:|Color depth:|Streaming bitrate is|Minimum FPS target|"
    r"Found (?:H\.264|HEVC|AV1) encoder|Couldn't get drm fb|Couldn't find monitor|"
    r"(?:[Ff]ailed|[Uu]nable) to (?:init|find|start|open|create)|"
    r"Ready: card|Released card|[Cc]onnecting virtual display|Disconnecting virtual display|"
    r"Watching Sunshine PID|[Ss]unshine.*(?:restarting|gone)|svd-heal|"
    r"pixel clock|Pixel clock|invalid (?:mode|timing)|No free connector|"
    r"Timedout job|GPU HANG|UnsupReq|PCIe Bus Error|\[drm\].*(?:[Ee]rror|[Ff]ail)"
)
PRIVATE = re.compile(r"auth|password|token|cookie|secret|certificate|username|(?:^|\W)pin(?:\W|$)|"
                     r"pairing|executing|config:|://|--env|/root/|/home/|(?:\d+\.){3}\d+|"
                     r"[0-9a-fA-F]{12,}", re.I)


def logs(source):
    if source == "sunshine":
        text = tail(LOG, 131072)
    elif source == "svd":
        text = command("journalctl", "-b", "--no-pager", "-o", "cat", "-n", "200",
                       "-u", "sunshineVD", "-u", "vd-watcher", "-u", "svd-watchdog", "-u", "svd-heal")
    elif source == "gpu":
        text = command("journalctl", "-k", "-b", "--no-pager", "-o", "short-iso", "-n", "80",
                       "-g", "Timedout job|GPU HANG|UnsupReq|PCIe Bus Error|xe .*drm.*(error|fail)")
    else:
        raise PanelError("未知日志类型。")
    lines = []
    for line in text.splitlines():
        if EVENTS.search(line) and not PRIVATE.search(line):
            clean = re.sub(r"^\[?\d{4}-\d\d-\d\d[ T](\d\d:\d\d:\d\d)[\d.,+:]*\]?:?", r"\1", line)
            lines.append(clean[:200])
    return lines[-60:][::-1]


def export_report(directory):
    data = diagnostics()
    data["details"].pop("默认音频设备", None)
    data["logs"] = {key: logs(key) for key in ("sunshine", "svd", "gpu")}
    data["time"] = datetime.now().astimezone().isoformat()
    # Create exclusively and write through the returned descriptor.
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False,
                                     prefix="sunshine-report-", suffix=".json") as report:
        json.dump(data, report, indent=2, ensure_ascii=False)
        report.flush()
        os.fchown(report.fileno(), 1000, 1000)
    return report.name


def maintain(operation):
    require_idle(allow_stale=operation == "recover")
    if operation == "recover":
        if not (RUNTIME / "display.json").exists():
            return "当前没有待恢复的虚拟屏。"
        if command("systemctl", "is-active", "sunshineVD") == "active":
            command(str(VD / "vdctl.sh"), "--disconnect", timeout=25, check=True)
        else:
            command("systemctl", "start", "sunshineVD", timeout=30, check=True)
        if (RUNTIME / "display.json").exists() or not any(p["enabled"] for p in outputs()):
            raise PanelError("请检查实体屏连接和恢复日志。")
        return "实体屏已恢复。"
    if operation == "repair":
        command(str(SVD), "repair", timeout=100, check=True)
    elif operation == "restart_display":
        command("systemctl", "restart", "sunshineVD", "vd-watcher", timeout=45, check=True)
    else:
        raise PanelError("未知维护项目。")
    if not hook_state() or any(command("systemctl", "is-active", unit) != "active" for unit in UNITS[:2]):
        raise PanelError("虚拟屏服务未就绪，请查看日志。")
    return "虚拟屏服务已就绪。"


def test_encoder(codec):
    """Exercise the hardware encoder without capturing a screen or saving a file."""
    require_idle()
    formats = {
        "h264": ("h264_vaapi", "nv12", "high"),
        "hevc": ("hevc_vaapi", "nv12", "main"),
        "hevc10": ("hevc_vaapi", "p010le", "main10"),
        "av1": ("av1_vaapi", "nv12", "main"),
        "av110": ("av1_vaapi", "p010le", "main"),
    }
    if codec not in formats:
        raise PanelError("编码格式无效。")
    encoder, fmt, profile = formats[codec]
    render = values(read(CONFIG)).get("adapter_name") or "/dev/dri/renderD128"
    if not re.fullmatch(r"/dev/dri/renderD\d+", render) or not Path(render).is_char_device():
        raise PanelError("未找到 VAAPI 渲染设备。")
    started = time.monotonic()
    try:
        command("runuser", "-u", "deck", "--", "ffmpeg", "-hide_banner", "-nostdin",
                "-loglevel", "error", "-vaapi_device", render, "-f", "lavfi", "-i",
                "testsrc2=size=3840x2160:rate=60", "-vf", f"format={fmt},hwupload",
                "-c:v", encoder, "-profile:v", profile, "-b:v", "60M", "-frames:v", "60",
                "-an", "-f", "null", "-", timeout=18, check=True)
    except PanelError:
        raise PanelError(f"{encoder} 测试失败，请检查 VAAPI 能力和设备选择。") from None
    return f"{encoder} / {profile} · 已编码 60 帧 4K 测试图，用时 {time.monotonic() - started:.2f} 秒。"


# Use the daemon's own generator in the host Python runtime. The EDID only
# goes to the decoder's stdin. This test never writes to a DRM connector.
CHECK_EDID = """
import json, subprocess, sys
sys.path.insert(0, sys.argv[1])
import svd_display
from src.edid import get_pixel_clock_info
width, height, rate, hdr, hdmi = map(int, sys.argv[2:])
clock, _, _ = get_pixel_clock_info(width, height, rate)
try:
    edid = svd_display.make_edid(width, height, rate, bool(hdr), bool(hdmi))
except ValueError:
    status = 'limit'
else:
    check = subprocess.run(['edid-decode', '--check'], input=edid, capture_output=True)
    status = 'pass' if check.returncode == 0 else 'invalid'
print(json.dumps(dict(clock=round(clock, 2), status=status)))
"""


def check_edid(timing, hdr, validate=False):
    if not isinstance(timing, str) or type(hdr) is not bool:
        raise PanelError("请选择固定分辨率和刷新率。")
    width, height, rate = parse_timing(timing)
    result = []
    supported = []
    for label, hdmi in (("HDMI", "1"), ("DP", "0")):
        data = command("/usr/bin/python3", "-c", CHECK_EDID, str(VD), width, height, rate,
                       str(int(hdr)), hdmi, check=True)
        info = json.loads(data)
        if info["status"] == "pass":
            supported.append(label)
        message = {"pass": "校验通过", "invalid": "校验失败", "limit": "超过像素时钟上限"}
        result.append(f"{label} · {info['clock']} MHz · {message[info['status']]}")
    preferred = values(read(PORT_CONFIG)).get("SVD_PORT", "").split("-")[0]
    if validate and (not supported or (preferred and preferred not in supported)):
        raise PanelError("该模式未通过 EDID 校验，请降低分辨率或刷新率。")
    return " / ".join(result)
