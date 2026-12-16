"""提醒渠道：本机弹窗 + 提示音，以及 config.ini 里填了参数的网络推送。"""
import base64
import hashlib
import hmac
import json
import os
import subprocess
import sys
import time
import urllib.parse

from net import post_form, post_json

# 借 PowerShell 的身份发通知，这样不用打包成应用也能弹出系统通知
_POWERSHELL_APP = "{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe"


def _toast(title, body):
    """系统通知。macOS 用 osascript，Windows 用 PowerShell（会留在操作中心里）。弹不出来时抛异常。"""
    if sys.platform == "darwin":
        script = 'on run argv\n display notification (item 2 of argv) with title (item 1 of argv)\nend run'
        subprocess.run(["osascript", "-e", script, title, body], capture_output=True, timeout=15, check=True)
        return
    import ctypes  # noqa: F401 (仅 Windows 路径用到)

    def esc(s):
        return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
                 .replace("\n", "&#10;").replace("'", "''"))
    xml = ('<toast duration="long"><visual><binding template="ToastGeneric">'
           "<text>%s</text><text>%s</text></binding></visual>"
           '<audio src="ms-winsoundevent:Notification.Looping.Alarm2"/></toast>') % (esc(title), esc(body))
    script = (
        "$ErrorActionPreference='Stop'\n"
        "[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications,"
        " ContentType = WindowsRuntime]\n"
        "[void][Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument,"
        " ContentType = WindowsRuntime]\n"
        "$xml = New-Object Windows.Data.Xml.Dom.XmlDocument\n"
        "$xml.LoadXml('%s')\n"
        "$toast = New-Object Windows.UI.Notifications.ToastNotification $xml\n"
        "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('%s').Show($toast)\n"
    ) % (xml, _POWERSHELL_APP)
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-EncodedCommand", encoded],
                   capture_output=True, timeout=30, check=True,
                   creationflags=subprocess.CREATE_NO_WINDOW)


def _message_box(title, body):
    """弹窗的兜底：置顶的系统对话框，会一直留着，直到点"确定"。"""
    if sys.platform == "darwin":
        script = 'on run argv\n display alert (item 1 of argv) message (item 2 of argv) as warning\nend run'
        subprocess.run(["osascript", "-e", script, title, body], capture_output=True, timeout=3600, check=False)
        return
    import ctypes
    MB_ICONWARNING, MB_SETFOREGROUND, MB_TOPMOST = 0x30, 0x10000, 0x40000
    ctypes.windll.user32.MessageBoxW(0, body, title, MB_ICONWARNING | MB_SETFOREGROUND | MB_TOPMOST)


def _beep():
    if sys.platform == "darwin":
        sound = "/System/Library/Sounds/Glass.aiff"
        if os.path.exists(sound):
            subprocess.run(["/usr/bin/afplay", sound], capture_output=True, timeout=10, check=False)
        return
    import winsound
    winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)


def popup(title, body, beeps=3):
    """本机提醒：系统通知 + 连响几声。通知发不出去就退回对话框。"""
    try:
        _toast(title, body)
    except Exception:  # noqa: BLE001
        if sys.platform != "darwin":
            _message_box(title, body)
    for _ in range(max(0, int(beeps))):
        try:
            _beep()
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.35)


def _serverchan(key, title, body):
    r = json.loads(post_form("https://sctapi.ftqq.com/%s.send" % key, {"title": title, "desp": body}))
    if r.get("code") != 0:
        raise RuntimeError(r.get("message", r))


def _pushplus(token, title, body):
    r = json.loads(post_json("https://www.pushplus.plus/send",
                             {"token": token, "title": title, "content": body}))
    if r.get("code") != 200:
        raise RuntimeError(r.get("msg", r))


def _dingtalk(webhook, secret, title, body):
    if secret:   # 安全设置选"加签"时，要把时间戳和签名带在地址上
        ts = str(round(time.time() * 1000))
        digest = hmac.new(secret.encode(), ("%s\n%s" % (ts, secret)).encode(), hashlib.sha256).digest()
        webhook += "&timestamp=%s&sign=%s" % (ts, urllib.parse.quote_plus(base64.b64encode(digest)))
    r = json.loads(post_json(webhook, {"msgtype": "text", "text": {"content": title + "\n" + body}}))
    if r.get("errcode"):
        raise RuntimeError(r.get("errmsg", r))


def _wecom(webhook, title, body):
    r = json.loads(post_json(webhook, {"msgtype": "text", "text": {"content": title + "\n" + body}}))
    if r.get("errcode"):
        raise RuntimeError(r.get("errmsg", r))


def send(cfg, title, body):
    """走一遍所有打开的渠道。返回 (至少有一个成功, 每个渠道的结果)。"""
    channels = [
        ("弹窗", cfg.getboolean("alert", "popup", fallback=True),
         lambda: popup(title, body, cfg.getint("alert", "beeps", fallback=3))),
        ("Server酱", cfg.get("serverchan", "sendkey", fallback="").strip(),
         lambda: _serverchan(cfg.get("serverchan", "sendkey").strip(), title, body)),
        ("PushPlus", cfg.get("pushplus", "token", fallback="").strip(),
         lambda: _pushplus(cfg.get("pushplus", "token").strip(), title, body)),
        ("钉钉", cfg.get("dingtalk", "webhook", fallback="").strip(),
         lambda: _dingtalk(cfg.get("dingtalk", "webhook").strip(), cfg.get("dingtalk", "secret", fallback="").strip(),
                           title, body)),
        ("企业微信", cfg.get("wecom", "webhook", fallback="").strip(),
         lambda: _wecom(cfg.get("wecom", "webhook").strip(), title, body)),
    ]
    results, ok = [], False
    for label, on, deliver in channels:
        if not on:
            continue
        try:
            deliver()
            results.append(label + " 成功")
            ok = True
        except Exception as e:  # noqa: BLE001 - 一个渠道不通不影响其它渠道
            results.append("%s 失败（%s）" % (label, e))
    if not results:
        results.append("没有开启任何提醒渠道（见 config.ini 的 [alert] popup）")
    return ok, "；".join(results)
