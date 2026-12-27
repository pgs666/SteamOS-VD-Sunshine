"""Typed, allow-listed settings shared by the Decky UI and the host writer."""

import hashlib
from pathlib import Path
import re

from svd_merge import split_prep_cmd, write_config

APP = "dev.lizardbyte.app.Sunshine"
BASE = Path("/root/.var/app") / APP / "config"
CONFIG = BASE / "sunshine/sunshine.conf"
PREFERENCES = BASE / "svd-stream.conf"
HOOK = BASE / "vd-connect.sh"
SVD = Path("/home/deck/.local/bin/svd")
VD = Path("/home/deck/sunshine_virt_display")
RUNTIME = Path("/run/svd")
PORT_CONFIG = Path("/etc/svd.conf")
PANEL_BACKUP = CONFIG.with_suffix(".conf.before-panel")
MODE_OPTIONS = {
    "client": "跟随客户端",
    "3840x2160@60": "4K · 60 Hz",
    "3840x2160@50": "4K · 50 Hz",
    "3840x2160@30": "4K · 30 Hz",
    "3440x1440@60": "3440 × 1440 · 60 Hz",
    "2560x1600@60": "2560 × 1600 · 60 Hz",
    "2560x1440@60": "1440p · 60 Hz",
    "2560x1440@90": "1440p · 90 Hz",
    "2560x1440@120": "1440p · 120 Hz",
    "2560x1440@144": "1440p · 144 Hz",
    "1920x1200@60": "1920 × 1200 · 60 Hz",
    "1920x1080@60": "1080p · 60 Hz",
    "1920x1080@90": "1080p · 90 Hz",
    "1920x1080@120": "1080p · 120 Hz",
    "1920x1080@144": "1080p · 144 Hz",
    "1280x800@60": "1280 × 800 · 60 Hz",
    "1280x800@90": "1280 × 800 · 90 Hz",
    "1280x720@60": "720p · 60 Hz",
}
CODECS = {"0": "自动检测", "1": "禁用", "2": "仅 8 位", "3": "允许 10 位 HDR"}


class PanelError(Exception):
    """Safe, user-visible operation failure."""


def choice(title, options, default="", hint=""):
    return dict(title=title, kind="choice", options=options, default=default, hint=hint)


def switch(title, default=True, hint=""):
    return dict(title=title, kind="switch", default="enabled" if default else "disabled", hint=hint)


def number(title, default, minimum, maximum, hint=""):
    return dict(title=title, kind="number", default=str(default), low=minimum, high=maximum, hint=hint)


def named(values):
    return {value: value for value in values.split()}


