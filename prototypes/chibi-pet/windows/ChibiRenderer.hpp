#pragma once

#ifndef NOMINMAX
#define NOMINMAX
#endif
#include <windows.h>
#include <gdiplus.h>

#include "ChibiPhysics.hpp"

#include <algorithm>
#include <cmath>
#include <cstring>
#include <map>
#include <memory>
#include <string>
#include <vector>

namespace chibi {

inline std::wstring utf8ToWide(const std::string& utf8) {
    if (utf8.empty()) return L"";
    int needed = MultiByteToWideChar(CP_UTF8, 0, utf8.data(), static_cast<int>(utf8.size()), nullptr, 0);
    if (needed <= 0) return L"";
    std::wstring out(static_cast<size_t>(needed), L'\0');
    MultiByteToWideChar(CP_UTF8, 0, utf8.data(), static_cast<int>(utf8.size()), &out[0], needed);
    return out;
}

inline Gdiplus::Color toGdiColor(const ColorRGBA& c, double alphaScale = 1.0) {
    const double a = clampVal(static_cast<double>(c.a) * alphaScale, 0.0, 255.0);
    return Gdiplus::Color(static_cast<BYTE>(std::round(a)), c.r, c.g, c.b);
}

inline Gdiplus::REAL radToDegF(double rad) {
    return static_cast<Gdiplus::REAL>(rad * (180.0 / kPi));
}

inline void addRoundedRectPath(Gdiplus::GraphicsPath& path, float x, float y, float w, float h, float r) {
    const float rad = std::min(r, std::min(w * 0.5f, h * 0.5f));
    if (rad <= 0.1f) {
        path.AddRectangle(Gdiplus::RectF(x, y, w, h));
        return;
    }
    const float d = rad * 2.0f;
    path.AddArc(x, y, d, d, 180.0f, 90.0f);
    path.AddArc(x + w - d, y, d, d, 270.0f, 90.0f);
    path.AddArc(x + w - d, y + h - d, d, d, 0.0f, 90.0f);
    path.AddArc(x, y + h - d, d, d, 90.0f, 90.0f);
    path.CloseFigure();
}

// Loads a PNG file and bakes it into an in-memory premultiplied 32bppPARGB bitmap
// so source files are not locked and scaled/rotated edges have zero white/black halos.
inline std::unique_ptr<Gdiplus::Bitmap> loadPremultipliedPng(const std::wstring& fullPath) {
    std::unique_ptr<Gdiplus::Bitmap> src(Gdiplus::Bitmap::FromFile(fullPath.c_str(), FALSE));
    if (!src || src->GetLastStatus() != Gdiplus::Ok) {
        return nullptr;
    }
    const UINT w = src->GetWidth();
    const UINT h = src->GetHeight();
    if (w == 0 || h == 0) {
        return nullptr;
    }

    auto dst = std::make_unique<Gdiplus::Bitmap>(static_cast<INT>(w), static_cast<INT>(h), PixelFormat32bppPARGB);
    if (!dst || dst->GetLastStatus() != Gdiplus::Ok) {
        return nullptr;
    }

    Gdiplus::Rect rect(0, 0, static_cast<INT>(w), static_cast<INT>(h));
    Gdiplus::BitmapData srcData{};
    Gdiplus::BitmapData dstData{};
    if (src->LockBits(&rect, Gdiplus::ImageLockModeRead, PixelFormat32bppARGB, &srcData) != Gdiplus::Ok) {
        return nullptr;
    }
    if (dst->LockBits(&rect, Gdiplus::ImageLockModeWrite, PixelFormat32bppPARGB, &dstData) != Gdiplus::Ok) {
        src->UnlockBits(&srcData);
        return nullptr;
    }

    const auto* srcRows = static_cast<const uint8_t*>(srcData.Scan0);
    auto* dstRows = static_cast<uint8_t*>(dstData.Scan0);
    for (UINT y = 0; y < h; ++y) {
        const uint8_t* sp = srcRows + static_cast<ptrdiff_t>(y) * srcData.Stride;
        uint8_t* dp = dstRows + static_cast<ptrdiff_t>(y) * dstData.Stride;
        for (UINT x = 0; x < w; ++x) {
            const uint32_t b = sp[0];
            const uint32_t g = sp[1];
            const uint32_t r = sp[2];
            const uint32_t a = sp[3];
            if (a == 0) {
                dp[0] = 0;
                dp[1] = 0;
                dp[2] = 0;
                dp[3] = 0;
            } else if (a == 255) {
                dp[0] = static_cast<uint8_t>(b);
                dp[1] = static_cast<uint8_t>(g);
                dp[2] = static_cast<uint8_t>(r);
                dp[3] = 255;
            } else {
                dp[0] = static_cast<uint8_t>((b * a + 127u) / 255u);
                dp[1] = static_cast<uint8_t>((g * a + 127u) / 255u);
                dp[2] = static_cast<uint8_t>((r * a + 127u) / 255u);
                dp[3] = static_cast<uint8_t>(a);
            }
            sp += 4;
            dp += 4;
        }
    }

    dst->UnlockBits(&dstData);
    src->UnlockBits(&srcData);
    return dst;
}

class ChibiRenderer {
public:
    bool loadAssets(const std::wstring& charDir, const RigSpec& rig) {
        layers_.clear();
        expressions_.clear();
        accessories_.clear();

        auto joinPath = [&](const std::string& relUtf8) -> std::wstring {
            std::wstring rel = utf8ToWide(relUtf8);
            for (wchar_t& ch : rel) {
                if (ch == L'/') ch = L'\\';
            }
            if (!charDir.empty() && charDir.back() != L'\\' && charDir.back() != L'/') {
                return charDir + L"\\" + rel;
            }
            return charDir + rel;
        };

        int loadedCount = 0;
        for (const auto& kv : rig.layers) {
            auto bmp = loadPremultipliedPng(joinPath(kv.second));
            if (bmp) {
                layers_[kv.first] = std::move(bmp);
                ++loadedCount;
            }
        }
        for (const auto& kv : rig.expressions) {
            auto bmp = loadPremultipliedPng(joinPath(kv.second));
            if (bmp) {
                expressions_[kv.first] = std::move(bmp);
                ++loadedCount;
            }
        }
        for (const auto& acc : rig.accessories) {
            auto bmp = loadPremultipliedPng(joinPath(acc.file));
            if (bmp) {
                accessories_[acc.id] = std::move(bmp);
            }
        }

        imgAttr_.SetWrapMode(Gdiplus::WrapModeTileFlipXY);
        return loadedCount > 0;
    }

