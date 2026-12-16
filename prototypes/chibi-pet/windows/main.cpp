#ifndef NOMINMAX
#define NOMINMAX
#endif
#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif

#include <windows.h>
#include <windowsx.h>
#include <shellapi.h>
#include <gdiplus.h>

#include "ChibiRig.hpp"
#include "ChibiPhysics.hpp"
#include "ChibiRenderer.hpp"

#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <string>
#include <vector>

namespace {

constexpr UINT kWmTrayIcon = WM_APP + 101;
constexpr UINT_PTR kTimerFrame = 1;
constexpr UINT kActiveFrameMs = 16; // ~60 FPS
constexpr UINT kIdleFrameMs = 83;   // ~12 FPS

constexpr UINT kIdmToggleVisible = 1001;
constexpr UINT kIdmToggleClickThrough = 1002;
constexpr UINT kIdmResetPosSize = 1003;
constexpr UINT kIdmQuit = 1004;
constexpr UINT kIdmAccBase = 2000;

constexpr double kMinUserScale = 0.45;
constexpr double kMaxUserScale = 2.50;

UINT g_wmTaskbarCreated = 0;

void enableBestDpiAwareness() {
    if (HMODULE hUser32 = GetModuleHandleW(L"user32.dll")) {
        using SetDpiCtxFn = BOOL(WINAPI*)(HANDLE);
        auto fn = reinterpret_cast<SetDpiCtxFn>(
            reinterpret_cast<void*>(GetProcAddress(hUser32, "SetProcessDpiAwarenessContext"))
        );
        if (fn && fn(reinterpret_cast<HANDLE>(static_cast<INT_PTR>(-4)))) {
            return;
        }
    }
    if (HMODULE hShcore = LoadLibraryW(L"shcore.dll")) {
        using SetDpiAwareFn = HRESULT(WINAPI*)(int);
        auto fn = reinterpret_cast<SetDpiAwareFn>(
            reinterpret_cast<void*>(GetProcAddress(hShcore, "SetProcessDpiAwareness"))
        );
        const bool ok = (fn && SUCCEEDED(fn(2)));
        FreeLibrary(hShcore);
        if (ok) return;
    }
    if (HMODULE hUser32 = GetModuleHandleW(L"user32.dll")) {
        using SetSysDpiFn = BOOL(WINAPI*)();
        auto fn = reinterpret_cast<SetSysDpiFn>(
            reinterpret_cast<void*>(GetProcAddress(hUser32, "SetProcessDPIAware"))
        );
        if (fn) fn();
    }
}

UINT getWindowDpiSafe(HWND hwnd) {
    if (HMODULE hUser32 = GetModuleHandleW(L"user32.dll")) {
        using GetDpiForWindowFn = UINT(WINAPI*)(HWND);
        auto fn = reinterpret_cast<GetDpiForWindowFn>(
            reinterpret_cast<void*>(GetProcAddress(hUser32, "GetDpiForWindow"))
        );
        if (fn && hwnd) {
            UINT dpi = fn(hwnd);
            if (dpi >= 48 && dpi <= 480) return dpi;
        }
    }
    HDC dc = GetDC(hwnd);
    UINT dpi = 96;
    if (dc) {
        int px = GetDeviceCaps(dc, LOGPIXELSX);
        if (px >= 48 && px <= 480) dpi = static_cast<UINT>(px);
        ReleaseDC(hwnd, dc);
    }
    return dpi;
}

double nowMilliseconds() {
    static LARGE_INTEGER freq = []() {
        LARGE_INTEGER f{};
        QueryPerformanceFrequency(&f);
        return f;
    }();
    LARGE_INTEGER counter{};
    QueryPerformanceCounter(&counter);
    if (freq.QuadPart <= 0) return static_cast<double>(GetTickCount64());
    return static_cast<double>(counter.QuadPart) * 1000.0 / static_cast<double>(freq.QuadPart);
}

std::wstring getExeDirectory() {
    std::vector<wchar_t> buf(MAX_PATH * 4, L'\0');
    DWORD len = GetModuleFileNameW(nullptr, buf.data(), static_cast<DWORD>(buf.size() - 1));
    if (len == 0) return L".";
    std::wstring full(buf.data(), len);
    size_t slash = full.find_last_of(L"\\/");
    if (slash == std::wstring::npos) return L".";
    return full.substr(0, slash);
}

std::wstring getParentDirectory(const std::wstring& dir) {
    size_t end = dir.size();
    while (end > 1 && (dir[end - 1] == L'\\' || dir[end - 1] == L'/')) --end;
    size_t slash = dir.find_last_of(L"\\/", end - 1);
    if (slash == std::wstring::npos) return dir;
    return dir.substr(0, slash);
}

bool fileExists(const std::wstring& path) {
    DWORD attrs = GetFileAttributesW(path.c_str());
    return attrs != INVALID_FILE_ATTRIBUTES && !(attrs & FILE_ATTRIBUTE_DIRECTORY);
}

bool readFileUtf8(const std::wstring& path, std::string& out) {
    HANDLE hFile = CreateFileW(
        path.c_str(), GENERIC_READ, FILE_SHARE_READ, nullptr,
        OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr
    );
    if (hFile == INVALID_HANDLE_VALUE) return false;

    LARGE_INTEGER fileSize{};
    if (!GetFileSizeEx(hFile, &fileSize) || fileSize.QuadPart <= 0 || fileSize.QuadPart > 8 * 1024 * 1024) {
        CloseHandle(hFile);
        return false;
    }

    out.resize(static_cast<size_t>(fileSize.QuadPart));
    DWORD totalRead = 0;
    while (totalRead < static_cast<DWORD>(fileSize.QuadPart)) {
        DWORD chunk = 0;
        if (!ReadFile(hFile, &out[totalRead], static_cast<DWORD>(fileSize.QuadPart) - totalRead, &chunk, nullptr) || chunk == 0) {
            CloseHandle(hFile);
            return false;
        }
        totalRead += chunk;
    }
    CloseHandle(hFile);
    return true;
}

bool findRigInCharactersRoot(const std::wstring& charsRoot, const std::wstring& preferredSlug, std::wstring& outCharDir, std::wstring& outRigPath) {
    if (!preferredSlug.empty()) {
        std::wstring dir = charsRoot + L"\\" + preferredSlug;
        std::wstring rig = dir + L"\\rig.json";
        if (fileExists(rig)) {
            outCharDir = dir;
            outRigPath = rig;
            return true;
        }
    }

    std::wstring pattern = charsRoot + L"\\*";
    WIN32_FIND_DATAW fd{};
    HANDLE hFind = FindFirstFileW(pattern.c_str(), &fd);
    if (hFind == INVALID_HANDLE_VALUE) return false;

    bool found = false;
    do {
        if ((fd.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) != 0) {
            std::wstring name(fd.cFileName);
            if (name != L"." && name != L"..") {
                std::wstring dir = charsRoot + L"\\" + name;
                std::wstring rig = dir + L"\\rig.json";
                if (fileExists(rig)) {
                    outCharDir = dir;
                    outRigPath = rig;
                    found = true;
                    break;
                }
            }
        }
    } while (FindNextFileW(hFind, &fd));

    FindClose(hFind);
    return found;
}

bool discoverCharacterPack(const std::wstring& requestedSlug, std::wstring& outCharDir, std::wstring& outRigPath) {
    const std::wstring exeDir = getExeDirectory();
    const std::wstring parentDir = getParentDirectory(exeDir);
    const std::wstring slug = requestedSlug.empty() ? L"xhs-gold-oc" : requestedSlug;

    if (findRigInCharactersRoot(exeDir + L"\\characters", slug, outCharDir, outRigPath)) return true;
    if (parentDir != exeDir && findRigInCharactersRoot(parentDir + L"\\characters", slug, outCharDir, outRigPath)) return true;
    return false;
}

HICON createChibiTrayIcon(bool& outOwnsIcon) {
    outOwnsIcon = false;
    Gdiplus::Bitmap bmp(32, 32, PixelFormat32bppPARGB);
    Gdiplus::Graphics g(&bmp);
    g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
    g.Clear(Gdiplus::Color(0, 0, 0, 0));

    // Warm golden badge circle
    Gdiplus::SolidBrush bgBrush(Gdiplus::Color(255, 255, 214, 88));
    Gdiplus::Pen borderPen(Gdiplus::Color(255, 59, 83, 123), 2.2f);
    g.FillEllipse(&bgBrush, 2.0f, 2.0f, 28.0f, 28.0f);
    g.DrawEllipse(&borderPen, 2.0f, 2.0f, 28.0f, 28.0f);

    // Cute chibi hair tuft accent
    Gdiplus::PointF tuft[3] = {{13.0f, 5.0f}, {17.0f, 1.0f}, {20.0f, 6.0f}};
    g.FillPolygon(&bgBrush, tuft, 3);

    // Chibi face & golden eyes
    Gdiplus::SolidBrush faceBrush(Gdiplus::Color(255, 255, 244, 232));
    g.FillEllipse(&faceBrush, 7.0f, 9.0f, 18.0f, 16.0f);

    Gdiplus::SolidBrush eyeBrush(Gdiplus::Color(255, 59, 83, 123));
    g.FillEllipse(&eyeBrush, 10.5f, 15.0f, 3.6f, 4.4f);
    g.FillEllipse(&eyeBrush, 17.9f, 15.0f, 3.6f, 4.4f);

    Gdiplus::SolidBrush glintBrush(Gdiplus::Color(255, 255, 232, 120));
    g.FillEllipse(&glintBrush, 11.4f, 15.7f, 1.6f, 1.6f);
    g.FillEllipse(&glintBrush, 18.8f, 15.7f, 1.6f, 1.6f);

    // Little smile
    Gdiplus::Pen smilePen(Gdiplus::Color(255, 196, 108, 108), 1.5f);
    g.DrawArc(&smilePen, 13.5f, 18.2f, 5.0f, 3.5f, 15.0f, 150.0f);

    HICON hIcon = nullptr;
    if (bmp.GetHICON(&hIcon) == Gdiplus::Ok && hIcon != nullptr) {
        outOwnsIcon = true;
        return hIcon;
    }
    return LoadIconW(nullptr, IDI_APPLICATION);
}

struct AppState {
    HWND hwnd = nullptr;
    HINSTANCE hInstance = nullptr;

