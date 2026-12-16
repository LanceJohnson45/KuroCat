# KuroCat 产品更新进度、Bug 追踪与开发铁律文档

> **所有 AI Agent 与开发者在修改代码、回退提交或发版前，必须先完整阅读本文档！**  
> 每次完成功能改动、Bug 修复或版本发布后，必须同步更新本文档对应条目。

最后更新：2026-12-16（当前最新线上版本：`v1.8.3`）

---

## 一、不可违背的产品铁律（修改 / 回退前必查红线）

> 以下条目均为用户明确确认过的核心体验规范。**任何后续重构或 `revert` 操作都绝不允许破坏或顺手回退以下任何一条！**

1. **【红线 · 视觉】被拎起时的前臂必须和坐着时的前臂保持完全一致的外观与配色**
   - 拖拽拎起状态下的前臂（`drawDragLimb` 非背侧前臂）必须严格复刻坐姿（`drawIdleFrontLeg`）的绘制顺序与材质逻辑：
     1. 肩部从透明平滑渐隐（`0.04 → 0.32`）过渡到 `palette.legs`（或胸毛底色规则一致）；
     2. 完整映射叠加皮肤自定义 `leftArm` / `rightArm` 区域与花纹（如三色柯基 `mori-corgi-sanse` 的黑段/白爪袖）；
     3. 再绘制 `palette.paws` 爪套与爪缝线条。
   - **三端（macOS / Windows / Linux）及网页工坊必须保持一致**，绝不允许出现“坐着白转黑转白、拎起来变成黑转棕”之类的割裂。
   - **回退拖拽姿态时，绝不允许把前臂配色统一修复一起回退丢掉！**

2. **【红线 · 交互】拖拽拎起姿态与交互规范**
   - **默认姿态**：保持经典**正面拎起长猫**样式（`v1.5.2` 形态，携带键盘与鼠标/数位板），不要擅自改成 3/4 侧身拱背或出现双下巴、后颈峰遮挡耳朵。
   - **原位跟手拖拽**：按住哪儿就从哪儿原位拖动窗口，**不要**每次拖拽都强制把小猫窗口跳/滑到后颈对齐光标。
   - **听歌保留耳机**：听歌触发 2.5D 耳机与飘动音符时，拖拽期间必须继续绘制 `drawMusicHeadphones`（锚定至 `headCenter` 随摆动自然贴合），不可消失。

3. **【红线 · 性能】喷枪（Airbrush）等笔刷渲染性能不可回退**
   - 喷枪笔画会沿路径密集盖章（`stepDist = max(1.4, radius * 0.34)`），严禁每帧逐点实时计算径向渐变或每帧缓存全未命中：
     - macOS：必须使用按颜色缓存的 64×64 预烘焙 `CGImage` 印章；
     - Linux：必须使用按颜色缓存的 64×64 `cairo_surface_t*` 印章；
     - Windows：使用缓存的 64×64 PARGB 印章 + `InterpolationModeBilinear`（禁止软光栅 `HighQualityBilinear`）。

4. **【红线 · 跨端一致性】四端坐标源与发版顺序**
   - `shared/rig.json` 是头部与身体坐标换算参数的唯一来源；改参数必须先改 `shared/rig.json` → 跑 `python3 scripts/gen-rig.py` → 跑 `bash scripts/check-rig.sh`。
   - 任何核心修复与交互改动必须同步覆盖 **macOS (`Sources/`)、Windows (`windows/src/`)、Linux (`linux/src/`)** 三端；修改版本号必须同步更新 6 处：`Resources/Info.plist`、`Sources/AppDelegate.swift`、`windows/resource.rc`、`windows/app.manifest`、`windows/src/main.cpp`、`linux/src/main.cpp`。
   - 若皮肤格式或上限升级（如 `formatVersion 2`、`minAppVersion`），必须**先发布桌宠新版本，再上线皮肤工坊**。

5. **【红线 · 安全】自动更新必须校验后才能安装**
   - 唯一可信摘要来源是官方 GitHub Release（`chanke17/KuroCat`）：优先使用 `/repos/chanke17/KuroCat/releases/latest` 为每个资源返回的 `"digest": "sha256:<hex>"`；当 GitHub API 限流、请求失败或缺失摘要时，可回退读取固定官方仓库同 tag 下的 `SHA256SUMS.txt`（由发布工作流生成，无独立签名），**绝不信任镜像返回的摘要**。
   - 安装包优先从 `kurocat.cc` 国内镜像下载，失败或校验不通过时自动回退 GitHub；**只有 SHA-256 与上述官方可信摘要一致时才允许安装**；下载地址由常量 + 校验过的版本号拼出，**绝不使用 JSON 里返回的 URL**。
   - 若 GitHub API 与官方 `SHA256SUMS.txt` 均无法取得可信摘要，镜像 `https://kurocat.cc/download/download-manifest.json` 只能「提示有新版」，点击更新只打开下载页，**绝不安装未校验的文件**（旧客户端首次遇 API 限流升级仍需等待 API 恢复或手动安装，不承诺永不限流）。
   - macOS 额外校验解压出的 `KuroCat.app` 代码签名（正式签名版需与当前 App 的 designated requirement 一致）；**禁止再用 `osascript … with administrator privileges` 提权替换**，目录不可写时改为打开下载页。
   - 共享实现：`shared/UpdateVerify.hpp`（Windows / Linux），测试：`tests/update-verify/update_verify_test.cpp`。

6. **【红线 · 提交前校验】**
   - macOS 本地/CI 提交前必须通过：`bash scripts/check-rig.sh`、`bash scripts/check-skins.sh`、`bash scripts/check-eye-closure.sh`、`tests/skin-format/parse_test.cpp`、`tests/update-verify/update_verify_test.cpp`、`./build.sh`（需要 `cmake`）；改动耳机/音乐检测时另需 `scripts/gen-music-players.py --check` 与 `tests/music-players/music_players_test.cpp`。
   - 皮肤工坊提交前必须通过：`node scripts/validate-community.mjs`。

---

## 二、明确待修 Bug 与待办进度（Backlog）