    void renderToDIB(void* dibBits, int bufW, int bufH, const ChibiPhysics& phys, double nowMs) const {
        if (!dibBits || bufW <= 0 || bufH <= 0) return;

        std::memset(dibBits, 0, static_cast<size_t>(bufW) * static_cast<size_t>(bufH) * 4u);

        Gdiplus::Bitmap surface(
            bufW, bufH, bufW * 4, PixelFormat32bppPARGB, static_cast<BYTE*>(dibBits)
        );
        Gdiplus::Graphics g(&surface);
        g.SetSmoothingMode(Gdiplus::SmoothingModeAntiAlias);
        g.SetInterpolationMode(Gdiplus::InterpolationModeHighQualityBicubic);
        g.SetPixelOffsetMode(Gdiplus::PixelOffsetModeHighQuality);
        g.SetCompositingMode(Gdiplus::CompositingModeSourceOver);
        g.SetCompositingQuality(Gdiplus::CompositingQualityHighQuality);
        g.SetTextRenderingHint(Gdiplus::TextRenderingHintAntiAlias);

        const RigSpec& rig = phys.rig;
        const float W = static_cast<float>(rig.canvasWidth);
        const float H = static_cast<float>(rig.canvasHeight);
        const float scaleX = static_cast<float>(bufW) / W;
        const float scaleY = static_cast<float>(bufH) / H;
        g.ScaleTransform(scaleX, scaleY);

        const ParallaxConfig& p = rig.parallax;
        const Anchors& anc = rig.anchors;

        const double yaw = phys.headYaw.v;
        const double pitch = phys.headPitch.v;
        const double shiftX = yaw * p.maxHeadShiftX;
        const double shiftY = pitch * p.maxHeadShiftY;
        const double tiltRad = (yaw * p.maxHeadTiltDeg + phys.dizzy.v * std::sin(nowMs * 0.014) * 6.5) * kPi / 180.0;
        const double hairSwayPx = phys.hairSway.v * 5.2;

        const double breathY = std::sin(phys.breathPhase) * 1.45;
        const double squash = clampVal(phys.bodySquash.v, -0.35, 0.45);
        const double happyHop = phys.happyBounce.v * 3.8;
        const double bodySy = 1.0 - squash * 0.045 + std::sin(phys.breathPhase) * 0.009;
        const double bodySx = 1.0 + squash * 0.032;
        const double headOffsetY = breathY * 1.15 - happyHop + squash * 3.6;

        auto drawImageFull = [&](Gdiplus::Bitmap* img, float ox = 0.0f, float oy = 0.0f) {
            if (!img) return;
            Gdiplus::RectF dest(ox, oy, W, H);
            g.DrawImage(
                img, dest, 0.0f, 0.0f,
                static_cast<Gdiplus::REAL>(img->GetWidth()),
                static_cast<Gdiplus::REAL>(img->GetHeight()),
                Gdiplus::UnitPixel, &imgAttr_
            );
        };

        auto drawHeadLayer = [&](Gdiplus::Bitmap* img, double parallaxFactor, double extraX = 0.0, double extraY = 0.0, double extraTiltRad = 0.0) {
            if (!img) return;
            Gdiplus::GraphicsState st = g.Save();
            g.TranslateTransform(
                static_cast<Gdiplus::REAL>(anc.neck.x + shiftX * parallaxFactor + extraX),
                static_cast<Gdiplus::REAL>(anc.neck.y + shiftY * parallaxFactor + headOffsetY + extraY)
            );
            g.RotateTransform(radToDegF(tiltRad + extraTiltRad));
            g.TranslateTransform(
                static_cast<Gdiplus::REAL>(-anc.neck.x),
                static_cast<Gdiplus::REAL>(-anc.neck.y)
            );
            drawImageFull(img);
            g.Restore(st);
        };

        auto drawAccessoriesSlot = [&](const char* slotName) {
            for (const auto& acc : rig.accessories) {
                if (acc.zSlot != slotName) continue;
                if (!phys.isAccessoryEnabled(acc.id)) continue;
                Gdiplus::Bitmap* img = findAccessory(acc.id);
                if (!img) continue;

                const double pf = acc.hasParallaxFactor ? acc.parallaxFactor : 1.0;
                const double sf = acc.hasSwayFactor ? acc.swayFactor : 0.3;

                Gdiplus::GraphicsState st = g.Save();
                if (acc.zSlot == "behindBackHair" || acc.zSlot == "betweenBackHairAndBody") {
                    const double flutter = std::sin(phys.breathPhase * 1.5) * 0.03 * sf;
                    g.TranslateTransform(
                        static_cast<Gdiplus::REAL>(anc.neck.x + shiftX * pf),
                        static_cast<Gdiplus::REAL>(anc.neck.y + 12.0 + breathY * 1.1)
                    );
                    g.ScaleTransform(
                        static_cast<Gdiplus::REAL>(1.0 + std::sin(phys.breathPhase * 1.5) * 0.022),
                        static_cast<Gdiplus::REAL>(1.0 - flutter)
                    );
                    g.RotateTransform(radToDegF(tiltRad * 0.28));
                    g.TranslateTransform(
                        static_cast<Gdiplus::REAL>(-anc.neck.x),
                        static_cast<Gdiplus::REAL>(-(anc.neck.y + 12.0))
                    );
                    drawImageFull(img);
                } else {
                    const double frontPf = acc.hasParallaxFactor ? acc.parallaxFactor : p.frontHair;
                    const double swayWeight = acc.hasSwayFactor ? acc.swayFactor : 1.0;
                    g.TranslateTransform(
                        static_cast<Gdiplus::REAL>(anc.neck.x + shiftX * frontPf + hairSwayPx * swayWeight),
                        static_cast<Gdiplus::REAL>(anc.neck.y + shiftY * frontPf + headOffsetY)
                    );
                    g.RotateTransform(radToDegF(tiltRad + phys.hairSway.v * 0.022 * swayWeight));
                    g.TranslateTransform(
                        static_cast<Gdiplus::REAL>(-anc.neck.x),
                        static_cast<Gdiplus::REAL>(-anc.neck.y)
                    );
                    drawImageFull(img);
                }
                g.Restore(st);
            }
        };

        // 1. Accessories behind back hair (e.g. wings)
        drawAccessoriesSlot("behindBackHair");

        // 2. Back hair (reverse parallax + sway lag)
        drawHeadLayer(findLayer("backHair"), p.backHair, hairSwayPx * 0.75, 0.0, phys.hairSway.v * 0.028);

        // Optional slot between backHair and body
        drawAccessoriesSlot("betweenBackHairAndBody");

        // 3. Body (breathing + typing micro-squash)
        if (Gdiplus::Bitmap* bodyImg = findLayer("body")) {
            Gdiplus::GraphicsState st = g.Save();
            g.TranslateTransform(static_cast<Gdiplus::REAL>(anc.neck.x), 250.0f);
            g.ScaleTransform(static_cast<Gdiplus::REAL>(bodySx), static_cast<Gdiplus::REAL>(bodySy));
            g.TranslateTransform(
                static_cast<Gdiplus::REAL>(-anc.neck.x),
                static_cast<Gdiplus::REAL>(-250.0 + breathY - happyHop * 0.5)
            );
            drawImageFull(bodyImg);
            g.Restore(st);
        }

        // 4. Desk (mechanical keyboard + facing-viewer rounded mouse)
        drawDesk(g, phys);

        // 5 & 6. Exact 2D reach-solved arms drawn cleanly on top of desk
        auto drawSolvedArm = [&](Gdiplus::Bitmap* img, const SolvedArmTransform& tx) {
            if (!img) return;
            Gdiplus::GraphicsState st = g.Save();
            g.TranslateTransform(
                static_cast<Gdiplus::REAL>(tx.finalShoulderX),
                static_cast<Gdiplus::REAL>(tx.finalShoulderY)
            );
            g.RotateTransform(radToDegF(tx.at));
            g.ScaleTransform(static_cast<Gdiplus::REAL>(tx.sLen), static_cast<Gdiplus::REAL>(tx.sPerp));
            g.RotateTransform(radToDegF(-tx.a0));
            g.TranslateTransform(
                static_cast<Gdiplus::REAL>(-tx.baseShoulderX),
                static_cast<Gdiplus::REAL>(-tx.baseShoulderY)
            );
            drawImageFull(img);
            g.Restore(st);
        };

        const double leftPress = clampVal(phys.leftPress01, 0.0, 1.0);
        const double rightPress = clampVal(phys.rightPress01, 0.0, 1.0);
        if (phys.lastKeyIsLeft && leftPress > rightPress) {
            drawSolvedArm(findLayer("rightArm"), phys.lastSolvedRight);
            drawSolvedArm(findLayer("leftArm"), phys.lastSolvedLeft);
        } else {
            drawSolvedArm(findLayer("leftArm"), phys.lastSolvedLeft);
            drawSolvedArm(findLayer("rightArm"), phys.lastSolvedRight);
        }

        // 7. Head Base
        drawHeadLayer(findLayer("headBase"), p.headBase);

        // 8. Active Expression + Clipped Cursor-Tracking Pupils (only when expression == "normal")
        Gdiplus::Bitmap* exprImg = findExpression(phys.currentExpression);
        if (!exprImg) exprImg = findExpression("normal");
        if (exprImg) {
            Gdiplus::GraphicsState st = g.Save();
            g.TranslateTransform(
                static_cast<Gdiplus::REAL>(anc.neck.x + shiftX * p.face),
                static_cast<Gdiplus::REAL>(anc.neck.y + shiftY * p.face + headOffsetY)
            );
            g.RotateTransform(radToDegF(tiltRad));
            g.TranslateTransform(
                static_cast<Gdiplus::REAL>(-anc.neck.x),
                static_cast<Gdiplus::REAL>(-anc.neck.y)
            );

            drawImageFull(exprImg);

            if (phys.currentExpression == "normal") {
                if (Gdiplus::Bitmap* pupilsImg = findLayer("pupils")) {
                    const float px = static_cast<float>(phys.eyeX.v * p.pupils.x);
                    const float py = static_cast<float>(phys.eyeY.v * p.pupils.y);
                    if (!rig.eyeSockets.empty()) {
                        Gdiplus::GraphicsState clipState = g.Save();
                        Gdiplus::GraphicsPath combinedEyes(Gdiplus::FillModeWinding);
                        for (const auto& s : rig.eyeSockets) {
                            Gdiplus::GraphicsPath ep;
                            ep.AddEllipse(
                                static_cast<Gdiplus::REAL>(s.cx - s.rx),
                                static_cast<Gdiplus::REAL>(s.cy - s.ry),
                                static_cast<Gdiplus::REAL>(s.rx * 2.0),
                                static_cast<Gdiplus::REAL>(s.ry * 2.0)
                            );
                            if (std::abs(s.rotDeg) > 1e-4) {
                                Gdiplus::Matrix rot;
                                rot.RotateAt(
                                    static_cast<Gdiplus::REAL>(s.rotDeg),
                                    Gdiplus::PointF(static_cast<Gdiplus::REAL>(s.cx), static_cast<Gdiplus::REAL>(s.cy))
                                );
                                ep.Transform(&rot);
                            }
                            combinedEyes.AddPath(&ep, FALSE);
                        }
                        g.SetClip(&combinedEyes, Gdiplus::CombineModeIntersect);
                        drawImageFull(pupilsImg, px, py);
                        g.Restore(clipState);
                    } else {
                        drawImageFull(pupilsImg, px, py);
                    }
                }
            }
            g.Restore(st);
        }

        // 9. Front Hair
        drawHeadLayer(findLayer("frontHair"), p.frontHair, hairSwayPx, 0.0, phys.hairSway.v * 0.022);

        // 10. Accessories above front hair (e.g. sakura crown)
        drawAccessoriesSlot("aboveFrontHair");

        // 11. Subtle lightweight overlay FX (dizzy orbiting stars + floating keycap pill)
        if (phys.dizzy.v > 0.12) {
            drawDizzyStars(g, nowMs, anc, shiftX, shiftY + headOffsetY, phys.dizzy.v);
        }
        if (!phys.lastKeyLabel.empty() && (nowMs - phys.lastKeyTime) >= 0.0 && (nowMs - phys.lastKeyTime) < 680.0) {
            drawKeyBubble(g, phys, nowMs);
        }
    }

private:
    std::map<std::string, std::unique_ptr<Gdiplus::Bitmap>> layers_;
    std::map<std::string, std::unique_ptr<Gdiplus::Bitmap>> expressions_;
    std::map<std::string, std::unique_ptr<Gdiplus::Bitmap>> accessories_;
    mutable Gdiplus::ImageAttributes imgAttr_;