    chibi::ChibiPhysics physics;
    chibi::ChibiRenderer renderer;

    // Offscreen 32bpp top-down DIB for UpdateLayeredWindow
    HDC memDC = nullptr;
    HBITMAP dibBmp = nullptr;
    HBITMAP oldBmp = nullptr;
    void* dibBits = nullptr;
    int bufW = 0;
    int bufH = 0;

    // Window geometry & interaction state
    int winX = 100;
    int winY = 100;
    double userScale = 1.0;
    double dpiScale = 1.0;
    bool visible = true;
    bool clickThrough = false;

    bool isDragging = false;
    bool dragMoved = false;
    POINT dragStartCursor{};
    POINT dragStartWin{};

    // Adaptive timer state
    UINT currentTimerMs = 0;
    double lastTickMs = 0.0;

    // Tray icon
    NOTIFYICONDATAW nid{};
    HICON trayIcon = nullptr;
    bool ownsTrayIcon = false;
    bool trayAdded = false;

    void destroyBuffer() {
        if (memDC && oldBmp) {
            SelectObject(memDC, oldBmp);
            oldBmp = nullptr;
        }
        if (dibBmp) {
            DeleteObject(dibBmp);
            dibBmp = nullptr;
            dibBits = nullptr;
        }
        if (memDC) {
            DeleteDC(memDC);
            memDC = nullptr;
        }
        bufW = 0;
        bufH = 0;
    }