| 优先级 | 状态 | 问题描述与明确要求 | 涉及端 | 备注 |
|---|---|---|---|---|
| **P1** | 🟢 已完成（本 fork 定制） | **macOS 接入同花顺指标股票功能（来自 `purocat_ths_signal`）**：新增 `stocks/` 无界面 Python 引擎（`stockd.py`，复用 monitor/rules/indicators/portfolio/AI/WebUI，去掉 PyQt5 与 Windows 依赖）与独立面板页 `stocks.html` + `base.css`；原生 Swift 新增 `StockBridge.swift`（`127.0.0.1:27420` 的 `/health`、`/agent/event`，拒绝浏览器 Origin）、`StockEngine.swift`（定位 Python/独立 helper、拉起并随父进程退出回收、健康轮询、LaunchAgent 开机自启）、`StockPanel.swift`（WKWebView 窗口加载 `127.0.0.1:27521/stocks.html`）；`OverlayWindow`/`CatPhysics` 支持猫头上方最多 4 条着色气泡（`contentTopInset` 扩到 160 防裁切）与引擎表情动作；AppDelegate 菜单新增「股票 📈」子菜单与数据目录入口；`webui.py` 允许同源只读 GET 与独立面板页来源，`notify.py` 增加 macOS 通知/提示音分支；新增 `STOCKS.md`、`scripts/build-stocks-helper.sh`、`scripts/sync-stocks-engine.sh` 与 fork 版测试（411 项中 409 通过，2 项 `test_remind` 时间相关用例为上游 macOS 基线已有失败）。 | macOS | 详见 [STOCKS.md](../STOCKS.md) |
| **P2** | 🟢 已上线（GitHub Pages 与北京源站同步部署） | **官网首页顶部「Stop Asian Hate · 记住梁杰财（Jackie Liang）」飞机拖横幅公告与行动指南弹窗**：在 `scripts/homepage/` 模板、双语配置与 `homepage/site.css` / `site.js` 中新增顶部 38px（移动端 36px）矢量飞机牵引横幅循环条（支持悬停暂停高亮、`prefers-reduced-motion` 居中静止展示、当前会话收起且不遮挡导航栏与 Live Web Pet），点击后弹出庄重易读的事迹与「你可以做的事」可执行行动清单弹窗（标题栏内置「中文 / EN」即时切换，置顶 `asianlivesmatter.news` 实时追踪站、Change.org 联署、纽约州司法行为委员会投诉、官方 GoFundMe 筹款及防骗提醒，中英文 `/en/` 同步生成并已通过无头浏览器多端零报错验收）。 | 官网（中/英） | 已合并至 `main` 并原子部署至 `kurocat.cc` 北京源站 |
| **P1** | 🟢 已发布（v1.8.0，待三端实机复测） | **桌面端插件市场适配（`.kuroplugin` v1 协议 + 三端运行时 + 极简入口）**：对齐 `KuroCat-Workshop` 插件市场 `.kuroplugin` v1 规范，在零新增外部重型依赖（不引入 WebView2 / webkit2gtk，保持 Debian 10 GCC 8、MinGW/MSVC 与 macOS Universal CI 一次编译通过）前提下三端同步落地：① 跨端解析、白名单权限治理与插件库：`shared/PluginSpec.hpp` + `shared/PluginLibrary.hpp`（Windows/Linux）与 `Sources/PluginSpec.swift` + `Sources/PluginManager.swift`（macOS），统一校验 `format="kuroplugin"`、`formatVersion=1`、权限白名单、静态安全检查（含远程 ES Module `import` 拦截与区分大小写的 JS API 匹配，不误杀正文 `Fetch`）、256 KB 入口上限与配置归一化，以 locale 无关格式持久化于 `<appDataDir>/plugins/` + `plugins-state.json`（并记录真实源文件名以可靠卸载手动拷入文件）；② 三端受控视觉姿态协议：`Sources/CatRenderer.swift`、`windows/src/CatRenderer.hpp`、`linux/src/CatRenderer.hpp` 与三端 `CatPhysics` 增量补齐统一 2 前臂双爪捂眼 / 害羞偷瞄（绝不出现 4 只手）、悬停半透淡出 `pluginOpacity`（独立 `hitTestPluginHoverZone` 严格区分猫身与键鼠区）与情绪反馈 `pluginMood`（未装插件时 100% 保持原版像素无变化）；③ macOS 完整沙箱 `WKWebView` 宿主机（`Sources/PluginHost.swift`）：系统自带 `WebKit`、非持久存储、严格 CSP、导航拦截与完整 `KuroPlugin` SDK v1.1 双向协议（含对齐的 `skinSwap` 字段、flipped 坐标系角落定位与 `pageZoom` 自适应、同名插件升级热重载、番茄钟正序圈次、模态弹窗让位、Toast 穿透与 `applicationWillTerminate` 销毁、60 FPS 动画驱动）+ 桌面专属 `appFocus` 事件，原生运行全部 7 款官方插件及第三方合规 HTML 插件；④ Windows / Linux 轻量原生插件运行时（`shared/PluginRuntime.hpp` + `windows/src/PluginOverlay.hpp` + `linux/src/PluginOverlay.hpp`）：原生加速全部 7 款官方插件，基于 `overlayVisualSignature()` 消除静态徽章空闲重绘、安全 UTF-8 截断、停用重置 `lastAppName_`、X11 `actualFormat == 32` 校验及 Linux 穿透模式保留番茄钟点击区；⑤ 三端三语（中/英/俄）极简「插件」右键/托盘子菜单、可滚动 flipped 插件管理列表、文件选择与拖拽导入 `.kuroplugin`、打开插件目录与跳转 `https://workshop.kurocat.cc/#plugins`；⑥ 新增 `tests/plugin-format/plugin_test.cpp`（含 `ru_RU.UTF-8` 逗号小数 locale 回归、ES `import`/大写 `Fetch`、空闲签名稳定性、UTF-8 截断与自定义文件名卸载回归）并接入 CI。 | macOS / Windows / Linux | PR [#139](https://github.com/chanke17/KuroCat/pull/139)；零插件时零 `WKWebView`/零叠加开销 |
| **P1** | 🟢 已发布（v1.8.0，待三端实机复测） | **新版视觉升级 — Windows/Linux 键盘圆角与三端可选描边色**：① 将 Windows（`windows/src/CatRenderer.hpp`）与 Linux（`linux/src/CatRenderer.hpp`）`drawKeyboard` 此前使用的直角四边形路径（`addQuadPoly` / `drawQuadPath`）升级为与 macOS `roundedQuadPath` 半径比例一致的抗锯齿圆角四边形（`addRoundedQuadPath` / `drawRoundedQuadPath`：阴影 `6.0`、底座 `5.5`、面板与跑马灯裁剪 `5.0`、键帽裙边 `1.6`、键帽顶面 `1.2`），兼顾全部内置配色、`.kurokb` 自定义皮肤、倾斜/水平摆放与缩放；② 三端保留原有 `whiteOutline` 布尔开关（100% 向后兼容）并新增 `outlineColor` 配置键（严格校验 `#RRGGBB`，缺省或异常回退 `#FFFFFF`，共享头文件 `shared/OutlineColor.hpp` 与 Swift `OutlineColor`），全链路覆盖坐姿/打字/尾巴/耳朵/四肢/手柄/拎起拖拽/小豆泥外描边并保持经典黑猫坐姿内部腿缝白线独立；③ 三端「外观」设置行内极简集成 5 枚高频对比色点（`#FFFFFF`、`#1F2328`、`#6B4F3B`、`#9CA3AF`、`#E6A23C`）与原生自定义颜色选择器（macOS `NSColorWell`、Windows 按需加载 `comdlg32.dll` `ChooseColorW`、Linux `GtkColorButton`），支持中/英/俄三语文案并补齐 `tests/outline-color/outline_color_test.cpp` 与 `tests/skins/main.swift` 渲染像素回归。 | macOS / Windows / Linux | PR [#138](https://github.com/chanke17/KuroCat/pull/138)；待三端实机复测 |
| **P1** | 🟢 已发布（v1.8.0，待三端实机复测） | **自定义黑猫皮肤抬头和打字时脖子、手臂等连接处出现白色空白色块（#125）**：根因由四处叠加导致：① `drawLimb` 叠加 `partTextures` 时将逆时针 `limbPath` 与顺时针 `pawRect` 合并为单条路径裁剪（macOS 非零环绕抵消、Windows GDI+ `FillModeAlternate` 奇偶抵消），在手腕/爪尖交界处挖出白色半月洞（macOS 改为嵌套 `.destinationIn` 透明层、Windows 改为 `Region::Union`，与 Linux Cairo 一致）；② macOS `drawSmoothPawOverlay` 缺少 `.drawsBeforeStartLocation`，导致任意 `paws != legs` 皮肤打字时透明层内白色蒙版在肩帽 `t < 0` 处未被擦除、直接漏出纯白半圆；③ 三端非重点色 `drawLimb` 对肩帽 `t < 0` 实心填充 `legs` 或 `belly`（`marks`/`regions` 夹取 `t ∈ [0,1]`、`partTextures` 坐姿起笔于 `x=0`、素胚白 `belly=#FFFFFF` 残留均会露出白肩块），统一改为与坐姿/拎起一致的透明肩部渐显（`0.0 → 0.16`/`0.22`）；④ `drawUnifiedSilhouette` 中自定义皮肤 `jawBodyPath`/`jawHeadPath` 互补裁剪产生抗锯齿白缝，且中性姿态下绘制的 `body` 贴图/矢量花纹停在中性下颌线、抬头（`pitch < 0`）上移 12–16 单位后露出底色 `palette.body`，现三端统一对自定义皮肤 `jawBodyPath` 上移 `1.5` 单位消除接缝，并在 `shared/PartTextureWarp.hpp` 与 `Sources/CatPhysics.swift` 为 `body` 贴图/烘焙画布增加沿中性下颌线的逐列向上 `DST_OVER` 外延（以及全头涂色 `head` 贴图外缘径向外延，稀疏贴花自动跳过）。已补齐 `tests/skins/main.swift` 与 `tests/skin-format/parse_test.cpp` 回归断言。 | macOS / Windows / Linux | Issue [#125](https://github.com/chanke17/KuroCat/issues/125) / PR [#136](https://github.com/chanke17/KuroCat/pull/136)；网页端 `KuroCat-Workshop/renderer.js` 存在同类 `drawLimb` 裁剪环绕与肩帽/下颌接缝隐患，待工坊侧同步 |
| **P1** | 🟢 已发布（v1.8.0，待多屏实机复测） | **Windows 跨屏拖动时猫窗停止跟手（PR #123 审查加固）**：将 `WM_CANCELMODE` 与 `WM_CAPTURECHANGED` 拆分，仅在 `WM_CAPTURECHANGED` 收到 `lParam == nullptr`、窗口可见/未失活、前台窗口未切换且按 `SM_SWAPBUTTON` 映射后的物理拖动键仍按下时，通过延迟消息 `WM_RECOVER_DRAG_CAPTURE` 在窗口过程外重新 `SetCapture`（带 0.5 秒 4 次防循环上限与 `GetCapture() == hwnd` 校验并同步光标坐标）；`WM_CANCELMODE`、`WM_ACTIVATE(WA_INACTIVE)`、`WM_KILLFOCUS`、`WM_SHOWWINDOW(FALSE)`、锁屏及另一窗口接管捕获时一律立即结束拖拽/旋转/缩放并保存位置，并在 `tickAndRender` 增加失捕兜底、在 `WM_DPICHANGED` 透传目标 DPI 与重入保护。 | Windows | PR [#123](https://github.com/chanke17/KuroCat/pull/123) / [#135](https://github.com/chanke17/KuroCat/pull/135) |
| **P1** | 🟢 已发布（v1.8.0，待 Wayland 实机复测） | **Linux/Wayland evdev 权限规则与状态提示缺陷（#124）**：新增唯一来源 udev 最小授权规则 `linux/99-kurocat-input-uaccess.rules`（仅 `TAG+="uaccess"`，不写 `MODE="0666"`、不 `chown`、不引入 setuid）；`linux/build_deb.sh` 将其打入 `/usr/lib/udev/rules.d/`（`0644`），`DEBIAN/control` 追加 `udev \| systemd` 依赖并新增 `0755` `DEBIAN/postinst` / `DEBIAN/postrm` 安全重载 udev；`linux/install.sh` 默认保持零密码并在末尾打印三语说明，新增 opt-in `--with-input-access`（仅在 root 或 `sudo -n true` 可用时写入 `/etc/udev/rules.d/` 并重载，失败不阻塞安装）；`linux/uninstall.sh` 安全清理 `/etc/udev/rules.d/` 规则且不触碰包管理器目录；`InputEngine.hpp` 修复 `runEvdevLoop()` 对 `open()` 失败静默忽略的问题（记录失败计数与 `errno`、可唤醒等待、`reopenEvdev()` 免重启重连），修正 `statusText()` 在 Wayland 缺 evdev 权限时不再误报「全局原始监听中」；`CatPhysics.hpp` 与 `main.cpp` 新增 `~/.config/kurocat/permissions.ini` 去重持久化与无提权按钮的一次性提示/重试检测入口，并同步更新 `.github/workflows/build.yml`、三语 README 与安装说明。 | Linux | Issue [#124](https://github.com/chanke17/KuroCat/issues/124) / PR [#134](https://github.com/chanke17/KuroCat/pull/134)；Debian 10 amd64/arm64 CI 编译打包已通过，Wayland 实机 ACL 生效待目标环境验证 |
| **P1** | 🟢 已发布（v1.8.0，待 Chrome 关标签实机复测） | **macOS 停止播放后猫一直戴着耳机，系统 Now Playing 已清空（#130）**：根因有两层：① v1.7.3 在 `NowPlayingMonitor` 中用 `FileHandle.read(upToCount: 65536)` 替代 `availableData`，该函数会循环阻塞直到读满 64 KB 或 EOF，导致短停播 JSON 帧被卡住无法及时消费；② `stream` 子进程存活但漏掉停播通知或管道 EOF/读错误未退出时，缓存的 `playing` 不会清零。现改为在 `readabilityHandler` 内以非阻塞单次 POSIX `Darwin.read` 消费流数据（不抛 ObjC 异常且不阻塞短行）；播放态下每 4 秒发起单实例、带有限超时的 `get --no-artwork --allow-missing-title` 权威快照收敛陈旧状态（正确区分 `get` 直接对象/`null` 与 `stream` 的 `payload` 包装）；补齐管道 EOF/读错误即时清零、异常子进程清理、退避重启与全链路 `generation` 代际隔离，并在 PR #140 以 `terminationHandler` + 信号量替代快照读取线程中的 `Process.waitUntilExit()` 消除 macOS Foundation 在后台 GCD 线程的偶发卡滞；新增 `scripts/check-now-playing.sh`（`tests/now-playing/main.swift`）接入 CI。 | macOS | Issue [#130](https://github.com/chanke17/KuroCat/issues/130) / PR [#132](https://github.com/chanke17/KuroCat/pull/132) / PR [#140](https://github.com/chanke17/KuroCat/pull/140)；不新增设置项，保留白名单兜底与 1.8 秒防抖 |
| **P1** | 🟢 已合并至 main 并同步至 v1.8.0（随发版同步北京源站，GSC 抓取待观察） | **官网升级：接入插件市场、自建国内下载页替代 WorkBuddy 与主仓 README 同步**：在已合入的北京源站基线与移动端响应式修复之上，完成 v2 官网升级并同步至 `v1.8.0`：① 中英文首页（`/`、`/en/`）顶部导航、皮肤墙行动区、新增 6 卡片模块化「插件市场」展示区（`#plugins`，阐明本体轻盈 + 番茄钟/密码捂眼/悬停半透/连击特效/大小写指示按需安装 + 网页端拖拽实时试玩）、FAQ 与页脚全面接入 `https://workshop.kurocat.cc/#plugins`；② 彻底清除 `homepage/` 与三语 README 中全部旧 WorkBuddy 链接，新建暖米色风格自建国内高速下载中心（`/download/`、`/en/download/` 与 `homepage/download/download-manifest.json`），支持操作系统与 ARM64 自动识别高亮、北京源站直连（`/downloads/v1.8.0/<file>`）+ GitHub Releases 备用源、SHA-256 一键复制校验与各平台安装说明；③ 更新 Nginx 配置模板（`root /srv/kurocat-site;` 隔离映射 `/downloads/` 与 `/srv/kurocat-site/current`、防目录遍历、`Content-Disposition: attachment` 与 `download-manifest.json` 短缓存），新增 SHA-256 严格校验的一键同步脚本 `scripts/sync-domestic-downloads.sh`，同步更新 `sitemap.xml`、`llms.txt`、`llms-full.txt`、`obs-guide`、`404.html`、三语 README 及 `docs/domestic-origin-deploy.md`。 | 官网 / 部署 / 文档 | PR [#137](https://github.com/chanke17/KuroCat/pull/137) 已合入；见 [domestic-origin-deploy.md](domestic-origin-deploy.md) |
| **P0** | 🟢 已纳入 v1.7.2 | **Linux/Wayland 全屏检测崩溃（#111）**：`isOtherWindowFullscreen()` 两次 `XGetWindowProperty` 调用加上 `gdk_x11_display_error_trap_push/pop` 并释放失败时的属性缓存，避免 XWayland 瞬态窗口触发 `BadWindow` SIGTRAP。 | Linux | 待原环境复测 |
| **P1** | 🟢 已纳入 v1.7.2 | **Wayland 桌面光标冻结与 Windows 布局重键（#110 / #112）**：Linux `XQueryPointer` 无子窗口（`child == 0`）时仍采纳变化的根坐标；Windows `pollAsyncFallback` 按前台线程 `HKL` 解析主键区 VK，避免 Colemak 等自定义布局出现重复键与持键提前释放。 | Linux / Windows | 已添加键盘回归，待原环境复测 |
| **P1** | 🟢 已纳入 v1.7.2（待实机复测） | **跨不同 DPI 外接显示器拖拽时窗口弹回原屏（#94 / #97）**：Windows 拖拽跨越不同 DPI 显示器时，`WM_DPICHANGED` 不再调用 `applyWindowScaleAndPosition` 读取尚未保存的旧 `settings.posX/posY`；仅在 `obsCaptureMode == 2`（原生边框绿幕窗口）下按当前画布位置重算外框。 | Windows | PR [#104](https://github.com/chanke17/KuroCat/pull/104) |
| **P2** | 🟡 已纳入 v1.7.2（待实机验证） | **密码框闭眼**：系统识别出密码框获得焦点时闭眼，并暂停按键动画、键帽提示、按键音效与今日击键/KPM 统计。 | macOS / Windows / Linux | PR [#107](https://github.com/chanke17/KuroCat/pull/107)；使用 Secure Event Input / 辅助功能、UI Automation 或 AT-SPI 焦点元数据（Linux 增加取消令牌与旧版注册签名回退）。 |
| **P1** | 🟢 已纳入 v1.7.2（Windows / Linux 待实机验证） | **打开 GarageBand / Logic 即戴耳机；v1.7.1 起浏览器播放不再戴耳机**：根因是「输出流已打开」≠「正在播放」（DAW 空闲也常开音频引擎），v1.7.1 又用白名单把浏览器排除。现三端统一改为以系统「正在播放」为主信号：macOS 读取 Now Playing（内置 `third_party/mediaremote-adapter`，补充子进程生命周期管理）、Windows 读取 SMTC 并要求会话峰值 > 0、Linux 接受任意 MPRIS `Playing` 播放器；白名单（含汽水音乐 `com.soda.music`）降为兜底并收敛到 `shared/music-players.json` 单一来源。 | macOS / Windows / Linux | PR [#95](https://github.com/chanke17/KuroCat/pull/95) + PR [#106](https://github.com/chanke17/KuroCat/pull/106)；设计见 [music-detection-design.md](music-detection-design.md)；后续：DAW 前台时的「作曲」状态（新功能，未开始） |
| **P2** | ✅ **已完成** | **README 与官网赞赏入口**：三语 README 加入赞赏码，官网中英文导航复用赞赏弹窗，图片宽度 260px。 | 文档 / 官网 | 使用作者提供的微信赞赏码 |
| **P2** | 🗑️ 已于 v1.7.3 移除 | **拖到屏幕外沿扒住边缘只露眼睛**：原 PR #103 已因 v1.7.2 线上贴边卡死与 Windows 闪退反馈在 v1.7.3 全端移除（仅保留其 `windows/build.bat` MinGW 编译修复，并在三端新增 v1.7.2 越界坐标一次性复位）。 | macOS / Windows / Linux | 原 PR [#103](https://github.com/chanke17/KuroCat/pull/103)，跟踪问题 [#115](https://github.com/chanke17/KuroCat/issues/115) |
| **P1** | 🟢 已纳入 v1.7.0（待 Windows 实机复测） | **Windows 单次按键重复键帽（#75）**：按设备和来源隔离持键，关联跨源手势，释放后 Async 防重触发，清理拔除设备。 | Windows | PR [#88](https://github.com/chanke17/KuroCat/pull/88)；macOS C++17 回归、项目检查及构建、MinGW 编译通过；Windows 11 26H2 实机验证待完成 |
| **P0** | ✅ **已发布（v1.7.0）** | **macOS 使用键盘改键工具（如 Karabiner-Elements）时运行 1–2 小时后卡死**：部分键盘被独占导致 `IOHIDManagerOpen` 报错，`tryStartHID()` 每 1.5 秒新建管理器并泄漏内核 HID 连接。现复用同一个管理器，仅权限被拒视为失败。 | macOS | PR [#87](https://github.com/chanke17/KuroCat/pull/87)；Windows / Linux 无同类问题 |
| **P1** | 🟡 已纳入 v1.7.0（待 Windows 原环境复测） | **B站直播姬能选窗口但捕获空白**：Windows 绿幕改为全新普通 HWND（APPWINDOW、固定标题栏/边框），进入/退出重建并重绑输入、会话通知和定时器；客户区独立定尺，使用不透明绿幕 DIB + WM_PAINT/WM_PRINT，禁用穿透、全屏自动隐藏与 1px 移屏。 | Windows | 已通过 MinGW 交叉编译与指定源码自检；尚未在直播姬 / OBS / 抖音实机验收 |
| **P0** | ✅ **已发布（v1.6.0）** | **被拎起的手臂与坐下的手臂状态/颜色不一致（回归）**：已在 macOS / Windows / Linux 三端 `drawDragLimb` 恢复与坐姿 `drawIdleFrontLeg` 完全一致的肩部透明渐隐（`0.04→0.32`）+ `legs` + `leftArm`/`rightArm` 自定义花纹 + `paws` 爪套（`0.74→0.85`）；同时按用户要求取消了强制把窗口滑到后颈对齐光标的行为，恢复原位跟手拖拽。 | macOS / Windows / Linux | 已通过测试并渲染三色柯基坐姿 vs 拎起对比图验证 |
| **P1** | 🟡 跟进中 | **社区旧版头壳（`skull`）皮肤原文件迁移**：社区皮肤 `Dora`、`手绘侏儒兔` 仍使用 `skull` 部位（工坊打开会弹一键迁移提示，原文件暂未改，待与作者沟通）。 | KuroCat-Workshop | 见 `KuroCat-皮肤工坊修复交接.md` |
| **P1** | 🟡 长期规划 | **网页专属造型同步到桌宠端**：社区皮肤「大喵」「奶咪」使用的造型目前仅网页工坊支持，导入桌宠会退化为普通小猫（工坊已加 ⚠ 提示）。 | 三端渲染器 | 后续版本按需补齐 |
| **P0** | ✅ **已纳入 v1.6.2** | **自动更新无完整性校验**：三端此前从 `kurocat-download.app.workbuddy.host` 下载 `version.json` 与安装包，没有任何签名/哈希校验，下载地址也来自 JSON；macOS 还可通过 `osascript … with administrator privileges` 提权。镜像被攻破即可向所有点「立即更新」的用户推送任意程序（并继承输入监控权限）。现改为以 GitHub Release 的 SHA-256 为准校验后再安装，见红线第 5 条。 | macOS / Windows / Linux | 已合并至 `main`（[#64](https://github.com/chanke17/KuroCat/pull/64)） |
| **P1** | ✅ **已纳入 v1.6.2** | **完整多语言 + 俄语**：英文界面此前仍有大量中文（macOS 全部更新弹窗、`showInfoAlert`「好」、Linux GTK 对话框、换装间、皮肤导入/删除提示等）。现三端所有界面文案改为 简体中文 / English / Русский 三语，设置里可选；皮肤解析错误、Linux 安装脚本、`.desktop`、macOS 权限说明也已本地化。README 默认改为英文（`README.zh-CN.md`、`README.ru.md`），皮肤格式文档新增英文/俄文版。 | macOS / Windows / Linux / 文档 | 已合并至 `main`（[#65](https://github.com/chanke17/KuroCat/pull/65) / [#68](https://github.com/chanke17/KuroCat/pull/68)） |
| **P1** | ✅ **已纳入 v1.6.2** | **混合分辨率双屏切换焦点时桌宠消失**。全屏判断改为按前台窗口实际所在的屏幕比较。 | macOS | [#51](https://github.com/chanke17/KuroCat/issues/51) / [#53](https://github.com/chanke17/KuroCat/pull/53) |
| **P1** | 🟡 已发布签名政策，申请 SignPath Foundation 中 | **Windows 发布物签名与安全产品拦截**。CI 已接入 SignPath；[代码签名政策](CODE_SIGNING_POLICY.md) 已上线（README 三语与官网页脚均有链接），待 SignPath Foundation 审核通过后配置 `SIGNPATH_*` 凭据。之后每次发版的 Release 说明也需带上「Code signing policy」链接。Defender 隔离待 Microsoft 分析。 | Windows | [#41](https://github.com/chanke17/KuroCat/issues/41) / [#25](https://github.com/chanke17/KuroCat/issues/25) |
| **P1** | 🟡 已补恢复逻辑，待原环境复测 | **云桌面按键与自启 UAC**。登录自启使用普通权限，补齐虚拟 Delete 键映射，普通键只走回退通道时重新注册原始输入和键盘钩子。 | Windows | [#57](https://github.com/chanke17/KuroCat/issues/57) / [#67](https://github.com/chanke17/KuroCat/pull/67)，纳入 v1.6.2 |
| **P1** | 🟡 已调整检测，待原环境复测 | **实际全屏后桌宠仍然显示**。检查覆盖所在屏幕的可见窗口，包括高于普通层级的全屏窗口。 | macOS | [#59](https://github.com/chanke17/KuroCat/issues/59)，纳入 v1.6.2 |
| **P1** | ✅ **已发布（v1.7.0）** | **Linux X11 高 DPI 下视线与抚摸区域偏移**。XInput2 光标使用根窗口像素，比较前将 GTK 窗口几何换算到同一坐标系。 | Linux | PR [#74](https://github.com/chanke17/KuroCat/pull/74)；GTK 回退与 Wayland 坐标路径沿用现有逻辑 |
| **P1** | 🟡 已加鼠标位置回退，待原环境复测 | **Wayland 原生窗口中的光标无法驱动视线跟随**。XWayland 坐标停更时以现有 evdev 鼠标位移估算，收到实际坐标后重新对齐。 | Linux | [#39](https://github.com/chanke17/KuroCat/issues/39) / [#67](https://github.com/chanke17/KuroCat/pull/67)，纳入 v1.6.2 |
| **P2** | ✅ **已纳入 v1.6.2** | **无键鼠输入时听歌动画掉帧**。Windows 和 Linux 播放音乐时至少按约 30 FPS 调度，macOS 已随 v1.6.1 修复。 | Windows / Linux | [#52](https://github.com/chanke17/KuroCat/issues/52) / [#67](https://github.com/chanke17/KuroCat/pull/67) |
| **P2** | ✅ **已纳入 v1.6.2** | **身体倾斜时缓存花纹方向不一致**。Linux 缓存中立姿态下的花纹，绘制时套用身体变换，与 macOS 和 Windows 的动态花纹行为一致。 | Linux | [#56](https://github.com/chanke17/KuroCat/issues/56) / [#67](https://github.com/chanke17/KuroCat/pull/67) |
| **P2** | ⚪ 按设计保留 | **耳机杯位置与猫耳不匹配**：耳机位置为整体美观有意调整，不严格扣在猫耳上，不修复（issue 已关闭）。 | 三端渲染器 | [#60](https://github.com/chanke17/KuroCat/issues/60) |
| **P2** | ✅ **已纳入 v1.6.2** | **经典小黑猫手柄模式**：长尾绕三圈悬住面朝小猫的手柄，单键和双键实时抬爪并显示气泡。支持 Xbox、PlayStation、Nintendo Switch 首次选择和设置切换。 | macOS / Windows / Linux | [手柄设计](gamepad-mode-design.md) |
| **P2** | ✅ **已纳入 v1.6.2** | **始终保持狩猎姿态**：设置开启后保持捕猎圆眼和低伏姿势，暂停自动睡眠和摇鼠眩晕。 | macOS / Windows / Linux | [#70](https://github.com/chanke17/KuroCat/pull/70) |
| **P2** | ✅ **已纳入 v1.6.2** | **按键气泡随系统键盘布局**：气泡显示当前布局的基础字符，猫爪和键盘动画仍依据实体键位。 | macOS / Windows / Linux | [#71](https://github.com/chanke17/KuroCat/pull/71) |
| **P2** | 🟢 已纳入 v1.7.2 | **按键气泡和键帽的字形回退**：Shift 等符号和鼠标键的中文标签缺字时，使用系统已安装的其他字体绘制。手柄按键气泡和编辑模式的缩放提示同样回退。 | Linux | PR [#108](https://github.com/chanke17/KuroCat/pull/108)；通过 PangoCairo 回退字体并缓存排版 |
| **P2** | 🟢 已建机制 | **官网桌宠与工坊 `renderer.js` / `spec.js` 保持单源同步**：通过 `scripts/sync-web-renderer.sh` 与 `scripts/sync-web-spec.sh` 由 `check-rig.sh` 自动卡点。 | 官网 / 工坊 | CI 已强制校验 |
| **P1** | ✅ **已发布（v1.6.3）** | **渐变手臂/前腿抬手抓鼠标时出现明显水平分割线**：三端 `drawLimb` 此前会在自定义 `partGradients` 或 `paws != legs` 的手臂上直接叠加 `steps * 0.72` 硬边缘爪套（`colorpoint` 下 `drawLimb` 亦未优先使用 `partGradients`，且 Windows 渐变终点落在 `1.0` 而非 `0.78`）。现已在 macOS / Windows / Linux 统一改为平滑过渡爪套（`0.70 → 0.86` 透明渐显，与 `drawDragLimb` 一致），当 `paws == partGradients.to` 时跳过叠加，坐姿与抬手完全一致。 | macOS / Windows / Linux | 已通过 `dongfeng` 与 `curve-regions-demo` 坐姿/抬手渲染对比及全部回归校验 |
| **P1** | ✅ **已发布（v1.6.3）** | **手柄模式扩展到全部普通皮肤**：按渲染风格判定，支持呆猫、狸花猫和导入皮肤。手柄尾巴沿尾根至尾尖复用渐变、色块、尾尖色、花纹和 v2 尾巴贴图。小豆泥和大比格保持各自的键鼠姿态，连接手柄时隐藏键位提示。 | macOS / Windows / Linux | [手柄设计](gamepad-mode-design.md) |
| **P1** | ✅ **已发布（v1.6.3）** | **Windows 手柄布局提示被遮挡、空闲设备抢占输入**：首次布局提示置顶且初次展示不抢焦点。按实际输入在各 XInput 槽位与 Raw Input HID 之间切换，支持旧版 XInput DLL 和带尾部填充的 HID 报告。 | Windows | 待实体手柄复测 |
| **P1** | ✅ **已发布（v1.6.3）** | **比格瞳（`beagle`）多姿态对齐源 PSD 修正**：修正皮肤工坊、官网与三端桌宠的左右耳及睡姿耳/眼眶反转问题；常态头放大并拉宽眼距、左爪收于左耳后方消除截断感；睡姿补齐露出的白色后脚；拎起态头部保持不动、补齐双后脚且四肢/尾巴/耳朵围绕根部定点摆动，去除误画汗滴；生气态按 PSD 交替显示一点汗与两点汗。 | 皮肤工坊 / 官网 / macOS / Windows / Linux | 已更新图集、预览图与全部回归校验 |
| **P1** | ✅ **已发布（v1.6.3）** | **手柄尾巴外弧被右脸颊和右肩键截断**：尾根仍从臀后伸出，前后层在外弧悬空处共用同一条曲线，跨过脸颊和肩键的部分连同第一圈绘制在前景。 | macOS / Windows / Linux | [手柄设计](gamepad-mode-design.md) |
| **P2** | ✅ **已完成** | **收录社区鸿蒙 PC 移植版**：README（英 / 中 / 俄）「生态与工具」表格新增 [kurocatforharmonyos](https://github.com/544138272/kurocatforharmonyos) 入口，注明未上架官方市场、通过 DevEco Studio 安装及 Dock 图标限制。 | 文档 | [#66](https://github.com/chanke17/KuroCat/issues/66) |
| **P2** | ✅ **已发布（v1.7.0）** | **换肤过渡动画**：切换皮肤时新猫从左侧滑入、两猫顶头、旧猫从右侧滑出淡出（约 2 秒），设置可关闭（默认开启）。小豆泥、大比格及手柄姿态保持即时切换。时长与位移曲线由 `shared/SkinSwap.hpp` 统一供 Windows / Linux 使用，与 macOS 一致。 | macOS / Windows / Linux | [#76](https://github.com/chanke17/KuroCat/pull/76) |
| **P2** | ✅ **已发布（v1.7.0）** | **触控板模式（macOS）**：指针设备是触控板（MacBook 内置触控板或外接 Magic Trackpad）且没有独立鼠标时，桌上的小鼠标换成一块 Magic Trackpad 式的整面玻璃触控板，键盘不变；左爪跟随指针在玻璃上的位置，拎起时随键盘一起带走，点击和滚动不改变触控板外观。数位板连接时数位板优先。「设置 → 互动 → 触控板」可选自动检测、始终显示触控板或始终显示鼠标。 | macOS | PR [#86](https://github.com/chanke17/KuroCat/pull/86)，[触控板设计](trackpad-mode-design.md) |
| **P2** | ✅ **已发布（v1.7.0）** | **机械键盘立体键帽、机械轴音效与小猫呼噜声（白噪音）**：三端键盘改用 3D 机械键帽外观，内置实时合成红/茶/青轴敲击声与小猫呼噜声（默认「摸头与睡觉」触发，可选「常驻白噪音」，进入生气或眩晕时停止）。 | macOS / Windows / Linux | 代码实时合成（零额外音频依赖 / 资源体积） |
| **P2** | 🟢 已纳入 v1.7.2 | **Windows 设置窗口控件视觉统一**：开关、下拉框、滑块与文字标签统一为与窗口框架同风格的自绘外观（浅色 / 深色随系统），悬停缓入缓出、手形光标只在控件可点击处出现，重绘全部经离屏缓冲一步完成（切换页签不再闪烁）；交互上开关仅在本体上响应（标签文字等同空白处），点击空白处与收起下拉列表后焦点回到窗口、鼠标点击不留焦点框，下拉列表按内容定高（整行显示，超出 8 行出滚动条）；布局上各页签行距统一为 38 px、同一列的开关对齐于一条竖线，「换肤动画」独占一行，「键盘音效」「呼噜声」的下拉框与「手柄模式」左对齐，标题栏图标为托盘猫头，并修复列表滚动条覆盖、`maxRows` 缩放与滑块焦点框。 | Windows | PR [#101](https://github.com/chanke17/KuroCat/pull/101)；仅改动 `windows/src/main.cpp` |

---

## 三、历史版本更新与 Bug 修复全量记录

### `v1.8.3`（2026-12-16）

- **修复打字连击插件误触发摇鼠眩晕晕倒（#157 / PR #160，三端）**：
  - 新增共享头文件 `shared/HuntDizzy.hpp`（供 Windows / Linux `CatPhysics.hpp` 复用，macOS `Sources/CatPhysics.swift` 严格镜像一致逻辑），将真实鼠标高速晃动驱动的 `mouseHuntTarget` 与插件情绪（`pluginMood`：`Excited=0.68`、`Focused=0.28`）视觉加成彻底隔离；
  - `fastMouseDuration` 与 `dizzyTimer` 仅在真实 `mouseHuntTarget > 0.42` 时累积，彻底杜绝启用「打字冒星星（`typing-combo-fx`）」持续连击 10 秒后误触发眩晕晕倒（并抑制快打生气）的问题；同时保护 `moodHunt` 在眩晕、生气或困倦时主动让位；
  - 三端同步加固光标速度采样（`Sources/InputEngine.swift`、`windows/src/InputEngine.hpp`、`linux/src/InputEngine.hpp`），对单帧瞬移限幅至 `4500 px/s` 并统一 Windows/Linux 帧率无关衰减。
- **修复三端顶头换肤动画启动初始化、空闲提前停绘与旧猫瞳色快照问题（#151 / PR #160，三端）**：
  - 三端启动时初始化 `skinSwap` 基线状态，macOS `wakeToActive` 与 Linux 切肤前即刻同步 `skinSwap` 并刷新帧时间戳，消除首帧新猫原地闪跳；
  - macOS `RenderedPose` 纳入 `skinSwapMs` 且 `hasEffects` 纳入 `physics.isSkinSwapping`，解决 2 秒动画在空闲态结束时末尾干净落位帧被跳过的问题，同时为 macOS 淡出猫补齐 CoreGraphics 透明层合成消除透底重影；
  - 在 `SkinSwapState` / `skinswap::Tracker` 中快照保存 `fromEyeTheme` 与 `fromOverrideSkinIris`，确保旧猫滑出时保留自身瞳色；关闭换肤开关或切换至小豆泥/比格犬时立即取消动画，启动换肤时顺滑唤醒睡眠/眩晕姿态；补齐 `tests/plugin-format/plugin_test.cpp` 与 `tests/skins/main.swift` 回归测试。

### `v1.8.2`（2026-12-14）

- **端内更新彻底摆脱 `api.github.com` 403/429 限流（#153，三端 + 发布流水线）**：
  - 发布流水线（`.github/workflows/build.yml`）在打包后自动生成并校验涵盖全部 7 份官方构建产物的 `SHA256SUMS.txt` 并随 GitHub Release 一并上传；
  - 共享校验层（`shared/UpdateVerify.hpp`）与三端更新器（`Sources/AppDelegate.swift`、`windows/src/main.cpp`、`linux/src/main.cpp`）新增不限流 GitHub 官方回退通道：当 `api.github.com/repos/chanke17/KuroCat/releases/latest` 因 403/429 限流或异常失败时，自动向 `https://github.com/chanke17/KuroCat/releases/latest` 发起禁止跟随跳转的 HTTPS 请求解析 301/302 `Location` 标签，再拉取对应官方 `SHA256SUMS.txt`（64 KB 上限、严格格式与冲突拒绝）获取权威 SHA-256，依旧优先从 `kurocat.cc` 国内镜像下载并在哈希验签通过后原地升级（GitHub 全链路不可达时降级至 `kurocat.cc/download/download-manifest.json` 仅提示不自动安装），完整补齐 `tests/update-verify/update_verify_test.cpp`。
- **大小写不敏感卷插件覆盖升级防误删（#152，三端）**：在 `Sources/PluginManager.swift` 与 `shared/PluginLibrary.hpp` 新增跨平台底层文件同一性校验（macOS `fileResourceIdentifierKey` / inode、POSIX `(st_dev, st_ino)`、Windows `GetFileInformationByHandle`），在 APFS / NTFS 上覆盖升级仅大小写不同的 `.kuroplugin` 别名文件时先安全隔离至 `.casebak` 临时备份（写入失败可回滚）并在清理旧路径前强制校验非同一底层文件，彻底杜绝新写入插件被误删。
- **Linux X11 切窗去重与密码框焦点 AT-SPI 权威复核（#152，Linux）**：抽出纯 C++17 `shared/PasswordFocusState.hpp` 状态机，`linux/src/main.cpp` 精确读取 `_NET_ACTIVE_WINDOW` `Window` ID 并过滤同窗口重复/瞬态失败通知；`linux/src/PasswordFocus.hpp` 在真正切窗撞上 AT-SPI `GetRole` 在途或宽限期事件时，通过 AT-SPI `GetState` 权威复核 `ATSPI_STATE_FOCUSED`（并区分瞬态 IPC 失败与真实失焦，带有限重试），兼顾防漏判密码保护与切窗及时复位；同步扩充 `tests/plugin-format/plugin_test.cpp` 回归测试。

### `v1.8.1`（2026-12-14）

- **三端统一拖放安装 `.kuroplugin` 插件与接收光环（#148 / #147，三端）**：新增统一跨端资产拖放路由 `KuroDropRouter`（`shared/AssetDrop.hpp`、`Sources/AssetDrop.swift`），支持将 `.kuroplugin` / `.kuroplugin.json`（以及 `.kurocat`、`.kurokb`、预留 `.kuroacc`）直接拖到小猫身上安装：轻量文件头嗅探（≤ 4 KB）、单批 16 文件上限、512 KB 插件硬上限、原子覆盖升级自动保留/迁移用户配置（校验失败绝不破坏健康插件）、非阻塞单文件/批量合并提示与无依赖三端零空闲开销悬停接收光环（`DropHoverState` / `drawDropHoverOverlay`）；同步注册 macOS `Resources/Info.plist` `.kuroplugin` 文件类型与冷启动 `application(_:open:)` 队列，并放行 Windows 管理员权限下 UIPI 拖放消息（`WM_DROPFILES` / `WM_COPYDATA` / `0x0049`）与非提权 `IDropTarget`。新增 `tests/asset-drop/asset_drop_test.cpp` 并接入 CI。
- **全部 7 款官方插件深度打磨、原生番茄钟原位调时与全局防碰撞（#147 / #148，三端）**：
  - **番茄钟（`pomodoro-timer`）**：Windows / Linux 原生层新增原位极简调时抽屉（支持专注/休息切换、`-5m`/`+5m` 步进、`15/25/45/60m` 与 `5/10/15/30m` 快捷预设、专注→倒计时→正计时模式循环）与悬停滚轮直调（±1 分钟 / Shift ±5 分钟），修改配置即刻实时生效（含暂停态）并写入 `plugins-state.json` 持久化，同时保持静态空闲 0 FPS 重绘；macOS `pomoTimer` 空闲/暂停零唤醒并修复配置同步。
  - **其余 6 款官方插件**：统一对齐视觉与运行时加固——连击特效（`typing-combo-fx`，4 种粒子几何、≤64 粒子软上限、30/50 里程碑辉光及全端一致修饰键过滤）、Caps Lock 指示器（`caps-lock-indicator`，3 种视觉风格、默认静默与系统权威状态同步）、隐私捂眼（`paw-cover-privacy`，切窗/唤醒立即复位杜绝捂眼滞留、实色隐私护盾与双层波纹）、悬停半透（`hover-transparent`，低干扰右下角胶囊、编辑/拖拽/弹窗/OBS 隐藏自动清空）、换肤剧场（`skin-swap-theater`，深棕丝绒幕布 + 暖金内框、启动同步初始皮肤）、前台应用心情（`app-focus-mood`，严格权限门控 + 三端纯事件驱动且禁用时零开销、绝不读取窗口标题、右下角语义色点），并补齐全局角落防碰撞堆叠。
- **官网与文档同步（#143 / #144 / #145 / #146）**：端内更新镜像与隐私文档对齐 `kurocat.cc`、官网上线顶部「Stop Asian Hate · 记住梁杰财（Jackie Liang）」飞机拖横幅与双语行动指南弹窗，并补齐 OS 元数据 `.gitignore`。

### `v1.8.0`（2026-12-12）

- **桌面端 `.kuroplugin` v1 插件市场支持（#139，三端）**：在零新增外部重型依赖前提下三端同步落地 `.kuroplugin` v1 插件解析、白名单权限治理、静态安全检查与「插件」右键/托盘子菜单（支持导入、启用/停用、管理、打开目录及跳转 `workshop.kurocat.cc/#plugins`）；macOS 搭载沙箱 `WKWebView` 宿主机（支持全部 7 款官方插件及合规第三方插件），Windows / Linux 提供轻量原生运行时加速官方插件；三端增量补齐双爪捂眼/偷瞄、悬停半透与情绪姿态协议，未安装插件时零额外开销，新增 `tests/plugin-format/plugin_test.cpp` 接入 CI。
- **Windows / Linux 圆角键盘与三端可选外描边色（#138，三端）**：Windows 与 Linux 键盘阴影、底座、面板及键帽全面升级为与 macOS 一致的抗锯齿圆角四边形；三端保留 `whiteOutline` 向后兼容并新增 `outlineColor` 配置键（`#RRGGBB` 严格校验与 `#FFFFFF` 回退），在「设置 → 外观」集成 5 枚精选对比色点与原生系统颜色选择器，覆盖全姿态外描边（经典黑猫坐姿内部腿缝白线独立保留），新增 `tests/outline-color/outline_color_test.cpp` 与像素回归测试。
- **稳定性、渲染与平台修复**：
  - **自定义皮肤接缝修复（#125 / #136，三端）**：修复自定义皮肤抬头和打字时脖子、肩部、手腕连接处出现白色空白色块的问题（修复 `drawLimb` 贴图裁剪环绕抵消、补齐 macOS `drawSmoothPawOverlay` 起点延伸、统一三端肩帽透明渐显并增加 `jawBodyPath` 上移与 `body`/`head` 贴图边界外延）。
  - **Windows 跨屏拖动捕获加固（#123 / #135）**：拆分 `WM_CANCELMODE` 与 `WM_CAPTURECHANGED`，仅在安全条件下通过延迟消息 `WM_RECOVER_DRAG_CAPTURE` 恢复捕获（带防循环上限），失活/切窗/锁屏时立即收尾保存。
  - **macOS Now Playing 耳机滞留修复（#130 / #132 / #140）**：改用非阻塞单次 POSIX `Darwin.read` 消费 `stream` 输出、播放态每 4 秒权威快照收敛并补齐 EOF/异常清理与 `generation` 代际隔离，并在 #140 以 `terminationHandler` + 信号量替代快照读取线程中的 `Process.waitUntilExit()` 消除后台 GCD 线程偶发卡滞；新增 `scripts/check-now-playing.sh` 接入 CI。
  - **Linux / Wayland evdev 权限与状态可见性（#124 / #134）**：新增最小授权 `linux/99-kurocat-input-uaccess.rules` 并纳入 `.deb` 包与 `install.sh --with-input-access`，修复 Wayland 缺权限时的误报状态并提供免重启重试与一次性提示。
  - **全端精简清理（#133）**：移除三端无引用死代码、重复 UI 入口与零引用冗余资源。

### `v1.7.3`（2026-12-04）

- **紧急移除「拖到屏幕边缘只露头」（原 #103）与升级复位**：根据 v1.7.2 发布后收到的贴边卡死与闪退反馈（[#115](https://github.com/chanke17/KuroCat/issues/115)），在 macOS / Windows / Linux 三端、共享头文件（`shared/EdgePeek.hpp`）、单测（`tests/edge-peek/edge_peek_test.cpp`）及 CI 中完整移除该实验性功能（保留原 PR 中的 `windows/build.bat` MinGW 修复）；从 v1.7.2 升级启动时若持久化坐标超出屏幕工作区，一次性将其自动夹回最近显示器工作区内并持久化，防止小猫仍停在屏幕外。
- **跨端稳定性与闪退修复**：
  - **Windows**：将 `CatRenderer::cachedScratchBitmap` 替换为带占用槽位与 RAII 借用生命周期的 `ScopedScratchBitmap` 池，消除嵌套或容量清理引发的悬垂指针风险，并补齐 `drawEye3D` 分配失败前的 `g.Restore(st)`；将 `renderCat` 中的 `Gdiplus::Bitmap` / `Gdiplus::Graphics` 限制在内层作用域，确保在 `UpdateLayeredWindow` / `InvalidateRect` 之前完成析构与刷新；修复设置开关窄列下 `measureSwitchColumns` / `switchColumns` 中 `std::clamp` 上界小于下界的未定义行为；移除 Edge Peek 项并恢复设置窗口 `H = 604`；在 `wWinMain` 入口注册零堆分配 `SetUnhandledExceptionFilter` 崩溃诊断日志（写入 `%LOCALAPPDATA%\KuroCat\crash.log`）。
  - **macOS**：`NowPlayingMonitor` 改为在 `proc.run()` 成功后再安装 `readabilityHandler`，以 `read(upToCount:)` 替代会抛 Objective-C 异常的 `availableData` 并在空数据/EOF 时及时解绑句柄；修复 `CatRenderer` 比格犬分支缺失 `ctx.restoreGState()` 与 `drawEditOverlay` 的图形状态泄漏；`InputEngine.suppressStats` 收紧密码框检测节流（`IsSecureEventInputEnabled()` + `minInterval: 0.05`）消除击键统计时间差。
  - **Linux**：`PasswordFocus.hpp` 加固 D-Bus / AT-SPI `onOwnerChanged` 与 `onEvent` 的空指针与 `GVariant` 签名/子项类型校验（`g_variant_get_child_value` + `G_VARIANT_TYPE_INT32`），避免畸形事件引发未定义行为或崩溃。
- **完整保留 v1.7.2 核心改进**：包括 [#95](https://github.com/chanke17/KuroCat/pull/95) + [#106](https://github.com/chanke17/KuroCat/pull/106) 系统「正在播放」耳机检测（macOS `mediaremote-adapter`、Windows SMTC + 峰值、Linux MPRIS、`shared/music-players.json` 含汽水音乐）、[#107](https://github.com/chanke17/KuroCat/pull/107) 密码框自动闭眼、[#101](https://github.com/chanke17/KuroCat/pull/101) Windows 自绘设置界面、[#104](https://github.com/chanke17/KuroCat/pull/104) 跨 DPI 拖拽防弹回、[#108](https://github.com/chanke17/KuroCat/pull/108) Linux PangoCairo 字形回退以及 [#110](https://github.com/chanke17/KuroCat/issues/110) / [#111](https://github.com/chanke17/KuroCat/issues/111) / [#112](https://github.com/chanke17/KuroCat/issues/112) 回归修复。

### `v1.7.2`（2026-12-03）

- **密码框安全输入模式闭眼（#107）**：三端系统识别密码框获得焦点（macOS `IsSecureEventInputEnabled`/AX、Windows UIA/`ES_PASSWORD`、Linux AT-SPI）时小猫自动闭眼，并暂停打字动画、键帽气泡、按键音效与今日击键/KPM 统计；Linux AT-SPI 增加 `GCancellable` 生命周期保护与旧版 `(s)` 注册签名回退。
- **屏幕贴边扒边（#103）**：三端支持拖到屏幕四边外沿吸附并只露眼睛与前爪，鼠标靠近探头、拖回约 46px 解锁；修复 macOS 探头 Y 轴反转、Linux 动态输入区域/退出恢复与 HiDPI 离屏表面、三端 `scruff=0` 吸附采样统一及旋转/翻转遮罩坐标对齐，合并 `windows/build.bat` 脚本修复。
- **Windows 设置窗口控件视觉统一（#101）**：开关、下拉框、滑块与文字标签改为自绘风格与离屏缓冲，修复下拉列表非客户区遮盖滚动条、`maxRows` 固定 8 行及滑块键盘焦点提示。
- **Windows 跨不同 DPI 显示器拖拽防弹回（#104）**：`WM_DPICHANGED` 不再读取未保存的旧 `posX/posY` 拉回原屏（#94 / #97）。
- **Linux 字体回退与缓存（#108）**：键帽、手柄气泡与编辑提示的非 ASCII 符号改用 PangoCairo 回退字体并缓存排版结果，字号改为按字符数判断。
- **耳机检测改为系统「正在播放」信号（#95 + #106，三端）**：修复打开 GarageBand / Logic（空闲时也常开音频引擎）即戴耳机，以及 v1.7.1 起浏览器（YouTube / B 站）播放不再戴耳机的问题；macOS 27.2 实测 Apple Music、Safari、Chrome 均登记 Now Playing，GarageBand 空闲与播放时都不登记。
  - **macOS**：新增 `Sources/NowPlayingMonitor.swift`，通过内置 `third_party/mediaremote-adapter`（BSD-3，`/usr/bin/perl` 加载框架，15.4+ 可用，无权限弹窗）读取 Now Playing；启动时先自检，之后常驻一个 `stream --no-diff` 进程（退出后 2→60 秒退避重启），退出或关闭时同步终止 `self-test` 与 `stream` 进程并设 `SIGKILL` 兜底，helper 遇 EOF 主动退出。`playing == true` 且 `playbackRate > 0`、且不是 KuroCat 自身时视为播放；`build.sh` 用 cmake 编译该框架并打包至 `Contents/Frameworks`，签名改为先签内嵌代码再签 App（指定要求不变）。
  - **Windows**：新增 `windows/src/Smtc.cpp`（原生 WinRT ABI，运行时加载 `combase.dll`，Win7/8 仍可启动）。非系统、非自身且峰值 > 0 的音频会话，在 SMTC 报告有应用 Playing 或其进程在白名单内时视为播放。MinGW 构建无 SMTC，仅用白名单。
  - **Linux**：任意 MPRIS 播放器（含 Chromium / Firefox）`PlaybackStatus == "Playing"` 即可，删除 Linux 白名单，保留排除自身 PID。
  - **白名单单一来源**：`shared/music-players.json`（含汽水音乐 `com.soda.music`）→ `scripts/gen-music-players.py` 写入 `shared/MusicPlayers.hpp` 与 `Sources/AppDelegate.swift` 的标记块，`gen-music-players.py --check`（CI）校验是否过期；`docs/CODE_SIGNING_POLICY.md` 明确 Windows 发布物不捆绑第三方可执行文件或 DLL。
- **隐藏停呼噜、缓存收敛与音频修复（#96 / #89 / #99）**：
  - #96：三端隐藏与全屏隐藏显式清零呼噜目标；macOS 屏幕休眠同样淡出，音频启动失败后等待 1.5 秒重试。
  - #96：Linux 头部缓存移除缩放、倾斜维度，绘制时变换；转头点头按 1/16 量化，缓存最多 32 张（`CairoPatternCache` 保持 256）。
  - #89：Windows / Linux OBS 隐藏桌面时以原桌面位置计算视线，禁止逻辑位置的抚摸命中并清零悬停状态。macOS 仅改变窗口层级。
  - #99：Windows `waveOut` 使用 48 kHz 双声道、6 个 10 ms 缓冲、启动预填充、按队列顺序回收和 5 ms 等待上限（加写失败保护）；保留合成器跨块状态。VoiceMeeter 原环境听感仍待实机确认。
  - 音效变体按每类按键避免连续重复，删除不可达分支与冗余钳制；CI 增加键盘状态测试，三语 README 补充麻将音与默认呼噜设置。
- **Linux / Windows 新增回归修复（#110 / #111 / #112）**：
  - #111：Linux `isOtherWindowFullscreen()` 两次 `XGetWindowProperty` 补齐 `gdk_x11_display_error_trap_push/pop`，修复 Wayland/XWayland 下 `BadWindow` SIGTRAP 崩溃。
  - #110：Linux `XQueryPointer` 无子窗口（`child == 0`）时仍接受变化的根坐标，修复桌面/面板区域光标冻结。
  - #112：保留 Windows 内核已应用的 `Scancode Map`，不在 Raw Input 重复映射；`pollAsyncFallback` 按前台布局查询主键区 VK，修复 Colemak 等自定义布局下重复键与持键提前释放。

### `v1.7.1`（2026-12-02）

- **专属音乐软件耳机检测重构（不再被自身呼噜/敲击音误触发）**：三端取消「全局声卡有声音即戴耳机」兜底，改为严格识别可信音乐播放器（网易云音乐、Apple Music、QQ 音乐、Spotify、酷狗、酷我、汽水音乐、YouTube Music 桌面端、Tidal、洛雪音乐、foobar2000、IINA、VLC 等）且排除 KuroCat 自身与浏览器/通讯软件：
  - macOS 14.2+ 使用 CoreAudio Process Object API（`prs#`/`ppid`/`pbid`/`piro`，零权限弹窗）逐进程校验 bundle ID（含 `.helper` 子进程）并辅以 `DistributedNotificationCenter` 暂停态否决；macOS 11–14.1 仅使用被动播放通知。
  - Windows WASAPI 逐 Session 校验 `GetProcessId()`（排除自身、系统音与 `AUDCLNT_S_NO_SINGLE_PROCESS`）匹配 `shared/MusicPlayers.hpp` 进程白名单并仅核对该 Session 音量峰值，移除 `endpointAudible` 兜底。
  - Linux 仅通过 MPRIS D-Bus 校验属主 PID、`DesktopEntry` 与进程名命中白名单且 `PlaybackStatus == "Playing"`，移除 `isAlsaPlaybackRunning()` 兜底。
- **键盘音效重写 + 新增「麻将音」**：三端（`shared/KeySound.hpp`、`Sources/KeySound.swift`）改用阻尼多模态腔体共振叠加 + 极短微瞬态，取消向上峰值归一化改为仅限幅防爆音（大幅降低吵闹感与白噪音沙声，拉开红轴沉稳闷厚与茶轴木质段落差异），新增 **麻将音（`Mahjong = 4`）** 并同步三端三语设置项与持久化上限。
- **5 项音频与渲染隐藏 Bug 修复**：
  1. Windows / Linux 音频设备临时不可用时不再永久锁定 `unavailable_` 静音，改为退避重试自动恢复；写入流失败时（两端均同步）清空过期按键并退避 500 ms 后重连，避免紧循环空转；
  2. 三端呼噜音量为 `0` 时 `PurrSynth::isActive()` 不再永久保持活跃占住声卡，macOS `KeySoundEngine.scheduleStop()` 在仍在淡出期间自动重调度定时停止（不再停留在陈旧 `stopWork` 导致引擎常驻）；
  3. macOS 熟睡 + 跑马灯分层渲染路径 `CatRenderer.canSplitLayers` 排除 `physics.skinSwap != nil`，修复熟睡切皮肤跳过换肤动画的问题；
  4. Linux ALSA 回退路径在 `snd_pcm_recover` 后重试写入并循环补写短写帧，不再丢弃 PCM 块；同步消除 Windows/Linux `preview()` 分离线程 `[this]` 悬空风险并补齐 `waveOutPrepareHeader` / `waveOutWrite` 错误恢复；
  5. **Linux 自定义皮肤头部花纹冻结**：`linux/src/CatRenderer.hpp` 为头部/头骨烘焙缓存键补齐量化 `yaw / pitch / tilt / headScale / headSurface`，并将缓存容量升级为 256 项 FIFO 淘汰，修复导入皮肤转头/点头时面部条纹滞留在首帧姿态、滑出头部轮廓的问题；同时 macOS 音乐被动通知缓存绑定播放器启动/退出生命周期，防止崩溃重启后沿用旧状态。

### `v1.7.0`（2026-12-01）

- **小猫呼噜声（白噪音合成，2026-12-01）**：在「设置 → 互动」中为三端新增**「呼噜声」**（`关闭 / 摸头与睡觉（默认）/ 常驻白噪音（生气/眩晕停止）`）与**「呼噜音量」**（默认 55%，选择/拖动可试听）。日常摸头（`petHeadIntensity`/`petBodyIntensity`）与睡觉（`sleepiness`/`lieIntensity`）时自动渐入温暖低频呼噜声与轻柔呼吸白噪音（约 25 Hz 脉动 + 2.45 秒吸/呼气包络，代码实时合成，0 音频资源体积）；「常驻白噪音」模式下平时也会轻声呼噜伴随；只要进入**生气（anger）或眩晕（dizzy / scruffDizzy）**状态立即平滑渐出停止。共享逻辑在 `shared/KeySound.hpp`（`PurrSynth` / `purrTargetLevel`）与 `Sources/KeySound.swift`，复用 macOS `AVAudioEngine`、Windows `waveOut`、Linux `dlopen` PulseAudio/ALSA 音频管线，空闲自动释放设备。

- **机械键盘：立体键帽 + 可选键盘音效（2026-12-01）**：应用户反馈，三端键盘改为机械键帽外观——键帽整块作为深色「裙边」，顶面内缩并留出约 2px 前壁，按下时只有顶面下沉约 1.4px（不再整键平移），顶面后缘加一道高光；暗色键盘顶面略提亮保证层次；机身厚度 4.5 → 6px。几何与配色参数三端一致（`keycapInset` / `keycapShades`）。新增**可选**键盘音效：设置 →「互动」→「键盘音效」可选 关闭（默认）/ 红轴 / 茶轴 / 青轴，并可调音量（macOS / Linux 滑块，Windows 5 档下拉）；选择时会试听。音效在代码中实时合成（无音频资源，`shared/KeySound.hpp` 供 Windows / Linux，`Sources/KeySound.swift` 为 macOS 同配方移植），按下 / 抬起各有声音，空格、回车、Shift、退格、大写锁定为更低沉的卫星轴音色，每次随机微调音高避免机械重复。输出：macOS `AVAudioEngine`；Windows `waveOut`（winmm，兼容 Win7）；Linux 运行时 `dlopen` PulseAudio / PipeWire（回退 ALSA），无新增编译或安装依赖，缺少音频库时静默。设备仅在有按键时打开、空闲约 1.5–2 秒后释放。三端「卡键复位」路径不再触发 `onKeyUp`，避免复位时一串抬起音。新增测试 `tests/key-sound/key_sound_test.cpp`（已接入 CI）。

- **触控板模式（macOS，#86）**：无独立鼠标且连接 Magic Trackpad / 内置触控板时，桌上的小鼠标换成整面玻璃触控板，左爪随指针位置在触控板上移动、拎起随键盘带走，点击不改变触控板外观；数位板优先，「设置 → 互动 → 触控板」可选自动检测、始终触控板或始终鼠标。

- **Windows 单次按键重复键帽 / 计数（#75 / #88）**：提取纯 C++17 `KeyboardState.hpp`，Raw 按设备与规范化键位跟踪，Hook 独立跟踪并延迟 40ms 优先让 Raw 接管；按系统事件时间（30ms 关联窗口）、接收时间（1s 历史）、扫描码与规范化 VK 一对一关联跨源手势，保留统一上升沿与同源快速连击。拔除设备释放其持键；Async 释放后 80ms 内不复活旧手势，静默 200ms 后修复漏抬键；过滤 overrun / phantom，规范化 E0/E1。

- **macOS 改键工具下长时间运行卡死（#87）**：HID 管理器改为只创建一次并复用，部分设备被独占时不再反复重建，修复内核 HID 连接泄漏与内存上涨。
- **Windows 渲染性能（#83）**：主合成从 GDI+ `CompositingQualityHighQuality` 改为 `HighSpeed`，并缓存键帽图例字体；720×640 基准 18.4ms→约4.1ms，1080×960 36.6ms→约6.7ms，视觉差平均 1.06/255，眼睛 80×80 超采样仍保留 HighQuality。
- **Windows / Linux 额外鼠标集合过滤**：忽略键盘设备附加的鼠标 HID collection 防误触；Linux X11 统一根窗口像素坐标系修复高 DPI 光标与抚摸偏移（#74）。
- **Windows 直播窗口模式重构**：绿幕模式使用从未 layered 的全新普通应用窗口，固定原生边框、复用内置缩放与 GDI+ 猫绘制；切换完整重绑窗口资源、保护进程级清理，关闭标题栏返回桌宠。标准 WM_PAINT 提交与客户区坐标适配，绿幕兜底首帧，直播豁免全屏隐藏；仅透明捕获允许后台移屏，修复恢复时移屏位置被覆盖。设置与托盘提供中英俄模式说明。MinGW SDK 音量计接口补兼容声明并显式链接 ole32；macOS/Linux 沿用各自捕获机制及文案，不套用 Windows WGC/B站推荐。交叉编译与 rig/皮肤/闭眼/皮肤格式自检通过，B站直播姬原环境捕获效果待复测。

- **代码签名政策**：新增 [`docs/CODE_SIGNING_POLICY.md`](CODE_SIGNING_POLICY.md)（签名范围、团队角色、隐私政策，中英双语），README 三语与官网页脚加入「Code signing policy」链接，为申请 SignPath Foundation 免费签名做准备（[#41](https://github.com/chanke17/KuroCat/issues/41)）。
- **换肤过渡动画**：三端切换皮肤时播放「新猫滑入 → 顶头 → 旧猫滑出」过渡，外观设置新增开关（[#76](https://github.com/chanke17/KuroCat/pull/76)）。
- Linux X11 在计算光标跟随与抚摸命中时统一窗口和 XInput2 光标的坐标单位，修复高 DPI 缩放下的位置偏差。
- **GitHub README 三语视觉重设计（2026-11-30）**：英 / 中 / 俄 README 顶部改为「主视觉 → 真实演示 GIF → 一句话介绍 → 对比表 → 工作原理 → 功能列表」；新增 `assets/readme/` 下三语 `hero*.svg`（黑猫按键盘 + 键帽弹出，配色取自 `linux/kurocat.svg`）与 `how-it-works*.svg`（三端输入 API → 原生渲染 → 透明叠加层），生成脚本见 `assets/readme/source/`。徽章统一为黑色，标题去 emoji；安装、FAQ、生态、代码签名政策等正文保持原样。仅文档改动，不涉及代码。
- **耳机黑猫新图标（2026-11-30）**：应用图标与官网 favicon 统一换成「戴耳机的小黑猫」，矢量源在 `assets/readme/source/catart.py`，`python3 scripts/gen-icons.py` 一键生成 `assets/brand/kurocat-icon.svg`、macOS `Resources/AppIcon.icns`、Windows `windows/kurocat.ico`、Linux `linux/kurocat.svg` 与 `homepage/` 下全部 favicon；官网首页（中 / 英）与 OBS 指南的导航 logo 也改用新图标。官网分享卡片 `og-cover.png` 由旧版网站截图换成耳机猫头图样式，并新增英文版 `og-cover-en.png`（英文首页 og:image / twitter:image / JSON-LD 改用英文卡片，中英 og:image:alt 同步更新）；404 页图标同步换新。分享卡片同样由 `scripts/gen-icons.py` 生成。Windows `resource.rc` 新增 `1 ICON`，exe 首次带上资源管理器 / 任务栏图标（含 256px，exe 约增 48 KB）。README 三语头图换成同款耳机猫按 Fn / F1，「工作原理」图右侧改用新图标。三端托盘 / 菜单栏小图标仍为代码绘制，未改。

### `v1.6.3`（2026-11-30）

- **README 收录社区鸿蒙 PC 移植版（2026-11-30）**：英 / 中 / 俄三份 README 的「生态与工具」表格新增 [kurocatforharmonyos](https://github.com/544138272/kurocatforharmonyos)（[#66](https://github.com/chanke17/KuroCat/issues/66)）。
- **抬手/抓鼠渐变爪套平滑过渡**：修复 macOS / Windows / Linux 三端 `drawLimb` 与 `drawIdleFrontLeg` 在带 `partGradients`（如 `dongfeng`）或 `paws != legs` 皮肤上出现 `0.72` 硬分割线的问题，统一为 `0.70 → 0.86` 平滑渐变过渡并同步修复 Windows 重点色前臂渐变终点（`1.0 → 0.78`）。

- **普通皮肤手柄模式**：三端统一开放标准与呆猫渲染风格，按皮肤尾巴数据绘制缠绕段。三端的键位选择卡优先可见，小豆泥和大比格使用普通姿态，暂缓未确认设备的键位提示。
- **手柄尾巴层级**：三端在悬空外弧交接前后层，尾巴连续越过右脸颊和右肩键，接入前景第一圈。光影从缠绕段开始，统一白描边保留在底层。
- **Windows 手柄提示与识别**：键位选择窗置顶并保持非激活展示。综合每个 XInput 槽位和 HID 设备的实际输入锁定最近使用的手柄，补充 `xinput1_3.dll` 兜底，接受尾端有额外字节的 HID 报告。
- **比格瞳（`beagle`）多姿态还原**：皮肤工坊、官网及三端桌宠同步修正左右耳/睡姿耳/眼眶反转，常态放大头部并拉宽眼距、优化左爪层级，睡姿露出白色后脚，拎起态头部保持不动并补齐双后脚、四肢/尾巴/耳朵围绕根部定点摆动，生气态支持一点汗与两点汗交替显示。
- **官网 SEO 404 修复（2026-11-30）**：将 `scripts/homepage/template.html`、`homepage/index.html`、`homepage/en/index.html` 中 `<script type="importmap">` 的目录前缀 `"three/addons/": "./vendor/three/"` 改为精确映射 `RoundedBoxGeometry.js` 与 `RoomEnvironment.js` 两个模块文件，避免 Googlebot 解析目录路径请求 `/vendor/three/` 触发 Search Console 404 告警。

### `v1.6.2`（2026-11-29）

#### 手柄模式
- 经典小黑猫用长尾绕三圈悬住朝向自己的手柄。单键抬同侧爪，双键抬双爪，按键气泡即时跟随输入，摇杆可驱动视线。
- 首次连接时可确认 Xbox、PlayStation 或 Nintendo Switch 布局，之后可在「设置 → 互动 → 手柄模式」里改选、自动询问或关闭。macOS 读取 Game Controller，Windows 读取 XInput 和 Raw Input HID，Linux 读取 evdev 或 joydev。

#### 按键气泡与多语言界面
- 按键气泡根据系统公开的当前键盘布局显示基础字符，实体键位继续驱动猫爪和键盘动画。输入法候选及组合文本沿用按键标签（#69 / #71）。
- macOS 权限提示按文案宽度调整显示和点击区域，三端缩短容易被截断的俄文设置标签（#68）。

#### 桌宠互动与 OBS
- 三端双击打开缩放编辑框后，点击框外自动退出。角点缩放和旋转仍在框内操作。
- 三端「设置 → 互动」新增「始终保持狩猎姿态」。开启时保持捕猎圆眼和低伏姿势，暂停自动睡眠和快速晃鼠触发的眩晕（#70）。
- 三端启用 OBS 绿幕时暂停键盘流光，退出绿幕后恢复原本的流光设置。
- Windows 自动戴耳机需要应用或输出设备测到音量峰值。停播后仍保留原有的短暂静音缓冲。

#### 全屏、输入和音乐动画（含 #67）
- **macOS** 检测实际覆盖窗口所在屏幕的全屏窗口，并在睡眠唤醒后恢复全屏检测（#59）。
- **Windows** 自启注册表命令改为普通权限启动。普通按键只通过回退通道到达时恢复键盘输入，支持云桌面没有扫描码的 Delete 键（#57）。
- **Linux** 在 XWayland 光标坐标停更时用已有 evdev 相对位移保持视线跟随，精确坐标恢复后重新对齐。抚摸和悬停判定仅使用精确坐标（#39）。
- **Windows / Linux** 持续播放音乐时保持约 30 FPS 的动画调度，沿用 #54 提供的修复（#52）。
- **Linux** 复杂皮肤的身体花纹保留缓存，并在显示时随身体倾斜和压缩（#56）。

#### Windows 发布签名
- 版本标签构建可使用 SignPath。配置 `SIGNPATH_API_TOKEN` 仓库 Secret 和 `SIGNPATH_ORGANIZATION_ID`、`SIGNPATH_PROJECT_SLUG`、`SIGNPATH_SIGNING_POLICY_SLUG` 三项仓库变量后，发布流程会验证签名，再用签名文件生成 EXE 和 ZIP（#41）。
- 仓库当前尚未配置 SignPath。Defender 检测结果需由 Microsoft 分析（#25）。

#### 多屏全屏判断（#53）
- macOS 以重叠面积最大的屏幕为准判断前台窗口是否全屏，解决焦点切到外接大屏后桌宠被误隐藏的问题（#51）。

#### 多语言（#65）
- **界面语言**：新增俄语，三端设置里的语言选项改为 简体中文 / English / Русский；默认仍为简体中文。
  - macOS：`AppLanguage` + `L(zh, en, ru)`（`UserDefaults` 键 `KuroCat.Language` 取值 `zh` / `en` / `ru`）；新增 `Resources/*.lproj/InfoPlist.strings`（输入监控权限说明三语）。
  - Windows：`CatSettings::language`（注册表 `Language` = 0/1/2，同时继续写 `LanguageEnglish` 兼容旧版）+ `pickLang()`。
  - Linux：`settings.language`（配置 `language=0/1/2`，继续写 `isEnglish`）+ `T()` / `TS()`；`.desktop` 加 `Name[ru]`/`Comment[ru]`，`install.sh` / `uninstall.sh` 按终端语言输出，新增 `INSTALL.en.txt` / `INSTALL.ru.txt`。
  - 共享：`shared/UiLanguage.hpp`（`kuro_i18n::tr()`），`SkinSpec.hpp` / `KeyboardSkinSpec.hpp` / 两端 `SkinLibrary.hpp` 的错误信息随界面语言切换；`parse_test` 增加英/俄抽查（默认仍断言中文）。
  - 修复英文界面残留中文：macOS 更新弹窗与 `showInfoAlert`、Linux 更新/换装间/删除对话框、Windows 换装间与托盘气泡、内置皮肤名等。
- **文档**：`README.md` 改为英文版，中文移至 `README.zh-CN.md`，新增 `README.ru.md`，三份顶部互相切换；新增 `docs/skin-format.en.md`、`docs/skin-format.ru.md`。

#### 自动更新校验（#64）
- **安全修复 · 自动更新校验**：三端改为先请求 GitHub Release API 获取版本号与资源 SHA-256，再从 GitHub（失败时回退 WorkBuddy 镜像）下载，**哈希一致才安装**；下载地址只由常量 + 校验过的 tag 拼接。GitHub 不可达时镜像只做新版提示，点击更新改为打开下载页。
- **macOS**：使用 CryptoKit 校验 SHA-256，并用 Security 框架校验新 `KuroCat.app` 代码签名（正式签名版需与当前 App 的 designated requirement 一致，本地 ad-hoc 构建仅做哈希校验）；移除 `osascript` 管理员提权路径，目录不可写时提示并打开下载页。
- **Windows**：`fetchWorkBuddyPath` 改为通用 `fetchHttpsPath`（带 GitHub `Accept` 头、256 MB 上限），保留 `MZ`/大小检查并新增 SHA-256 校验。
- **Linux**：`curl --proto '=https'` / `wget --https-only`，校验通过后才 `tar -xzf … --no-same-owner`。
- 默认下载页改为 `https://github.com/chanke17/KuroCat/releases/latest`，镜像页仅在 GitHub 不可达时使用。
- 新增共享实现 `shared/UpdateVerify.hpp` 与测试 `tests/update-verify/update_verify_test.cpp`。

### `v1.6.1`（2026-11-28）
- 修复 macOS v2 皮肤头身裁剪和音乐播放时的渲染帧率，调整拎起下巴、爪尖与暹罗猫坐姿前臂。

### `v1.6.0`（2026-11-28）
- 支持 12 拆件像素图层及头部、四肢变形，并在应用内更新提示中展示更新日志。
- 恢复三端原位跟手拖拽及坐姿与拎起前臂的配色一致性。

### `v1.5.4`（2026-11-27）
- **交互优化**：拖拽时**点击处即平滑对齐小猫后颈**（三端同步新增 `scruffPinchCanvasPoint`，按住拖拽时窗口平滑将后颈滑到光标处，惯性取纯鼠标位移，轻点/双击不跳动）。
- **性能优化**：修复**带喷枪（Airbrush）皮肤严重卡顿**问题（macOS 预烘焙 64×64 `CGImage` 印章、Linux 预烘焙 64×64 `cairo_surface_t*` 印章、Windows 降级软光栅 `HighQualityBilinear` 为 `Bilinear`）。
- **拖拽回退与保留**：将拖拽动画回退至经典正面拎起样式，完整保留**听歌拖拽保留 2.5D 耳机与飘动音符**以及 `v1.5.3` 全部皮肤工坊/Rig 升级。
- **已知回归（P0 待修）**：本次回退误带回了旧版 `drawDragLimb` 前臂配色逻辑，已在 v1.6.0 恢复前臂与坐姿统一。

### `v1.5.3`（2026-11-27）
- **皮肤格式与四端坐标统一**：
  - 引入唯一坐标源 `shared/rig.json`、`scripts/gen-rig.py`、`shared/Rig.hpp` 与 582 点跨端回归测试 `scripts/check-rig.sh`（C++ / Swift / 官网 JS / 工坊 JS 逐点一致）。
  - 支持 `formatVersion: 2`、`minAppVersion` 版本提示，皮肤花纹数量上限由 `256` 提升至 **`1024`**。
- **皮肤工坊（`workshop.kurocat.cc`）重大修复**：
  - 修复头壳（`skull`）花纹转头时与眼睛滑脱问题：钢笔工具改为「头 / 脸」，打开旧皮肤弹出一键迁移提示条。
  - 新增「转头检查」三视图（向左转 / 正脸 / 向右转）、顶部版本兼容标签（`桌宠 x.y.z+ 可用`）、拆件画板体型与眼睛参考位校准。
- **听歌拖拽修复**：修复听歌时拖拽导致 2.5D 耳机与音符消失的问题（三端同步）。
- **设置界面与历史 P0/P1 整合**：
  - Windows & Linux 设置窗口统一为与 macOS 一致的极简纯白 3 标签页 UI。
  - 修复 Windows 蓝牙/浏览器音频检测回归、主副键交换拖拽、托盘隐藏、更新弹窗崩溃（#49）、高 DPI 重命名皮肤弹窗裁切（#35）、垂尾末端沿曲线绘制（#37）及 macOS 键盘跑马灯多模式（#45）。

### `v1.5.2`（2026-11-27）
- 跨平台性能大修、内存与安装包瘦身、macOS 极简纯白设置 UI。
- 修复 Windows `CatSettings` 字段名与 `WM_HOOK_KEY_EVENT` 消息 ID 冲突。

### `v1.5.1`（2026-11-26）
- 同步 Windows / Linux / macOS / MCP 四端版本号字符串，修复自动更新弹窗死循环问题。

### `v1.5.0`（2026-11-26）
- 新增 Douni 风格（比格犬/特殊造型 `BeagleAtlas`）、`.kurokb` 自定义键盘皮肤系统、2D 拖拽物理、旋转编辑框、原生设置 UI，修复暹罗猫生气表情渲染。

### `v1.4.9`（2026-11-26）
- 新增**听歌自动戴 2.5D 耳机与节拍律动**（三端同步）。
- 修复 Win11 蓝牙音频检测、更新弹窗、macOS 坐姿喷枪渲染、倒三角打哈欠嘴型、银河麒麟 Win+D 显示桌面与 150% DPI 窗口适配。
- 官网 Three.js / GSAP 自托管移除外部 CDN 依赖；MCP 升级至 1.4.9。

### `v1.4.8`（2026-11-26）
- 三端同步支持 `soft` / `airbrush` / `smudge` 柔边笔刷花纹渲染与打哈欠嘴型优化；修复 `tailInFront` 与 Linux X11 `None` 宏编译问题。

### `v1.4.7`（2026-11-26）
- 合并性能/移植/镜像三分支：对齐坐姿前臂根部与打字肩膀、大幅降低 macOS 空闲/跑马灯/睡眠 CPU 占用（#15）、修复水平翻转文字与鼠标映射、支持自定义皮肤目录、PR #34/#28 动画与手写笔握持中点对齐、瞳色覆盖，修复 #9/#11/#30。

### `v1.4.6`（2026-11-25）
- 修复皮肤图层顺序 / `points` / `partGradients`、颈部挂件 `lieS` 钳制与后腿体型参数；上线新版 `kurocat.cc` 官网并合并整点报时 Toast（#31）。

### `v1.4.5`（2026-11-25）
- 修复皮肤眼睛/嘴巴/`headBody`/花纹/`dazed` 渲染 Bug；强化皮肤删除与重命名入口；新增可开关水平键盘、滚轮/双指缩放、跨版本持久化按键/撸猫统计；全平台支持 `hindLeg` 部位与未知未来部位向前兼容跳过。

### `v1.4.4`（2026-11-25）
- 推出正面拎起长猫拖拽动画、拖拽动画开关，修复数位板/生气/OBS 绿幕捕获问题；发布零依赖 KuroCat MCP Server 并绑定 `kurocat.cc` 与 `workshop.kurocat.cc` 域名。

### `v1.4.3`（2026-11-25）
- 优化拎起动画避开耳朵、橘白背毛与浅色毛发睡眠眼皮可见度；修复 macOS 睡眠帧率（#20）与双色猫白前腿/卷尾接缝（#22）。

### `v1.4.2`（2026-11-25）
- Windows 移除 `.bat` 更新脚本改为原生自更新、补齐 `VERSIONINFO`/`asInvoker` manifest，将皮肤工坊提升至一级菜单；补充 SignPath 代码签名与隐私政策文档。

### `v1.4.0` – `v1.4.1`（2026-11-25）
- 正式上线本地 `.kurocat` 自定义皮肤系统、换装间、饰品挂件、2.5D 数位板与压感笔自动识别、团球睡与三段晕倒动画、经典黑猫白描边（三端）、Windows 置顶看门狗与 WPS/UIPI 权限提示。

### `v1.3.0` – `v1.3.7`（2026-11-23 – 2026-11-24）
- 4 款内置毛色、重绘暹罗猫、按键徽章与键帽字符显示、悬停甩尾彩蛋、OBS 透明/绿幕直播捕获模式、应用内自更新与国内镜像检查；修复卡键/卡爪（#11）、Windows Alt 菜单闪烁（#9）。

### `v1.2.0` – `v1.2.1`（2026-11-23）
- 全平台开机自启动、修复 Windows 穿透解锁与 GDI+ 暹罗猫肩膀渐变环绕伪影。