    Gdiplus::Bitmap* findLayer(const std::string& key) const {
        auto it = layers_.find(key);
        return it == layers_.end() ? nullptr : it->second.get();
    }

    Gdiplus::Bitmap* findExpression(const std::string& key) const {
        auto it = expressions_.find(key);
        return it == expressions_.end() ? nullptr : it->second.get();
    }

    Gdiplus::Bitmap* findAccessory(const std::string& id) const {
        auto it = accessories_.find(id);
        return it == accessories_.end() ? nullptr : it->second.get();
    }

    void drawDesk(Gdiplus::Graphics& g, const ChibiPhysics& phys) const {
        const DeskStyle& d = phys.rig.desk;
        const KeyboardGeom& kb = d.keyboard;
        const MouseGeom& mg = d.mouse;

        // Soft contact shadows under keyboard and mouse
        {
            Gdiplus::SolidBrush shadowBrush(toGdiColor(d.shadow));
            Gdiplus::GraphicsPath kbShadow;
            addRoundedRectPath(
                kbShadow,
                static_cast<float>(kb.x - 4.0),
                static_cast<float>(kb.y + kb.h - 2.0),
                static_cast<float>(kb.w + 8.0),
                13.0f,
                8.0f
            );
            g.FillPath(&shadowBrush, &kbShadow);

            const float mx = static_cast<float>(mg.cx + phys.mouseX.v * 7.5);
            const float my = static_cast<float>(mg.cy + phys.mouseY.v * 4.5);
            const float rx = static_cast<float>(mg.rx + 3.0);
            const float ry = 8.5f;
            g.FillEllipse(&shadowBrush, mx - rx, my + static_cast<float>(mg.ry) - 3.0f - ry, rx * 2.0f, ry * 2.0f);
        }

        // Mechanical keyboard 3D outer shell (side lip + top body)
        Gdiplus::Pen outlinePen(toGdiColor(d.outline), 2.0f);
        outlinePen.SetLineJoin(Gdiplus::LineJoinRound);
        {
            Gdiplus::GraphicsPath sidePath;
            addRoundedRectPath(
                sidePath,
                static_cast<float>(kb.x),
                static_cast<float>(kb.y + 4.0),
                static_cast<float>(kb.w),
                static_cast<float>(kb.h + 3.0),
                static_cast<float>(kb.radius)
            );
            Gdiplus::SolidBrush sideBrush(toGdiColor(d.caseSide));
            g.FillPath(&sideBrush, &sidePath);
            g.DrawPath(&outlinePen, &sidePath);

            Gdiplus::GraphicsPath topPath;
            addRoundedRectPath(
                topPath,
                static_cast<float>(kb.x),
                static_cast<float>(kb.y),
                static_cast<float>(kb.w),
                static_cast<float>(kb.h),
                static_cast<float>(kb.radius)
            );
            Gdiplus::SolidBrush topBrush(toGdiColor(d.caseTop));
            g.FillPath(&topBrush, &topPath);
            g.DrawPath(&outlinePen, &topPath);

            // Recessed inner switch plate
            Gdiplus::GraphicsPath platePath;
            addRoundedRectPath(
                platePath,
                static_cast<float>(kb.x + 5.0),
                static_cast<float>(kb.y + 4.0),
                static_cast<float>(kb.w - 10.0),
                static_cast<float>(kb.h - 10.0),
                6.0f
            );
            Gdiplus::SolidBrush plateBrush(toGdiColor(d.plate));
            g.FillPath(&plateBrush, &platePath);
        }

        // 3D beveled keycaps
        Gdiplus::SolidBrush keyTopBrush(toGdiColor(d.keyTop));
        Gdiplus::SolidBrush keySideBrush(toGdiColor(d.keySide));
        Gdiplus::SolidBrush accentTopBrush(toGdiColor(d.accentTop));
        Gdiplus::SolidBrush accentSideBrush(toGdiColor(d.accentSide));
        Gdiplus::SolidBrush pressTopBrush(toGdiColor(d.pressTop));
        Gdiplus::SolidBrush pressSideBrush(toGdiColor(d.pressSide));
        Gdiplus::SolidBrush pressGlowBrush(toGdiColor(d.pressGlow));
        Gdiplus::SolidBrush pressInnerGlowBrush(toGdiColor(d.pressTop, 0.35));

        for (const auto& k : phys.layout.keys) {
            const bool pressed = phys.activeKeyIndices.find(k.idx) != phys.activeKeyIndices.end();
            const float dip = pressed ? 1.8f : 0.0f;
            const float kx = static_cast<float>(k.x);
            const float ky = static_cast<float>(k.y);
            const float kw = static_cast<float>(k.w);
            const float kh = static_cast<float>(k.h);

            if (pressed) {
                Gdiplus::GraphicsPath outerGlow;
                addRoundedRectPath(outerGlow, kx - 4.5f, ky - 4.5f, kw + 9.0f, kh + 9.0f, 6.0f);
                g.FillPath(&pressGlowBrush, &outerGlow);

                Gdiplus::GraphicsPath innerGlow;
                addRoundedRectPath(innerGlow, kx - 2.5f, ky - 2.5f, kw + 5.0f, kh + 5.0f, 4.5f);
                g.FillPath(&pressInnerGlowBrush, &innerGlow);
            }

            // Keycap skirt
            Gdiplus::GraphicsPath skirtPath;
            addRoundedRectPath(skirtPath, kx, ky + 1.4f, kw, kh, 2.8f);
            g.FillPath(pressed ? &pressSideBrush : (k.accent ? &accentSideBrush : &keySideBrush), &skirtPath);

            // Keycap top surface
            Gdiplus::GraphicsPath topPath;
            addRoundedRectPath(topPath, kx, ky + dip, kw, kh - 1.2f, 2.5f);
            g.FillPath(pressed ? &pressTopBrush : (k.accent ? &accentTopBrush : &keyTopBrush), &topPath);
        }

        // Cute rounded desktop mouse (facing-viewer perspective)
        {
            const float mx = static_cast<float>(mg.cx + phys.mouseX.v * 7.5);
            const float my = static_cast<float>(mg.cy + phys.mouseY.v * 4.5);
            const float rx = static_cast<float>(mg.rx);
            const float ry = static_cast<float>(mg.ry);

            Gdiplus::GraphicsState st = g.Save();
            g.TranslateTransform(mx, my);

            // Mouse 3D side base
            Gdiplus::SolidBrush mouseSideBrush(toGdiColor(d.mouseSide));
            g.FillEllipse(&mouseSideBrush, -rx, 4.0f - (ry - 2.0f), rx * 2.0f, (ry - 2.0f) * 2.0f);
            g.DrawEllipse(&outlinePen, -rx, 4.0f - (ry - 2.0f), rx * 2.0f, (ry - 2.0f) * 2.0f);

            // Mouse top shell
            Gdiplus::SolidBrush mouseTopBrush(toGdiColor(d.mouseTop));
            g.FillEllipse(&mouseTopBrush, -rx, -(ry - 2.0f), rx * 2.0f, (ry - 2.0f) * 2.0f);
            g.DrawEllipse(&outlinePen, -rx, -(ry - 2.0f), rx * 2.0f, (ry - 2.0f) * 2.0f);

            // Primary-click highlight lobe pointing downward
            if (phys.mousePressed) {
                Gdiplus::GraphicsState clipSt = g.Save();
                Gdiplus::GraphicsPath mClip;
                mClip.AddEllipse(-(rx - 1.0f), -(ry - 3.0f), (rx - 1.0f) * 2.0f, (ry - 3.0f) * 2.0f);
                g.SetClip(&mClip, Gdiplus::CombineModeIntersect);
                Gdiplus::SolidBrush clickBrush(toGdiColor(d.mouseClick));
                if (phys.rig.isMouseLeft()) {
                    g.FillRectangle(&clickBrush, 0.0f, 1.0f, rx, ry);
                } else {
                    g.FillRectangle(&clickBrush, -rx, 1.0f, rx, ry);
                }
                g.Restore(clipSt);
            }

            // Button divider
            Gdiplus::Pen dividerPen(toGdiColor(d.outline), 1.4f);
            g.DrawLine(&dividerPen, -rx + 2.0f, 2.0f, rx - 2.0f, 2.0f);
            g.DrawLine(&dividerPen, 0.0f, 2.0f, 0.0f, ry - 3.0f);

            // Scroll wheel
            Gdiplus::GraphicsPath wheelPath;
            addRoundedRectPath(wheelPath, -2.6f, 4.5f, 5.2f, 8.0f, 2.5f);
            Gdiplus::SolidBrush wheelBrush(toGdiColor(phys.mousePressed ? d.accentTop : d.mouseWheel));
            Gdiplus::Pen wheelPen(toGdiColor(d.outline), 1.2f);
            g.FillPath(&wheelBrush, &wheelPath);
            g.DrawPath(&wheelPen, &wheelPath);

            g.Restore(st);
        }
    }