    bool ensureBuffer(int w, int h) {
        w = std::max(64, w);
        h = std::max(64, h);
        if (dibBmp && bufW == w && bufH == h) return true;
        destroyBuffer();

        HDC screenDC = GetDC(nullptr);
        memDC = CreateCompatibleDC(screenDC);
        ReleaseDC(nullptr, screenDC);
        if (!memDC) return false;

        BITMAPINFO bmi{};
        bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
        bmi.bmiHeader.biWidth = w;
        bmi.bmiHeader.biHeight = -h; // top-down 32bpp DIB
        bmi.bmiHeader.biPlanes = 1;
        bmi.bmiHeader.biBitCount = 32;
        bmi.bmiHeader.biCompression = BI_RGB;

        dibBmp = CreateDIBSection(memDC, &bmi, DIB_RGB_COLORS, &dibBits, nullptr, 0);
        if (!dibBmp || !dibBits) {
            destroyBuffer();
            return false;
        }
        oldBmp = static_cast<HBITMAP>(SelectObject(memDC, dibBmp));
        bufW = w;
        bufH = h;
        return true;
    }

    void computeTargetWindowSize(int& outW, int& outH) const {
        const double totalScale = userScale * dpiScale;
        outW = std::max(64, static_cast<int>(std::round(physics.rig.canvasWidth * totalScale)));
        outH = std::max(64, static_cast<int>(std::round(physics.rig.canvasHeight * totalScale)));
    }

