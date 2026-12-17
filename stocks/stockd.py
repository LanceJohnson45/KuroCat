"""无界面的股票信号引擎：由 KuroCat.app（macOS）启动，监听本机 27521 给股票面板用，
并通过 127.0.0.1:27420 让 KuroCat 冒气泡、做表情。

和 Windows 版 pet.py 的监控部分等价，但去掉了 PyQt5 / 托盘 / Windows API 依赖：

    python3 stocks/stockd.py --data-dir "$HOME/Library/Application Support/KuroCatStocks"

数据（自选库、指标、规则、模拟持仓、K 线缓存、日志）都在 --data-dir 里。
"""
import argparse
import datetime as dt
import os
import shutil
import signal
import sys
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

_log_path = None


def log(msg):
    line = "[%s] %s" % (dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    try:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()
    except OSError:
        pass
    if _log_path:
        try:
            with open(_log_path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except OSError:
            pass


def main():
    global _log_path
    ap = argparse.ArgumentParser(description="KuroCat macOS 股票信号引擎")
    ap.add_argument("--data-dir", default=os.environ.get(
        "KUROCAT_STOCKS_DATA", os.path.expanduser("~/Library/Application Support/KuroCatStocks")))
    ap.add_argument("--cat-port", type=int, default=int(os.environ.get("KUROCAT_STOCKS_CAT_PORT", "27420")))
    ap.add_argument("--web-port", type=int, default=int(os.environ.get("KUROCAT_STOCKS_WEB_PORT", "27521")))
    ap.add_argument("--parent-pid", type=int, default=0,
                    help="KuroCat.app 的进程号；它退出后本引擎跟着退出，不留孤儿进程")
    args = ap.parse_args()

    data_dir = os.path.abspath(os.path.expanduser(args.data_dir))
    os.makedirs(data_dir, exist_ok=True)
    # paths.py / store.py / quotes.py 在 import 时读取数据根目录，必须先设好环境变量再 import 本地模块。
    os.environ["KUROCAT_STOCKS_DATA"] = data_dir
    _log_path = os.path.join(data_dir, "engine.log")

    # 默认配置放在可写目录：方便用户修改；没有就从随包资源里复制一份。
    config_path = os.path.join(data_dir, "config.ini")
    if not os.path.exists(config_path):
        src = os.path.join(BASE_DIR, "config.ini")
        if os.path.exists(src):
            shutil.copyfile(src, config_path)
            log("已创建配置文件 %s" % config_path)

    import configparser

    import ai
    import cat_protocol
    import narrative
    import notify
    import portfolio
    import rules
    from monitor import Monitor
    from store import Store, first_run
    from webui import WebUI

    cfg = configparser.ConfigParser()
    cfg.read(config_path, encoding="utf-8")
    if not cfg.has_section("kurocat"):
        cfg.add_section("kurocat")
    cfg.set("kurocat", "port", str(args.cat_port))

    store = Store(data_dir)
    first_run(store, config_path)
    monitor = Monitor(store, cfg, log=log)
    pf = portfolio.Portfolio(store, monitor, log=log)
    monitor.portfolio = pf
    monitor.on("quotes", pf.on_quotes)

    pet = cat_protocol.MacPet(port=args.cat_port, log=log, view_w=420)

    def custom_sides():
        return getattr(getattr(monitor, "directions", None), "custom", ())

    pet.set_faces(store.settings().get("expressions"), play=False, custom=custom_sides(),
                  bubbles=cat_protocol.bubbles_from(store.settings().get("bubbleColors"), custom_sides()))
    pet.set_monitoring(monitor.is_on())
    pet.start()

    # ---------- 监控事件 -> 气泡 / 表情 / 通知 ----------
    def on_speech(lines, seconds, kind):
        if kind in ("report", "pre", "post"):
            pet.report(lines, seconds, market_first=kind == "post")
        elif kind == "holdings":
            pet.holdings_say(lines, seconds)
        else:
            pet.say(lines, seconds)
        if kind in ("report", "pre", "post") and cfg.getboolean("report", "popup", fallback=True):
            threading.Thread(target=notify_report, args=(lines,), daemon=True).start()

    def notify_report(lines):
        title = lines[0].strip("【】") if lines else "播报"
        ok, summary = notify.send(cfg, title, "\n".join(lines[1:]))
        log("播报已通知 → %s" % summary)

    ai_assistant = ai.Assistant(store, monitor, cfg, log=log)

    def on_alerts(alerts):
        pet.show_alerts(alerts, cfg.getint("pet", "alert_seconds", fallback=45))
        for a in alerts:
            log("信号 %s｜%s" % (a["title"], a["body"].replace("\n", " ")))
        threading.Thread(target=notify_alerts, args=(alerts,), daemon=True).start()
        try:
            ai_assistant.alerts(alerts)
        except Exception as e:  # noqa: BLE001
            log("AI 解读排入失败：%r" % e)

    def notify_alerts(alerts):
        title = alerts[0]["title"] if len(alerts) == 1 else "信号提醒：%d 条" % len(alerts)
        ok, summary = notify.send(cfg, title, "\n".join(a["title"] for a in alerts[:4]) + "\n" + narrative.RISK)
        log("已提醒 → %s" % summary)

    def on_holdings(final):
        if final and ai_assistant:
            try:
                ai_assistant.holdings("收盘总结以后", auto=True)
            except ValueError:
                pass

    monitor.on("speech", on_speech)
    monitor.on("alerts", on_alerts)
    monitor.on("mood", pet.set_mood)
    monitor.on("holdings", on_holdings)
    monitor.on("error", lambda text: log("监控出错：" + text))

    def on_ai_thinking(text):
        pet.thinking(text)

    def on_ai_speech(lines, seconds):
        hold = getattr(monitor, "hold_speech", None)
        if hold:
            hold(seconds)
        pet.ai_say(lines, seconds)

    def wait_quiet(seconds):
        speaker, hold = pet.speaker, getattr(monitor, "hold_speech", None)
        end, idle = time.time() + seconds, None
        while time.time() < end:
            if hold:
                hold(3)
            if speaker.busy:
                idle = None
            else:
                idle = idle or time.time()
                if time.time() - idle >= 1.5:
                    return
            time.sleep(0.25)

    ai_assistant.hooks.update(thinking=on_ai_thinking, say=on_ai_speech, quiet=wait_quiet,
                              forget=pet.forget_thinking)
    ai_assistant.start()

    # ---------- 网页服务（面板 + 设置读写） ----------
    state = {"quitting": False}

    launch_agent_path = os.path.expanduser("~/Library/LaunchAgents/com.chanke.kurocat.stocks.plist")

    def autostart_enabled():
        """登录时启动的是 KuroCat.app（脚本由它拉起）；用 LaunchAgent 登记，不用 Windows 注册表。"""
        if sys.platform == "darwin":
            return os.path.exists(launch_agent_path)
        return os.path.exists(os.path.join(data_dir, "autostart"))

    def set_autostart(on):
        on = bool(on)
        if sys.platform != "darwin":
            marker = os.path.join(data_dir, "autostart")
            try:
                if on:
                    open(marker, "w", encoding="utf-8").close()
                elif os.path.exists(marker):
                    os.remove(marker)
            except OSError:
                pass
            return on
        import plistlib
        import subprocess
        uid = os.getuid()
        if on:
            app = os.environ.get("KUROCAT_APP_BUNDLE") or "/Applications/KuroCat.app"
            data = {
                "Label": "com.chanke.kurocat.stocks",
                "ProgramArguments": ["/usr/bin/open", "-g", app],
                "RunAtLoad": True,
                "LimitLoadToSessionType": "Aqua",
            }
            try:
                os.makedirs(os.path.dirname(launch_agent_path), exist_ok=True)
                with open(launch_agent_path, "wb") as f:
                    plistlib.dump(data, f)
                subprocess.run(["launchctl", "bootout", "gui/%d" % uid, launch_agent_path],
                               capture_output=True, timeout=10)
                r = subprocess.run(["launchctl", "bootstrap", "gui/%d" % uid, launch_agent_path],
                                   capture_output=True, timeout=10)
                if r.returncode != 0:
                    log("登记开机自启失败：%s" % (r.stderr or b"").decode("utf-8", "replace").strip())
            except (OSError, subprocess.SubprocessError) as e:
                log("登记开机自启失败：%r" % e)
        else:
            try:
                subprocess.run(["launchctl", "bootout", "gui/%d" % uid, launch_agent_path],
                               capture_output=True, timeout=10)
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                os.remove(launch_agent_path)
            except OSError:
                pass
        return on

    web = None

    def on_changed():
        monitor.touch()
        pet.say(["设置已更新，马上重算一遍"], 4)

    def push_faces():
        pet.set_faces(store.settings().get("expressions"), custom=custom_sides(),
                      bubbles=cat_protocol.bubbles_from(store.settings().get("bubbleColors"), custom_sides()))

    def preview_face(action):
        pet.preview(action)

    def set_monitoring(on):
        monitor.set_on(on)
        pet.set_monitoring(on)
        pet.say(["监控已开启"] if on else ["监控已关闭，我睡了"], 4)

    def quit_engine():
        if state["quitting"]:
            return
        state["quitting"] = True
        log("收到退出请求，正在停止引擎…")
        threading.Thread(target=_shutdown, daemon=True).start()

    def _shutdown():
        try:
            if web:
                web.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            ai_assistant.stop()
        except Exception:  # noqa: BLE001
            pass
        try:
            pet.quit()
        except Exception:  # noqa: BLE001
            pass
        try:
            monitor.stop()
        except Exception:  # noqa: BLE001
            pass
        os._exit(0)

    web = WebUI(store, monitor, log=log, port=args.web_port, autostart=autostart_enabled,
                ai=ai_assistant, portfolio=pf)
    web.changed.connect(on_changed)
    web.toggle_monitor.connect(set_monitoring)
    web.faces_changed.connect(push_faces)
    web.face.connect(preview_face)
    web.autostart.connect(set_autostart)
    web.quit_app.connect(quit_engine)
    web.holdings_now.connect(monitor.say_holdings)

    if not web.start():
        log("网页端口 %d 被占用（可能已有一个股票引擎在运行），本次退出。" % args.web_port)
        return 1

    monitor.start()
    log("股票引擎已启动（%s）：%s" % (data_dir, monitor.status_text()))

    stop = threading.Event()

    def parent_alive():
        """PyInstaller --onefile 下脚本跑在 bootloader 的子进程里，os.getppid() 是 bootloader 不是 KuroCat，
        所以直接按 PID 探活（kill(pid, 0)）。"""
        try:
            os.kill(args.parent_pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            return True
        except OSError:
            return False

    def handle_signal(*_args):
        stop.set()

    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            signal.signal(sig, handle_signal)
        except (ValueError, OSError):
            pass

    try:
        while not stop.wait(1.0):
            if state["quitting"]:
                break
            if args.parent_pid and not parent_alive():
                log("KuroCat 已退出，股票引擎跟着停止。")
                break
    finally:
        _shutdown()
    return 0


if __name__ == "__main__":
    sys.exit(main())