# Keep all writable keys here. Free-form commands, hooks and paths are never accepted.
GROUPS = {
    "display": {
        "virtual": switch("使用虚拟屏幕", hint="开启后，串流期间停止实体屏的视频输出。"),
        "timing": choice("虚拟屏模式", MODE_OPTIONS, "client",
                         "仅改变主机输出。Moonlight 的串流分辨率和帧率在客户端设置。"),
        "hdr": choice("虚拟屏 HDR", {"client": "跟随客户端", "hdr": "始终声明 HDR", "sdr": "仅 SDR"},
                      "client", "控制 EDID 的 HDR 能力。实际色深取决于编码器和客户端。"),
    },
    "video": {
        "encoder": choice("编码器", {"": "自动", "vaapi": "VAAPI", "software": "软件编码"}),
        "capture": choice("采集方式", {"": "自动", "kms": "KMS", "x11": "X11", "wlr": "Wayland · wlr"},
                          hint="游戏模式建议自动或 KMS。X11 与 wlr 需要对应的桌面会话。"),
        "adapter_name": choice("渲染设备", {"": "自动"}),
        "output_name": choice("采集屏幕", {"": "自动", **{str(n): f"索引 {n}" for n in range(4)}},
                              hint="虚拟屏建议自动。这里填写 Sunshine 的显示索引，区别于 DRM 接口编号。"),
        "hevc_mode": choice("HEVC / H.265", CODECS, "0"),
        "av1_mode": choice("AV1", CODECS, "0"),
        "minimum_fps_target": number("最低发送帧率", 0, 0, 240, "0 跟随 Sunshine 默认策略。"),
        "qp": number("量化参数 QP", 28, 0, 51, "仅在编码器使用固定量化模式时生效。"),
    },
    "vaapi": {
        "vaapi_quality": choice("质量偏好", {"": "自动", "speed": "速度优先",
                                          "balanced": "均衡", "quality": "画质优先"}),
        "vaapi_rc": choice("码率控制", {"": "自动", **{v: v.upper() for v in
                                                 ("cbr", "vbr", "cqp", "icq", "qvbr", "avbr")}},
                           hint="可用模式由显卡驱动决定。"),
        "vaapi_blbrc": switch("块级码率控制", False),
        "vaapi_strict_rc_buffer": switch("严格限制码率缓冲", False, "限制瞬时码率峰值。"),
    },
    "software": {
        "sw_preset": choice("软件编码预设", named("ultrafast superfast veryfast faster fast medium slow slower veryslow"),
                            "superfast"),
        "sw_tune": choice("软件编码调优", named("zerolatency film animation grain stillimage fastdecode"),
                          "zerolatency"),
        "min_threads": number("最低线程数", 2, 1, 64),
    },
    "network": {
        "max_bitrate": number("码率上限 · kbps", 0, 0, 1000000, "0 不限速。100 Mbps 可填 100000。"),
        "fec_percentage": number("前向纠错 FEC · %", 20, 1, 255, "数值越高，冗余和带宽开销越大。"),
        "packetsize": number("数据包大小 · 字节", 0, 0, 1392, "0 自动。手动范围为 1024–1392。"),
        "ping_timeout": number("连接超时 · 毫秒", 10000, 1000, 120000),
        "sunshine_name": dict(title="广播名称", kind="text", default="", hint="留空使用主机名。"),
    },
    "audio": {
        "stream_audio": switch("传输音频"),
        "audio_sink": choice("音频输出设备", {"": "系统默认"}),
        "virtual_sink": choice("虚拟音频设备", {"": "自动"},
                               hint="客户端关闭主机声音时使用。"),
    },
    "input": {
        "controller": switch("允许手柄"),
        "gamepad": choice("模拟手柄类型", {"": "自动", "generic": "通用手柄", "x360": "Xbox 360",
                                          "xone": "Xbox One", "xseries": "Xbox Series",
                                          "ds4": "DualShock 4", "ds5": "DualSense", "switch": "Switch Pro"}),
        "back_button_timeout": number("返回键长按 · 毫秒", -1, -1, 10000, "−1 关闭长按映射。"),
        "motion_as_ds4": switch("体感手柄模拟为 PlayStation 手柄"),
        "touchpad_as_ds4": switch("触控板手柄模拟为 PlayStation 手柄"),
        "ds4_back_as_touchpad_click": switch("返回键映射为触控板按下"),
        "native_pen_touch": switch("原生触控与手写笔"),
    },
    "keyboard": {
        "keyboard": switch("允许键盘"),
        "mouse": switch("允许鼠标"),
        "always_send_scancodes": switch("始终发送扫描码"),
        "high_resolution_scrolling": switch("高精度滚动"),
        "key_rightalt_to_key_win": switch("右 Alt 映射为 Windows 键", False),
        "key_repeat_delay": number("按键重复延迟 · 毫秒", 500, 0, 5000),
        "key_repeat_frequency": number("按键重复频率 · Hz", 24.9, 0, 200),
    },
    "logging": {
        "min_log_level": choice("Sunshine 日志级别", named("verbose debug info warning error fatal none"),
                                "info", "详细日志会增加开销。完成排查后建议调回 info。"),
        "locale": choice("Web 控制台语言", {"en": "English", "zh": "简体中文", "zh_TW": "繁體中文",
                                     "ja": "日本語", "ko": "한국어"}, "en"),
    },
}


def read(path):
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return ""


def version(text):
    return hashlib.sha256(text.encode()).hexdigest()


def values(text):
    result = {}
    for line in text.splitlines():
        key, sep, value = line.partition("=")
        if sep and key.strip().isidentifier():
            result[key.strip()] = value.partition("#")[0].strip()
    return result


def patch_lines(text, patch, separator=" = "):
    """Preserve unowned fields, multiline commands, comments and key order."""
    result = []
    seen = set()
    for line in text.splitlines(keepends=True):
        key, sep, value = line.partition("=")
        key = key.strip()
        if not sep or key not in patch:
            result.append(line)
            continue
        comment = value.partition("#")[1:]
        if comment[0] and separator == "=":
            # A shell data file or systemd EnvironmentFile needs a bare value.
            result.append("".join(comment).rstrip("\r\n") + "\n")
        if patch[key] and key not in seen:
            suffix = " " if comment[0] and separator != "=" else "\n"
            result.append(f"{key}{separator}{patch[key]}" + suffix)
        if comment[0] and separator != "=":
            result.append("".join(comment).rstrip("\r\n") + "\n")
        seen.add(key)
    merged = "".join(result)
    for key, value in patch.items():
        if key not in seen and value:
            if merged and not merged.endswith("\n"):
                merged += "\n"
            merged += f"{key}{separator}{value}\n"
    return merged