    void placeDefaultPosition() {
        int w = 360;
        int h = 320;
        computeTargetWindowSize(w, h);
        RECT workArea{};
        if (!SystemParametersInfoW(SPI_GETWORKAREA, 0, &workArea, 0)) {
            workArea.left = 0;
            workArea.top = 0;
            workArea.right = GetSystemMetrics(SM_CXSCREEN);
            workArea.bottom = GetSystemMetrics(SM_CYSCREEN);
        }
        const int margin = static_cast<int>(std::round(24.0 * dpiScale));
        winX = workArea.right - w - margin;
        winY = workArea.bottom - h - margin;
    }

    void updateTimerRate(bool forceActive = false) {
        if (!hwnd) return;
        if (!visible) {
            if (currentTimerMs != 0) {
                KillTimer(hwnd, kTimerFrame);
                currentTimerMs = 0;
            }
            return;
        }
        const double now = nowMilliseconds();
        const bool idle = !forceActive && physics.isIdle(now);
        const UINT desired = idle ? kIdleFrameMs : kActiveFrameMs;
        if (desired != currentTimerMs) {
            SetTimer(hwnd, kTimerFrame, desired, nullptr);
            currentTimerMs = desired;
        }
    }

    void applyClickThroughStyle() {
        if (!hwnd) return;
        LONG_PTR ex = GetWindowLongPtrW(hwnd, GWL_EXSTYLE);
        if (clickThrough) {
            ex |= WS_EX_TRANSPARENT;
        } else {
            ex &= ~WS_EX_TRANSPARENT;
        }
        SetWindowLongPtrW(hwnd, GWL_EXSTYLE, ex);
        SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_FRAMECHANGED);
    }

    void presentFrame(double nowMs) {
        if (!hwnd || !visible) return;
        int targetW = 0;
        int targetH = 0;
        computeTargetWindowSize(targetW, targetH);
        if (!ensureBuffer(targetW, targetH)) return;

        renderer.renderToDIB(dibBits, bufW, bufH, physics, nowMs);

        HDC screenDC = GetDC(nullptr);
        if (!screenDC) return;
        POINT ptDst{winX, winY};
        SIZE szWnd{bufW, bufH};
        POINT ptSrc{0, 0};
        BLENDFUNCTION blend{};
        blend.BlendOp = AC_SRC_OVER;
        blend.BlendFlags = 0;
        blend.SourceConstantAlpha = 255;
        blend.AlphaFormat = AC_SRC_ALPHA;

        UpdateLayeredWindow(hwnd, screenDC, &ptDst, &szWnd, memDC, &ptSrc, 0, &blend, ULW_ALPHA);
        ReleaseDC(nullptr, screenDC);
    }

    void addOrRestoreTrayIcon() {
        if (!hwnd) return;
        nid = {};
        nid.cbSize = sizeof(NOTIFYICONDATAW);
        nid.hWnd = hwnd;
        nid.uID = 1;
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
        nid.uCallbackMessage = kWmTrayIcon;
        nid.hIcon = trayIcon;
        std::wstring tip = chibi::utf8ToWide(physics.rig.name.empty() ? "Q版桌宠" : physics.rig.name);
        tip += L" · 桌宠（右键菜单）";
        wcsncpy(nid.szTip, tip.c_str(), (sizeof(nid.szTip) / sizeof(nid.szTip[0])) - 1);

        if (!Shell_NotifyIconW(NIM_ADD, &nid)) {
            Shell_NotifyIconW(NIM_MODIFY, &nid);
        }
        trayAdded = true;
    }

    void removeTrayIcon() {
        if (trayAdded && hwnd) {
            Shell_NotifyIconW(NIM_DELETE, &nid);
            trayAdded = false;
        }
    }

    void showContextMenu(POINT screenPt) {
        HMENU menu = CreatePopupMenu();
        if (!menu) return;

        AppendMenuW(menu, MF_STRING, kIdmToggleVisible, visible ? L"隐藏桌宠" : L"显示桌宠");
        AppendMenuW(menu, MF_STRING | (clickThrough ? MF_CHECKED : MF_UNCHECKED), kIdmToggleClickThrough, L"鼠标穿透");

        if (!physics.rig.accessories.empty()) {
            AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
            for (size_t i = 0; i < physics.rig.accessories.size(); ++i) {
                const auto& acc = physics.rig.accessories[i];
                const bool enabled = physics.isAccessoryEnabled(acc.id);
                std::wstring label = chibi::utf8ToWide(acc.label);
                AppendMenuW(
                    menu,
                    MF_STRING | (enabled ? MF_CHECKED : MF_UNCHECKED),
                    kIdmAccBase + static_cast<UINT>(i),
                    label.c_str()
                );
            }
        }

        AppendMenuW(menu, MF_SEPARATOR, 0, nullptr);
        AppendMenuW(menu, MF_STRING, kIdmResetPosSize, L"重置位置与大小");
        AppendMenuW(menu, MF_STRING, kIdmQuit, L"退出");

        SetForegroundWindow(hwnd);
        TrackPopupMenuEx(menu, TPM_RIGHTBUTTON | TPM_LEFTALIGN | TPM_BOTTOMALIGN, screenPt.x, screenPt.y, hwnd, nullptr);
        PostMessageW(hwnd, WM_NULL, 0, 0);
        DestroyMenu(menu);
    }

