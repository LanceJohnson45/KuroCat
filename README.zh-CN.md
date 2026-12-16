<p align="center">

> **唯一官方网站**：[`https://kurocat.cc`](https://kurocat.cc/) · **皮肤工坊与插件市场**：[`https://workshop.kurocat.cc`](https://workshop.kurocat.cc/) — 由 `chanke17` 开源的纯原生 Swift / Win32 C++17 / GTK3 桌宠（零 Electron / 零 Tauri）。

  <img src="assets/readme/hero-zh.svg" width="100%" alt="KuroCat：一只陪你打字、玩鼠标、打游戏的原生小黑猫。支持 macOS、Windows、Linux / 统信 UOS。">
</p>

<p align="center">
  <a href="https://github.com/chanke17/KuroCat/releases/latest"><img src="https://img.shields.io/github/v/release/chanke17/KuroCat?style=flat-square&color=16161A&label=Release" alt="Latest Release"/></a>
  <a href="https://github.com/chanke17/KuroCat/releases"><img src="https://img.shields.io/github/downloads/chanke17/KuroCat/total?style=flat-square&color=16161A&label=Downloads" alt="Total Downloads"/></a>
  <a href="https://github.com/chanke17/KuroCat/stargazers"><img src="https://img.shields.io/github/stars/chanke17/KuroCat?style=flat-square&color=16161A&label=Stars" alt="GitHub Stars"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/chanke17/KuroCat?style=flat-square&color=16161A" alt="MIT License"/></a>
  <a href="https://signpath.io/"><img src="https://img.shields.io/badge/Code%20Signing-SignPath.io-16161A?style=flat-square" alt="Code Signing by SignPath.io"/></a>
</p>

<p align="center">
  <a href="README.md">English</a> · <b>简体中文</b> · <a href="README.ru.md">Русский</a>
  <br/>
  <a href="https://github.com/chanke17/KuroCat/releases/latest"><b>GitHub 下载</b></a> ·
  <a href="https://kurocat.cc/download/">国内高速下载</a> ·
  <a href="https://kurocat.cc/">官网试玩</a> ·
  <a href="https://workshop.kurocat.cc/">皮肤工坊</a> ·
  <a href="https://workshop.kurocat.cc/#plugins">插件市场</a> ·
  <a href="https://kurocat.cc/obs-guide/">OBS 直播指南</a>
</p>

<br/>

<p align="center">
  <img src="assets/demo_typing.gif" width="32%" alt="你敲哪个键，小猫就按哪个键，按下的键会弹出键帽"/>
  <img src="assets/demo_hunting.gif" width="32%" alt="快速晃动鼠标，小猫进入捕猎模式，瞳孔变成大圆眼"/>
  <img src="assets/demo_combo.gif" width="32%" alt="边打字边拖鼠标，第 3 个键用后脚按"/>
</p>
<p align="center"><sub><b>打字</b>：你按什么它按什么 &nbsp;·&nbsp; <b>捕猎</b>：晃鼠标触发大圆眼 &nbsp;·&nbsp; <b>连招</b>：3 个键就抬后脚</sub></p>

---

> 📈 **本仓库是 macOS「同花顺指标股票版」fork**：右键/菜单栏多了「股票 📈」——自选行情、同花顺公式指标、
> 规则信号、模拟持仓、AI 解读，出信号时小猫冒气泡、做表情并系统通知。
> 引擎与网页面板沿用 [`purocat_ths_signal`](https://github.com/LanceJohnson45/purocat_ths_signal)，接入方式见 **[STOCKS.md](STOCKS.md)**。

---

KuroCat 是一只蹲在桌面上、守着小键盘和鼠标的小黑猫。它会**实时复刻你双手的动作**：单键、组合键、鼠标移动，全屏游戏里也一样。三端都是原生应用，所以体积小、占用低、数据不出本机。主播可以把它当作透明的 OBS 叠加层，其他人就当有只猫陪着。

## 为什么选择 KuroCat

| | KuroCat | 传统 Electron / Web 桌宠 |
| :--- | :--- | :--- |
| **安装包体积** | **~1.7 MB**（Windows 单文件零依赖） | 80 MB ~ 150 MB+（捆绑 Chromium） |
| **内存 / CPU 占用** | 原生 Swift / C++17，空闲自适应降帧至 10fps | 常驻渲染进程，内存占用高 |
| **游戏内按键捕获** | **硬件级真全键无冲 (NKRO)**，支持 DirectX / Vulkan 游戏 | 易受输入法、游戏焦点或管理员权限拦截 |
| **2.5D 视觉表现** | Live2D 同款球面投影转头 + 捕猎大圆眼 + 长猫拖拽 | 多为静态贴图切换 |
| **皮肤与生态** | 在线 [2.5D 皮肤工坊](https://workshop.kurocat.cc/) + [AI MCP Server](mcp/README.md) | 改图门槛高，需手动替换资源 |
| **隐私安全** | **100% 本地内存实时处理**，绝不记录按键与写日志 | 闭源软件难以审计 |

## 工作原理

<p align="center">
  <img src="assets/readme/how-it-works-zh.svg" width="100%" alt="KuroCat 在各平台读取硬件级输入（macOS 用 IOHIDManager + CGEventTap，Windows 用 Raw Input，Linux 用 XInput2 + evdev），再由原生渲染器（CoreGraphics、GDI+、GTK3/Cairo）绘制到透明叠加窗口，全程只在本地内存处理。">
</p>

- **macOS**：双层 `IOHIDManager`（内核 HID 硬件层）+ `CGEventTap`，不受中英文输入法干扰，完整支持 `WASD` 长按、组合键、独立修饰键（`⌘ ⇧ ⌥ ⌃ Fn`）、方向键与 `F1–F12`。
- **Windows**：原生 `Raw Input API (RIDEV_INPUTSINK)` 硬件扫描码监听，支持 DirectX / Vulkan 游戏内按键与锁视角鼠标微动。
- **Linux & 统信 UOS / 麒麟**：双层 `XInput2` + 内核 `evdev`，**UOS / Deepin / Ubuntu X11 下双击即用、免 `sudo`**；Wayland 桌面通过 `.deb` 自动写入 `udev` `uaccess` 规则（或使用 `bash install.sh --with-input-access`）开启硬件级监听。

## 它能做什么

- **2.5D 球面转头**：猫头、双耳、双眼与胡须随鼠标光标做真实透视转头；键盘与鼠标朝向小猫摆放，左手键盘右手鼠标自然不交叉。
- **捕猎模式**：快速晃动鼠标，瞳孔扩张为超大圆润黑瞳 + 白色高光，身子压低伏击、尾巴加快抽动。
- **用脚按 & 用尾巴按**：同时按下 3 个键时小猫翘起后脚去按，4 个键时甩出尾巴。
- **键盘跑马灯**：彗星追光沿键盘对角线扫过，按键越多速度越快、尾迹越长，色相每圈轮转（可单独开关）。
- **机械键盘**：立体键帽，按下时键帽顶面下沉；可选机械轴音效（红轴 / 茶轴 / 青轴 / 麻将音，默认关闭），音量可在「设置 → 互动」中调节。
- **呼噜声**：默认在摸头与睡觉时开启（`PetOrSleep`），音量 55%；可选常驻模式。
- **摸头 & 打瞌睡**：轻撸猫头触发惬意闭眼 `— —` 与微光粒子，闲置久了自动打瞌睡冒 `z`。
- **鼠标穿透**：透明区域自动穿透，支持「完全鼠标穿透」防游戏误触，以及开机自启。
- **皮肤、描边与统计**：内置经典小黑猫 / 挖煤暹罗猫 / 美短 / 橘白猫 / 狸花猫，支持导入社区 `.kurocat` 皮肤与 `.kurokb` 键盘；三端圆角机械键盘与可自定义外描边色（5 枚对比色点 + 系统颜色选择器），3 套键盘配色、6+ 种瞳色、5 档尺寸，自带今日击键数与实时 KPM。
- **插件市场（`.kuroplugin` v1）**：右键/托盘新增「插件」子菜单，按需导入与管理番茄钟、密码捂眼、悬停半透、连击特效、大小写指示等官方/社区插件（[workshop.kurocat.cc/#plugins](https://workshop.kurocat.cc/#plugins)），未安装插件时零额外开销。
- **三种界面语言**：简体中文 / English / Русский，三端均可在「设置 → 语言」中切换。
- **自动更新校验**：应用内更新只安装 SHA-256 与 GitHub Release 公布值一致的安装包（国内镜像仅作为更快的下载源）。

<details>
<summary><b>内置皮肤 6 态预览</b></summary>
<br/>

| 经典小黑猫 | 挖煤暹罗猫 |
| :---: | :---: |
| <img src="assets/preview_black.jpg" width="420" alt="经典小黑猫预览"/> | <img src="assets/preview_siamese.jpg" width="420" alt="挖煤暹罗猫预览"/> |

| 美短（银虎斑加白） | 橘白猫 |
| :---: | :---: |
| <img src="assets/preview_shorthair.jpg" width="420" alt="美短六态预览"/> | <img src="assets/preview_orangeWhite.jpg" width="420" alt="橘白猫六态预览"/> |

<p align="center">
  <img src="assets/preview_tabby_windows.png" width="520" alt="原版小黑猫与狸花猫对比"/>
</p>

</details>

---

## 快速安装与使用

前往 **[官网国内高速下载页](https://kurocat.cc/download/)**（北京自有源站直连）或 **[GitHub Releases](https://github.com/chanke17/KuroCat/releases/latest)** 下载对应平台安装包：

### macOS (Apple Silicon & Intel 通用 · macOS 11+)
1. 下载 `KuroCat-macOS-universal.zip` 解压，将 `KuroCat.app` 拖入「应用程序」打开（常驻顶部菜单栏，不占 Dock）。
2. 首次使用按底部提示前往 **系统设置 → 隐私与安全性 → 输入监控** 勾选 `KuroCat`，在菜单栏点「重启 KuroCat」即可。
3. 开启「完全鼠标穿透」后，可通过菜单栏图标或 **按住 `⌥ Option` 右键/拖动小猫**。

<details>
<summary>🛠️ macOS 本地源码编译</summary>

```bash
chmod +x build.sh
./build.sh
open KuroCat.app
```

</details>

### Windows (Windows 7 SP1 / 8 / 10 / 11 x64)
1. 下载单文件 `KuroCat-Windows-x64.exe`（约 **1.7 MB**，零运行时依赖），双击即用，常驻右下角系统托盘。
2. 开启「完全鼠标穿透」后可通过以下任意方式操作：
   - 全局快捷键 **`Ctrl + Alt + Shift + P`** 一键切换穿透；
   - 按住 **`Alt`** 键临时解锁（可右键菜单或左键拖动）；
   - 点击任务栏托盘区小猫图标，或 **再次双击 `KuroCat.exe`** 自动解除穿透并弹出菜单。

<details>
<summary>❓ Windows 常见问题 & 本地编译</summary>

- **游戏里只跟鼠标不跟键盘？** 游戏以管理员权限运行时会被系统拦截输入，右键小猫 →「以管理员身份重新启动」（或勾选「手动启动时以管理员运行」）。
- **进游戏小猫消失？** 若游戏使用「独占全屏」，请改为「无边框窗口 / 窗口化全屏」，小猫会自动重新置顶。
- **下载了新版仍提示更新？** 旧版仍在后台运行，新版启动时会自动接管，也可按提示路径删除旧版 `.exe`。

**本地编译（MSVC / MinGW / CMake）：**
```bat
cd windows
build.bat
:: 或使用 CMake
cmake -B build && cmake --build build --config Release
```

</details>

### Linux & 统信 UOS / 银河麒麟 (x86_64 & ARM64)
支持 **Ubuntu 20.04+ / Debian 11+ / Deepin / 统信 UOS / 银河麒麟 / Arch / Fedora**：

1. **免密码安装（推荐 UOS / 麒麟）**：下载 `KuroCat-Linux-x86_64.tar.gz` 或 `KuroCat-Linux-arm64.tar.gz` 解压，执行 `bash install.sh`（安装至 `~/.local`，无需 sudo；卸载执行 `bash uninstall.sh`）。
2. **`.deb` 安装包**：
   ```bash
   sudo apt install ./KuroCat-Linux-amd64.deb
   ```

<details>
<summary>❓ Linux / Wayland 输入权限 / 龙芯源码编译说明</summary>

- **Wayland 输入权限（`evdev` + `udev` `uaccess`）**：
  - 在 Wayland 会话（如 UOS `kwin_wayland`）下，`XInput2` 仅在浏览器 / Electron 等 XWayland 应用内生效；若要在桌面空白处、文件管理器和控制中心等 Wayland 原生窗口中正常响应，需要读取 `/dev/input/event*`（`evdev`）。
  - **`.deb` 安装包（Wayland 推荐）**：安装时自动写入 `/usr/lib/udev/rules.d/99-kurocat-input-uaccess.rules`（采用 `TAG+="uaccess"` 最小授权，由 `systemd-logind` 按登录会话下发 ACL、注销即回收，不使用 `0666` / `chown` / `setuid`）并重载 `udev`，**注销并重新登录**后生效；卸载 `.deb` 时自动清理并重载 `udev`。
  - **`install.sh`（默认免密码）**：默认仅安装至 `~/.local` 且不提权；需要写入规则时可运行 `bash install.sh --with-input-access`（仅在免密 `sudo` 可用时写入 `/etc/udev/rules.d/99-kurocat-input-uaccess.rules`，失败不阻塞安装并打印指引；`bash uninstall.sh` 会自动清理该规则或给出手工清理命令）。
  - **无 `systemd-logind` 的精简系统**：可手工兜底执行 `sudo usermod -aG input $USER` 并重新登录（注意该组权限为永久授权）。
- **麒麟安装被拦截**：「安全中心 → 应用保护 / 应用执行控制」设为「警告」或「关闭」，或改用免密码 `install.sh`。
- **性能优化**：默认采用省电自适应帧率（30 / 20 / 10 fps），低配设备建议保持关闭菜单中的「高帧率 60fps」。
- **源码编译（含 LoongArch / MIPS）**：
  ```bash
  sudo apt install g++ pkg-config libgtk-3-dev libcairo2-dev libx11-dev libxi-dev
  cd linux && chmod +x build.sh build_deb.sh
  ./build.sh        # 编译可执行文件
  ./build_deb.sh    # 一键打包 .deb 安装包
  ```

</details>

---

## 生态与工具

| 项目 / 入口 | 链接 | 说明 |
| :--- | :--- | :--- |
| **官方网站 & 国内下载** | [kurocat.cc](https://kurocat.cc/) · [国内高速下载页](https://kurocat.cc/download/) · [English](https://kurocat.cc/en/) | 网页内直接试玩 2.5D 桌宠、北京源站高速直连与三端 SHA-256 校验下载 |
| **插件市场** | [workshop.kurocat.cc/#plugins](https://workshop.kurocat.cc/#plugins) | 保持桌宠本体简洁轻盈，按需获取番茄钟、密码捂眼、悬停半透、连击特效、大小写指示等扩展，支持网页端拖拽实时试玩 |
| **在线皮肤工坊 & 广场** | [workshop.kurocat.cc](https://workshop.kurocat.cc/) | 照片取色捏猫、贝塞尔花纹画板、免费下载社区 `.kurocat` 皮肤与 `.kurokb` 键盘 |
| **OBS 直播配置指南** | [kurocat.cc/obs-guide](https://kurocat.cc/obs-guide/) | OBS 透明捕获 / `#00FF00` 绿幕抠像、抖音直播伴侣、B 站直播姬教程 |
| **KuroCat MCP Server** | [mcp/README.md](mcp/README.md) | 零依赖 Node.js MCP Server：让 Claude / Cursor / Antigravity 直接 AI 捏猫与安装皮肤 |
| **皮肤格式规范** | [中文](docs/skin-format.md) · [English](docs/skin-format.en.md) · [Русский](docs/skin-format.ru.md) | `.kurocat` v1 完整字段规范与坐标图解 |
| **鸿蒙 PC 移植版**（社区） | [544138272/kurocatforharmonyos](https://github.com/544138272/kurocatforharmonyos) | 由 @544138272 维护的社区移植版，已同步最新版并支持皮肤广场拖入加载。因权限较多未上架官方市场，可通过 DevEco Studio 或小白调试助手安装；受系统限制 Dock 栏图标无法隐藏 |

---

## 代码签名政策（Code signing policy）

Free code signing provided by [SignPath.io](https://about.signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).（由 SignPath.io 免费提供代码签名，证书由 SignPath Foundation 颁发。）签名范围、团队角色与隐私政策见 [代码签名政策](docs/CODE_SIGNING_POLICY.md#代码签名政策)。

---

## 参与贡献

- **投稿皮肤 / 键盘**：前往 [KuroCat-Workshop](https://github.com/chanke17/KuroCat-Workshop) 提交 PR，即可上线到 [皮肤广场](https://workshop.kurocat.cc/) 供所有玩家一键下载。
- **代码与问题反馈**：欢迎提交 [Issue](https://github.com/chanke17/KuroCat/issues) 或 Pull Request 改进三端体验。

<details>
<summary><b>📁 项目目录结构</b></summary>

```text
KuroCat/
├── Sources/                    # macOS 原生 Swift 源码 (Universal)
├── Resources/                  # macOS Info.plist & AppIcon.icns
├── build.sh                    # macOS 编译脚本
├── windows/                    # Windows 原生 C++17 (Win32 + GDI+ + Raw Input)
├── linux/                      # Linux & UOS 原生 C++17 (GTK3 + Cairo + XInput2 + evdev)
├── mcp/                        # KuroCat MCP Server (Node.js 零依赖)
├── docs/                       # 皮肤格式规范与截图文档
└── .github/workflows/build.yml # 全平台自动构建与发版工作流
```

</details>

---

## 隐私与代码签名

- **隐私承诺**：KuroCat 的所有键鼠硬件信号**仅在本地内存实时驱动桌宠动画与计数**，**绝不记录按键内容、绝不写日志**；除检查更新外无任何联网行为，源码完全开源可审计。
- **Code Signing Policy**：Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).
  - **Committers & Reviewers**: Project maintainers of `chanke17/KuroCat` (reproducibly built via GitHub Actions).
  - **Approvers**: Repository owner (`chanke17`).

## 赞赏支持

如果 KuroCat 给你的日常带来了一点快乐，欢迎微信扫码赞赏，支持它继续更新。感谢你的支持！

<img src="homepage/assets/kurocat_reward.png" alt="微信赞赏码" width="260" />

## Star History

<a href="https://star-history.com/#chanke17/KuroCat&Date">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/svg?repos=chanke17/KuroCat&type=Date&theme=dark" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/svg?repos=chanke17/KuroCat&type=Date" />
   <img alt="Star History Chart" src="https://api.star-history.com/svg?repos=chanke17/KuroCat&type=Date" width="600" />
 </picture>
</a>

## License

Released under the [MIT License](LICENSE).
