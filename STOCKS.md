# KuroCat macOS · 同花顺指标股票版（fork 定制）

这个 fork（`LanceJohnson45/KuroCat`）把 [`purocat_ths_signal`](https://github.com/LanceJohnson45/purocat_ths_signal)
的同花顺指标 / 规则信号 / 模拟持仓 / 小猫播报能力接到了 **macOS 原生 KuroCat** 上：原生菜单多了「股票 📈」，
原生 WKWebView 窗口承载原来的六页股票面板，Python 引擎作为本地侧车运行，继续用同一套 `/agent/event` 协议
让小猫冒气泡、做表情。Windows 版仍在 `purocat_ths_signal` 维护，两边共用同一份引擎与网页代码。

## 结构

| 位置 | 作用 |
|---|---|
| `stocks/` | 股票引擎与网页面板（来自 `purocat_ths_signal`，见下「与 purocat 同步」） |
| `stocks/stockd.py` | 无界面引擎入口（不依赖 PyQt5 / Windows 注册表），被 `KuroCat.app` 拉起 |
| `stocks/cat_protocol.py` | 与 KuroCat 的本机事件协议（`/health`、`/agent/event`）、气泡切句、表情联动、`MacPet` |
| `stocks/web/stocks.html`、`web/base.css` | macOS 独立面板页宿主与深色 KuroCat 风格基底（复用 `stocks.js` / `stocks.css`） |
| `Sources/StockBridge.swift` | 仅监听 `127.0.0.1:27420` 的本机 HTTP 桥：`GET /health`、`POST /agent/event`，拒绝带浏览器 Origin 的请求 |
| `Sources/StockEngine.swift` | 定位引擎与 Python（或打包好的 `stockd` helper），启动/停止子进程（父进程退出即回收），轮询健康状态 |
| `Sources/StockPanel.swift` | 「KuroCat 股票」窗口（WKWebView 加载 `http://127.0.0.1:27521/stocks.html`，只允许本机导航） |
| `Sources/OverlayWindow.swift` | 猫头上方最多 4 条股票气泡（按方向着色 + 角标，2 行换行，自动到期） |
| `Sources/CatPhysics.swift` | 把引擎动作名（happy / curious / think / boop / dizzy / chin / angry / sleep / wake）映射到现有表情状态 |

## 运行链路

```mermaid
flowchart LR
  A[KuroCat.app<br/>AppDelegate] --> B[StockEngine<br/>启动 stockd.py]
  A --> C[StockBridge :27420]
  A --> D[StockPanel<br/>WKWebView :27521/stocks.html]
  B --> E[Python 监控引擎<br/>monitor / rules / portfolio / ai]
  E -->|GET /health<br/>POST /agent/event| C
  D -->|同源 /api & 静态页| F[webui.py :27521]
  F --> E
  C -->|气泡 / 动作| G[OverlayWindow & CatPhysics]
```

- 数据目录：`~/Library/Application Support/KuroCatStocks/`（`settings.json`、`watchlist.json`、`rules.json`、
  模拟持仓 `portfolio.json`、K 线缓存 `data/bars/`、日志 `engine.log` / `engine-console.log`、`config.ini`）。
- 引擎启动后默认跟随 KuroCat 生命周期：KuroCat 退出或被强杀，`stockd.py` 通过 `--parent-pid` 检测到后自行退出。
- 菜单「股票 📈」：打开股票面板、查看引擎状态、重新启动 / 停止引擎、打开数据目录。
  面板里「提醒 → 退出信号助手」会停止引擎（再从菜单打开面板会重新拉起）。
- 「设置 → 开机自动启动」：写入 `~/Library/LaunchAgents/com.chanke.kurocat.stocks.plist`（`open -g <KuroCat.app>`）。

## 本机开发

```bash
# 需要一个带 numpy 的 Python 3；开发时会依次找：
#   $KUROCAT_STOCKS_PYTHON → stocks/.venv → 仓库 .venv → 同级 purocat_ths_signal/.venv
#   → /opt/homebrew/bin/python3 → /usr/local/bin/python3 → /usr/bin/python3
cd stocks && python3 -m unittest discover tests     # 411 个测试（2 个 test_remind 用例因真实日期漂移超出 within_days=7 失败，上游基线同样）
cd .. && ./build.sh                                # 会把 stocks/ 复制进 KuroCat.app/Contents/Resources/stocks
open KuroCat.app                                   # 右键小猫 / 菜单栏图标 → 股票 📈

# 临时自动打开面板（联调用）：
KUROCAT_STOCKS_OPEN_PANEL=1 ./KuroCat.app/Contents/MacOS/KuroCat
```

面板页也可以直接用浏览器调试：`http://127.0.0.1:27521/stocks.html`（引擎开着时）。

### 引擎接口约定（与 Windows 版一致）

- `GET http://127.0.0.1:27420/health` → `{"ok":true,"version":"1.8.3","stocksTab":1,...}`
- `POST http://127.0.0.1:27420/agent/event`：
  - `{"kind":"bubble","session":"…","text":"…","source":"信号助手","ttlMs":45000}`
  - `{"kind":"status","status":"error|done|waiting|thinking", ...}`（带颜色字条）
  - `{"kind":"action","action":"happy|curious|think|boop|dizzy|chin|angry|sleep|wake"}`
- 股票网页服务固定在 `127.0.0.1:27521`；`/api/` 的写请求必须带认得出来的 `Origin`（本机面板页或原
  Tauri 页面来源），只读 `GET` 允许同源无 Origin（WKWebView 同源 fetch 不带 Origin）；页面文件只答本地 Host。

### 打包独立引擎（可选，不依赖系统 Python/numpy）

```bash
python3 -m pip install pyinstaller numpy
bash scripts/build-stocks-helper.sh        # 产出 stocks/bin/stockd（单文件，当前架构）
./build.sh                                 # 自动把 stocks/bin/stockd 一并放进 App 资源
```

`StockEngine.swift` 会优先使用 `Resources/stocks/bin/stockd`，找不到才回退到系统 Python 3 + numpy。
正式发布时请分别在 arm64 / x86_64 机器上各构建一次（PyInstaller 不支持交叉编译）。

## 与 purocat_ths_signal 同步

本 fork 的 `stocks/` 是 `purocat_ths_signal` 的副本 + macOS 适配层。**未改动、可直接同步**的文件：

```
ai.py bars.py explain.py formula.py indicators.py monitor.py narrative.py net.py
periods.py portfolio.py quotes.py rules.py schedule.py sources.py store.py
formula_lang/  web/stocks.css  config.ini  requirements.txt
```

可用 `bash scripts/sync-stocks-engine.sh [../purocat_ths_signal]` 把这些文件从另一个仓库同步过来。
以下文件是 macOS 适配/新增，**不要被覆盖**：

| 文件 | 差异 |
|---|---|
| `stocks/stockd.py`、`stocks/cat_protocol.py` | fork 新增：无界面入口、协议客户端、LaunchAgent 开机自启 |
| `stocks/webui.py` | 去掉 PyQt5 依赖（内置 `_Signal`/`QObject`），增加 `/stocks.html`、`/base.css` 与同源 Origin 规则 |
| `stocks/paths.py` | 支持 `KUROCAT_STOCKS_DATA` 指定数据目录 |
| `stocks/notify.py` | macOS 用 `osascript` 通知 + `afplay` 提示音，保留 Windows 分支 |
| `stocks/web/stocks.html`、`stocks/web/base.css` | fork 新增：独立面板宿主页与 KuroCat 菜单样式基底 |
| `stocks/web/stocks.js` | 只改了一条连不上时的提示文案（指向菜单重启引擎），其余与 purocat 同步 |
| `stocks/tests/` | 去掉 `test_kurocat.py` / `test_pet_wiring.py`，`kurocat` 导入改 `cat_protocol`，Origin 断言按同源面板更新 |

## 已知边界

- 面板 UI 与 Windows 版共用 `stocks.js`，但 macOS 原生 App 的窗口样式用 `base.css` 复刻了 KuroCat 深色卡片风，
  个别细节（滑条、下拉箭头）可能与 Tauri 菜单略有差异。
- 引擎默认随机启动（KuroCat 启动即拉起）；不需要股票功能可在菜单里「停止股票引擎」。
- 股票引擎目前只有 macOS 宿主；Windows 仍用 `purocat_ths_signal/pet.py + kurocat_custom`，两者数据目录不互通。
- 表情映射复用现有 CatPhysics 状态（开心/好奇/晃晕/瞌睡/生气等），「打喷嚏」「爱心」暂以弹跳/笑眼近似。