    void registerRawInput() {
        RAWINPUTDEVICE devs[2]{};
        // Keyboard (global passive listener, in-memory only)
        devs[0].usUsagePage = 0x01;
        devs[0].usUsage = 0x06;
        devs[0].dwFlags = RIDEV_INPUTSINK;
        devs[0].hwndTarget = hwnd;
        // Mouse (global passive listener, in-memory only)
        devs[1].usUsagePage = 0x01;
        devs[1].usUsage = 0x02;
        devs[1].dwFlags = RIDEV_INPUTSINK;
        devs[1].hwndTarget = hwnd;
        RegisterRawInputDevices(devs, 2, sizeof(RAWINPUTDEVICE));
    }

    void handleRawInput(HRAWINPUT hRawInput) {
        UINT size = 0;
        if (GetRawInputData(hRawInput, RID_INPUT, nullptr, &size, sizeof(RAWINPUTHEADER)) != 0 || size == 0) {
            return;
        }
        std::vector<BYTE> buffer(size);
        if (GetRawInputData(hRawInput, RID_INPUT, buffer.data(), &size, sizeof(RAWINPUTHEADER)) != size) {
            return;
        }

        const auto* raw = reinterpret_cast<const RAWINPUT*>(buffer.data());
        const double now = nowMilliseconds();

        if (raw->header.dwType == RIM_TYPEKEYBOARD) {
            const RAWKEYBOARD& kb = raw->data.keyboard;
            const bool isBreak = (kb.Flags & RI_KEY_BREAK) != 0;
            if (!isBreak && kb.VKey != 0xFF) {
                const chibi::KeyMapping km = chibi::vkToDomCode(kb.VKey, kb.MakeCode, kb.Flags);
                physics.triggerKeyPress(km.code, km.label, now);
                updateTimerRate(true);
            }
        } else if (raw->header.dwType == RIM_TYPEMOUSE) {
            const RAWMOUSE& m = raw->data.mouse;
            const USHORT bf = m.usButtonFlags;
            if (!isDragging) {
                if ((bf & RI_MOUSE_LEFT_BUTTON_DOWN) || (bf & RI_MOUSE_RIGHT_BUTTON_DOWN)) {
                    physics.onMouseButton(true, now);
                    updateTimerRate(true);
                } else if ((bf & RI_MOUSE_LEFT_BUTTON_UP) || (bf & RI_MOUSE_RIGHT_BUTTON_UP)) {
                    physics.onMouseButton(false, now);
                    updateTimerRate(true);
                }
            }
            if (m.lLastX != 0 || m.lLastY != 0) {
                physics.markActive(now);
                updateTimerRate(true);
            }
        }
    }

    void tickFrame() {
        if (!visible) return;
        const double now = nowMilliseconds();
        const double dtSec = (lastTickMs > 0.0) ? ((now - lastTickMs) / 1000.0) : (1.0 / 60.0);
        lastTickMs = now;

        // Sample global cursor position for head/eye tracking, shake dizzy, and head petting
        POINT pt{};
        if (GetCursorPos(&pt)) {
            int curW = std::max(64, bufW);
            int curH = std::max(64, bufH);
            const double centerX = static_cast<double>(winX) + static_cast<double>(curW) * 0.5;
            const double centerY = static_cast<double>(winY) + static_cast<double>(curH) * 0.44;
            const double spanX = std::max(static_cast<double>(curW) * 1.35, 340.0 * dpiScale);
            const double spanY = std::max(static_cast<double>(curH) * 1.35, 300.0 * dpiScale);

            const double nx = chibi::clampVal((static_cast<double>(pt.x) - centerX) / spanX, -1.0, 1.0);
            const double ny = chibi::clampVal((static_cast<double>(pt.y) - centerY) / spanY, -1.0, 1.0);
            const double screenXLogical = static_cast<double>(pt.x) / std::max(0.5, dpiScale);

            const bool insideWin =
                pt.x >= winX && pt.x <= (winX + curW) &&
                pt.y >= winY && pt.y <= (winY + curH);
            const double localX = insideWin
                ? ((static_cast<double>(pt.x - winX) / static_cast<double>(curW)) * physics.rig.canvasWidth)
                : 0.0;
            const double localY = insideWin
                ? ((static_cast<double>(pt.y - winY) / static_cast<double>(curH)) * physics.rig.canvasHeight)
                : 0.0;

            physics.onCursorSample(
                screenXLogical, nx, ny,
                insideWin, localX, localY,
                !isDragging && !clickThrough,
                now
            );
        }

        physics.step(dtSec, now);
        presentFrame(now);
        updateTimerRate(false);
    }