    void drawDizzyStars(
        Gdiplus::Graphics& g,
        double nowMs,
        const Anchors& anc,
        double ox,
        double oy,
        double intensity
    ) const {
        const double alpha = clampVal(intensity, 0.0, 1.0);
        const double cx = anc.faceCenter.x + ox * 0.9;
        const double cy = 44.0 + oy * 0.5;
        const double t = nowMs * 0.0052;

        Gdiplus::SolidBrush fillBrush(Gdiplus::Color(static_cast<BYTE>(std::round(255.0 * alpha)), 0xFF, 0xE4, 0x68));
        Gdiplus::Pen strokePen(Gdiplus::Color(static_cast<BYTE>(std::round(255.0 * alpha)), 0x9C, 0x71, 0x1C), 1.2f);

        for (int i = 0; i < 3; ++i) {
            const double ang = t + (static_cast<double>(i) * kPi * 2.0) / 3.0;
            const float sx = static_cast<float>(cx + std::cos(ang) * 44.0);
            const float sy = static_cast<float>(cy + std::sin(ang) * 11.0);
            const double r = 5.4 + std::sin(ang) * 1.4;

            Gdiplus::GraphicsState st = g.Save();
            g.TranslateTransform(sx, sy);
            g.RotateTransform(radToDegF(ang * 0.8));

            Gdiplus::PointF pts[8];
            for (int p = 0; p < 8; ++p) {
                const double rad = (p % 2 == 0) ? r : r * 0.42;
                const double a = (static_cast<double>(p) * kPi) / 4.0;
                pts[p].X = static_cast<Gdiplus::REAL>(std::cos(a) * rad);
                pts[p].Y = static_cast<Gdiplus::REAL>(std::sin(a) * rad);
            }
            g.FillPolygon(&fillBrush, pts, 8);
            g.DrawPolygon(&strokePen, pts, 8);
            g.Restore(st);
        }
    }