def parse_timing(value):
    match = re.fullmatch(r"([1-9]\d{2,3})x([1-9]\d{2,3})@([1-9]\d{1,2})", value, re.ASCII)
    if not match:
        raise PanelError("请填写完整的宽度、高度和刷新率。")
    width, height, rate = map(int, match.groups())
    if not (320 <= width <= 4095 and 200 <= height <= 4095 and 24 <= rate <= 235):
        raise PanelError("宽度需在 320–4095，高度 200–4095，刷新率 24–235 Hz。")
    return match.groups()


def validate(key, value, spec):
    if not isinstance(value, str) or len(value) > 192 or any(c in value for c in "\r\n\0#"):
        raise PanelError("设置包含无效字符。")
    if not value:
        return  # Reset this key to Sunshine's built-in default.
    if key == "timing" and value != "client":
        parse_timing(value)
        return
    if spec["kind"] == "switch":
        valid = value in ("enabled", "disabled")
    elif spec["kind"] == "choice":
        valid = value in spec["options"]
    elif spec["kind"] == "number":
        pattern = r"\d{1,3}(?:\.\d{1,2})?" if key == "key_repeat_frequency" else r"-?[0-9]{1,8}"
        valid = bool(re.fullmatch(pattern, value)) and spec["low"] <= float(value) <= spec["high"]
        if valid and key == "packetsize":
            valid = value == "0" or int(value) >= 1024
    else:
        valid = value.isprintable() and len(value) <= 64 and value.strip() == value
    if not valid:
        raise PanelError(f"请检查「{spec['title']}」的取值。")


def fields(group, sinks):
    if group not in GROUPS:
        raise PanelError("未知设置分组。")
    result = dict(GROUPS[group])
    if group == "video":
        adapters = {str(p): p.name for p in sorted(Path("/dev/dri").glob("renderD[0-9]*"))}
        result["adapter_name"] = choice("渲染设备", {"": "自动", **adapters})
    if group == "audio":
        for key in ("audio_sink", "virtual_sink"):
            result[key] = {**result[key], "options": {**result[key]["options"], **sinks}}
    return result


def get_settings(group, sinks):
    text = read(PREFERENCES if group == "display" else CONFIG)
    current = values(text)
    specs = fields(group, sinks)
    items = []
    for key, spec in specs.items():
        value = current.get(key, spec["default"])
        if spec["kind"] == "switch":
            value = "enabled" if value.lower() in ("1", "yes", "true", "enabled", "on") else "disabled"
        if key == "fec_percentage" and value == "0":
            spec = {**spec, "hint": "配置值为 0。当前版本接受 1–255，超出范围时沿用默认值 20%。"}
        items.append(dict(key=key, value=value, explicit=key in current, **spec))
    return {"items": items, "revision": version(text)}


def save_settings(group, changes, revision, sinks):
    specs = fields(group, sinks)
    if not isinstance(changes, dict) or not changes or not changes.keys() <= specs.keys():
        raise PanelError("设置项无效。")
    for key, value in changes.items():
        validate(key, value, specs[key])
    path = PREFERENCES if group == "display" else CONFIG
    before = read(path)
    if version(before) != revision:
        raise PanelError("配置已在别处更新，请重新打开此页。")
    if path == CONFIG and not before:
        raise PanelError("找不到现有的 Sunshine 配置。")
    after = patch_lines(before, changes, "=" if group == "display" else " = ")
    if before == after:
        return False
    if path == CONFIG:
        # An external editor may have left incomplete JSON. Never silently drop a hook.
        try:
            if split_prep_cmd(before)[1] != split_prep_cmd(after)[1]:
                raise PanelError("启动命令发生变化，已取消写入。")
        except ValueError as exc:
            raise PanelError("启动命令格式异常，请先检查 Sunshine 配置。") from exc
        write_config(PANEL_BACKUP, before)
    write_config(path, after)
    return True


def restore_settings():
    """Restore panel-owned keys while preserving any newer, unrelated settings."""
    previous = read(PANEL_BACKUP)
    current = read(CONFIG)
    if not previous or not current:
        raise PanelError("缺少配置备份。")
    allowed = {key for group, specs in GROUPS.items() if group != "display" for key in specs}
    old = values(previous)
    now = values(current)
    changes = {key: old.get(key, "") for key in allowed if old.get(key) != now.get(key)}
    if not changes:
        return False
    updated = patch_lines(current, changes)
    if split_prep_cmd(updated)[1] != split_prep_cmd(current)[1]:
        raise PanelError("无法安全地还原启动命令。")
    write_config(CONFIG, updated)
    return True