    void handleMenuCommand(UINT cmdId) {
        const double now = nowMilliseconds();
        if (cmdId == kIdmToggleVisible) {
            visible = !visible;
            if (visible) {
                ShowWindow(hwnd, SW_SHOWNOACTIVATE);
                SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE);
                physics.markActive(now);
                lastTickMs = now;
                presentFrame(now);
                updateTimerRate(true);
            } else {
                ShowWindow(hwnd, SW_HIDE);
                updateTimerRate(false);
            }
            return;
        }
        if (cmdId == kIdmToggleClickThrough) {
            clickThrough = !clickThrough;
            applyClickThroughStyle();
            return;
        }
        if (cmdId == kIdmResetPosSize) {
            userScale = 1.0;
            dpiScale = static_cast<double>(getWindowDpiSafe(hwnd)) / 96.0;
            placeDefaultPosition();
            if (!visible) {
                visible = true;
                ShowWindow(hwnd, SW_SHOWNOACTIVATE);
            }
            physics.markActive(now);
            presentFrame(now);
            updateTimerRate(true);
            return;
        }
        if (cmdId == kIdmQuit) {
            DestroyWindow(hwnd);
            return;
        }
        if (cmdId >= kIdmAccBase && cmdId < kIdmAccBase + static_cast<UINT>(physics.rig.accessories.size())) {
            const size_t idx = static_cast<size_t>(cmdId - kIdmAccBase);
            physics.toggleAccessory(physics.rig.accessories[idx].id, now);
            presentFrame(now);
            updateTimerRate(true);
        }
    }
};