    void drawKeyBubble(Gdiplus::Graphics& g, const ChibiPhysics& phys, double nowMs) const {
        const double age = (nowMs - phys.lastKeyTime) / 680.0;
        if (age < 0.0 || age >= 1.0) return;

        const double alpha = clampVal(age < 0.15 ? age / 0.15 : 1.0 - (age - 0.15) / 0.85, 0.0, 1.0);
        const float W = static_cast<float>(phys.rig.canvasWidth);
        const float bx = static_cast<float>(clampVal(phys.lastKeyX, 24.0, static_cast<double>(W) - 24.0));
        const float by = static_cast<float>(std::min(phys.rig.desk.keyboard.y - 12.0, phys.lastKeyY - 24.0) - age * 14.0);

        std::wstring text = utf8ToWide(phys.lastKeyLabel);
        if (text.empty()) return;

        Gdiplus::FontFamily segoeFamily(L"Segoe UI");
        const Gdiplus::FontFamily* activeFamily = segoeFamily.IsAvailable()
            ? &segoeFamily
            : Gdiplus::FontFamily::GenericSansSerif();
        Gdiplus::Font font(activeFamily, 10.5f, Gdiplus::FontStyleBold, Gdiplus::UnitPixel);
        Gdiplus::StringFormat fmt;
        fmt.SetAlignment(Gdiplus::StringAlignmentCenter);
        fmt.SetLineAlignment(Gdiplus::StringAlignmentCenter);

        Gdiplus::RectF measureBox;
        g.MeasureString(text.c_str(), -1, &font, Gdiplus::PointF(0.0f, 0.0f), &measureBox);
        const float tw = std::max(18.0f, measureBox.Width + 10.0f);
        const float th = 19.0f;

        Gdiplus::GraphicsPath pill;
        addRoundedRectPath(pill, bx - tw * 0.5f, by - th * 0.5f, tw, th, 6.0f);

        Gdiplus::SolidBrush bgBrush(Gdiplus::Color(static_cast<BYTE>(std::round(255.0 * alpha)), 255, 255, 255));
        Gdiplus::Pen borderPen(toGdiColor(phys.rig.desk.outline, alpha), 1.6f);
        Gdiplus::SolidBrush textBrush(toGdiColor(phys.rig.desk.outline, alpha));

        g.FillPath(&bgBrush, &pill);
        g.DrawPath(&borderPen, &pill);
        Gdiplus::RectF textRect(bx - tw * 0.5f, by - th * 0.5f + 0.5f, tw, th);
        g.DrawString(text.c_str(), -1, &font, textRect, &fmt, &textBrush);
    }
};

} // namespace chibi