LRESULT CALLBACK wndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    auto* app = reinterpret_cast<AppState*>(GetWindowLongPtrW(hwnd, GWLP_USERDATA));

    if (g_wmTaskbarCreated != 0 && msg == g_wmTaskbarCreated && app) {
        app->addOrRestoreTrayIcon();
        return 0;
    }

    switch (msg) {
        case WM_NCCREATE: {
            auto* cs = reinterpret_cast<CREATESTRUCTW*>(lParam);
            SetWindowLongPtrW(hwnd, GWLP_USERDATA, reinterpret_cast<LONG_PTR>(cs->lpCreateParams));
            return TRUE;
        }
        case WM_ERASEBKGND:
            return 1;

        case WM_TIMER:
            if (app && wParam == kTimerFrame) {
                app->tickFrame();
                return 0;
            }
            break;

        case WM_INPUT:
            if (app) {
                app->handleRawInput(reinterpret_cast<HRAWINPUT>(lParam));
                return 0;
            }
            break;

        case WM_LBUTTONDOWN:
            if (app) {
                GetCursorPos(&app->dragStartCursor);
                app->dragStartWin.x = app->winX;
                app->dragStartWin.y = app->winY;
                app->isDragging = true;
                app->dragMoved = false;
                SetCapture(hwnd);
                return 0;
            }
            break;

        case WM_MOUSEMOVE:
            if (app && app->isDragging) {
                POINT cur{};
                GetCursorPos(&cur);
                const int dx = cur.x - app->dragStartCursor.x;
                const int dy = cur.y - app->dragStartCursor.y;
                if (std::abs(dx) >= 4 || std::abs(dy) >= 4) {
                    app->dragMoved = true;
                }
                app->winX = app->dragStartWin.x + dx;
                app->winY = app->dragStartWin.y + dy;
                SetWindowPos(hwnd, HWND_TOPMOST, app->winX, app->winY, 0, 0, SWP_NOSIZE | SWP_NOACTIVATE);
                return 0;
            }
            break;

        case WM_LBUTTONUP:
            if (app && app->isDragging) {
                const bool wasMoved = app->dragMoved;
                app->isDragging = false;
                app->dragMoved = false;
                if (GetCapture() == hwnd) ReleaseCapture();
                if (!wasMoved) {
                    const int cx = GET_X_LPARAM(lParam);
                    const int cy = GET_Y_LPARAM(lParam);
                    if (app->bufW > 0 && app->bufH > 0) {
                        const double lx = (static_cast<double>(cx) / static_cast<double>(app->bufW)) * app->physics.rig.canvasWidth;
                        const double ly = (static_cast<double>(cy) / static_cast<double>(app->bufH)) * app->physics.rig.canvasHeight;
                        if (chibi::isInPetZone(app->physics.rig.petZone, lx, ly)) {
                            app->physics.triggerPet(1600.0, nowMilliseconds());
                            app->updateTimerRate(true);
                        }
                    }
                }
                return 0;
            }
            break;

        case WM_CAPTURECHANGED:
            if (app) {
                app->isDragging = false;
                app->dragMoved = false;
            }
            return 0;

        case WM_LBUTTONDBLCLK:
            if (app) {
                app->physics.triggerPet(1800.0, nowMilliseconds());
                app->updateTimerRate(true);
                return 0;
            }
            break;

        case WM_MOUSEWHEEL:
            if (app) {
                const short delta = GET_WHEEL_DELTA_WPARAM(wParam);
                const double steps = static_cast<double>(delta) / 120.0;
                const double oldScale = app->userScale;
                const double nextScale = chibi::clampVal(oldScale * std::pow(1.08, steps), kMinUserScale, kMaxUserScale);
                if (std::abs(nextScale - oldScale) > 1e-4) {
                    int oldW = 0, oldH = 0;
                    app->computeTargetWindowSize(oldW, oldH);
                    const double centerX = static_cast<double>(app->winX) + static_cast<double>(oldW) * 0.5;
                    const double centerY = static_cast<double>(app->winY) + static_cast<double>(oldH) * 0.5;

                    app->userScale = nextScale;
                    int newW = 0, newH = 0;
                    app->computeTargetWindowSize(newW, newH);
                    app->winX = static_cast<int>(std::round(centerX - static_cast<double>(newW) * 0.5));
                    app->winY = static_cast<int>(std::round(centerY - static_cast<double>(newH) * 0.5));

                    const double now = nowMilliseconds();
                    app->physics.markActive(now);
                    app->presentFrame(now);
                    app->updateTimerRate(true);
                }
                return 0;
            }
            break;

        case WM_RBUTTONUP:
            if (app) {
                POINT pt{};
                GetCursorPos(&pt);
                app->showContextMenu(pt);
                return 0;
            }
            break;

        case WM_DPICHANGED:
            if (app) {
                const UINT newDpi = HIWORD(wParam);
                if (newDpi >= 48 && newDpi <= 480) {
                    app->dpiScale = static_cast<double>(newDpi) / 96.0;
                    const double now = nowMilliseconds();
                    app->presentFrame(now);
                }
                return 0;
            }
            break;

        case kWmTrayIcon:
            if (app) {
                const UINT ev = static_cast<UINT>(LOWORD(lParam));
                if (ev == WM_RBUTTONUP || ev == WM_CONTEXTMENU) {
                    POINT pt{};
                    GetCursorPos(&pt);
                    app->showContextMenu(pt);
                } else if (ev == WM_LBUTTONUP || ev == WM_LBUTTONDBLCLK) {
                    app->handleMenuCommand(kIdmToggleVisible);
                }
                return 0;
            }
            break;

        case WM_COMMAND:
            if (app) {
                app->handleMenuCommand(LOWORD(wParam));
                return 0;
            }
            break;

        case WM_DESTROY:
            if (app) {
                if (app->currentTimerMs != 0) {
                    KillTimer(hwnd, kTimerFrame);
                    app->currentTimerMs = 0;
                }
                app->removeTrayIcon();
                app->destroyBuffer();
                if (app->trayIcon && app->ownsTrayIcon) {
                    DestroyIcon(app->trayIcon);
                }
                app->trayIcon = nullptr;
                app->ownsTrayIcon = false;
            }
            PostQuitMessage(0);
            return 0;

        default:
            break;
    }

    return DefWindowProcW(hwnd, msg, wParam, lParam);
}

std::wstring parseRequestedSlug() {
    int argc = 0;
    LPWSTR* argv = CommandLineToArgvW(GetCommandLineW(), &argc);
    std::wstring slug;
    if (argv) {
        for (int i = 1; i + 1 < argc; ++i) {
            if (wcscmp(argv[i], L"--char") == 0) {
                slug = argv[i + 1];
                break;
            }
        }
        LocalFree(argv);
    }
    return slug;
}

} // namespace

int WINAPI wWinMain(HINSTANCE hInstance, HINSTANCE /*hPrevInstance*/, LPWSTR /*lpCmdLine*/, int /*nCmdShow*/) {
    enableBestDpiAwareness();

    Gdiplus::GdiplusStartupInput gdiplusInput{};
    ULONG_PTR gdiplusToken = 0;
    if (Gdiplus::GdiplusStartup(&gdiplusToken, &gdiplusInput, nullptr) != Gdiplus::Ok) {
        MessageBoxW(nullptr, L"无法初始化 GDI+ 图形引擎。", L"ChibiPet", MB_OK | MB_ICONERROR);
        return 1;
    }

    std::wstring charDir;
    std::wstring rigPath;
    if (!discoverCharacterPack(parseRequestedSlug(), charDir, rigPath)) {
        MessageBoxW(
            nullptr,
            L"未找到角色资源文件（characters/*/rig.json）。\n\n请先将压缩包内的全部文件解压到同一个文件夹后，再双击 ChibiPet.exe 运行。",
            L"ChibiPet",
            MB_OK | MB_ICONWARNING
        );
        Gdiplus::GdiplusShutdown(gdiplusToken);
        return 1;
    }

    std::string rigJson;
    if (!readFileUtf8(rigPath, rigJson)) {
        MessageBoxW(nullptr, L"读取 rig.json 失败，请检查文件完整性。", L"ChibiPet", MB_OK | MB_ICONERROR);
        Gdiplus::GdiplusShutdown(gdiplusToken);
        return 1;
    }

    chibi::RigSpec rig;
    std::string parseErr;
    if (!chibi::parseChibiRigJson(rigJson, rig, parseErr)) {
        std::wstring msg = L"解析 rig.json 失败：" + chibi::utf8ToWide(parseErr);
        MessageBoxW(nullptr, msg.c_str(), L"ChibiPet", MB_OK | MB_ICONERROR);
        Gdiplus::GdiplusShutdown(gdiplusToken);
        return 1;
    }

    AppState app;
    app.hInstance = hInstance;
    const double startMs = nowMilliseconds();
    app.physics.init(rig, startMs, static_cast<uint32_t>(GetTickCount64() & 0xFFFFFFFFu));
    app.physics.step(1.0 / 60.0, startMs);

    if (!app.renderer.loadAssets(charDir, rig)) {
        MessageBoxW(
            nullptr,
            L"无法加载角色图层 PNG，请确认 characters/ 目录完整解压。",
            L"ChibiPet",
            MB_OK | MB_ICONERROR
        );
        Gdiplus::GdiplusShutdown(gdiplusToken);
        return 1;
    }

    g_wmTaskbarCreated = RegisterWindowMessageW(L"TaskbarCreated");

    WNDCLASSEXW wc{};
    wc.cbSize = sizeof(WNDCLASSEXW);
    wc.style = CS_DBLCLKS;
    wc.lpfnWndProc = wndProc;
    wc.hInstance = hInstance;
    wc.hCursor = LoadCursorW(nullptr, IDC_ARROW);
    wc.lpszClassName = L"KuroChibiPetWindowClass";
    if (!RegisterClassExW(&wc)) {
        Gdiplus::GdiplusShutdown(gdiplusToken);
        return 1;
    }

    app.dpiScale = static_cast<double>(getWindowDpiSafe(nullptr)) / 96.0;
    app.placeDefaultPosition();
    int initW = 360;
    int initH = 320;
    app.computeTargetWindowSize(initW, initH);

    app.hwnd = CreateWindowExW(
        WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
        wc.lpszClassName,
        L"ChibiPet",
        WS_POPUP,
        app.winX,
        app.winY,
        initW,
        initH,
        nullptr,
        nullptr,
        hInstance,
        &app
    );
    if (!app.hwnd) {
        Gdiplus::GdiplusShutdown(gdiplusToken);
        return 1;
    }

    // Refine DPI scale using actual monitor DPI
    app.dpiScale = static_cast<double>(getWindowDpiSafe(app.hwnd)) / 96.0;
    app.placeDefaultPosition();

    app.trayIcon = createChibiTrayIcon(app.ownsTrayIcon);
    app.addOrRestoreTrayIcon();
    app.registerRawInput();

    app.lastTickMs = nowMilliseconds();
    app.presentFrame(app.lastTickMs);
    ShowWindow(app.hwnd, SW_SHOWNOACTIVATE);
    app.updateTimerRate(true);

    MSG msg{};
    while (GetMessageW(&msg, nullptr, 0, 0) > 0) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }

    Gdiplus::GdiplusShutdown(gdiplusToken);
    return static_cast<int>(msg.wParam);
}
