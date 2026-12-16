#pragma once

#include "ChibiRig.hpp"

#include <cmath>
#include <cstdint>
#include <deque>
#include <string>
#include <unordered_map>
#include <utility>

namespace chibi {

struct Spring {
    double v = 0.0;
    double vel = 0.0;
};

inline double stepSpring(Spring& s, double target, double stiffness, double damping, double dt) {
    const double force = (target - s.v) * stiffness;
    s.vel += force * dt;
    s.vel *= std::exp(-damping * dt);
    s.v += s.vel * dt;
    return s.v;
}

struct KeyMapping {
    std::string code;
    std::string label;
};

// Maps Windows RAWKEYBOARD (VKey, MakeCode, Flags) to DOM KeyboardEvent.code & bubble label.
// rawFlags bit 1 (0x02) corresponds to RI_KEY_E0.
inline KeyMapping vkToDomCode(unsigned int vkey, unsigned int makeCode, unsigned int rawFlags) {
    const bool isE0 = (rawFlags & 0x02u) != 0;
    if (vkey >= 0x41 && vkey <= 0x5A) {
        char ch = static_cast<char>(vkey);
        return {std::string("Key") + ch, std::string(1, ch)};
    }
    if (vkey >= 0x30 && vkey <= 0x39) {
        char ch = static_cast<char>(vkey);
        return {std::string("Digit") + ch, std::string(1, ch)};
    }
    if (vkey >= 0x60 && vkey <= 0x69) {
        char ch = static_cast<char>('0' + (vkey - 0x60));
        return {std::string("Digit") + ch, std::string(1, ch)};
    }
    if (vkey >= 0x70 && vkey <= 0x7B) {
        int n = static_cast<int>(vkey - 0x70 + 1);
        std::string lbl = "F" + std::to_string(n);
        return {lbl, lbl};
    }

    switch (vkey) {
        case 0x20: return {"Space", "SPACE"};
        case 0x0D: return {"Enter", "ENTER"};
        case 0x08: return {"Backspace", "BKSP"};
        case 0x2E: return {"Delete", "DEL"};
        case 0x09: return {"Tab", "TAB"};
        case 0x1B: return {"Escape", "ESC"};
        case 0x14: return {"CapsLock", "CAPS"};
        case 0x10: // VK_SHIFT
            return {makeCode == 0x36 ? "ShiftRight" : "ShiftLeft", "SHIFT"};
        case 0xA0: return {"ShiftLeft", "SHIFT"};
        case 0xA1: return {"ShiftRight", "SHIFT"};
        case 0x11: // VK_CONTROL
            return {isE0 ? "ControlRight" : "ControlLeft", "CTRL"};
        case 0xA2: return {"ControlLeft", "CTRL"};
        case 0xA3: return {"ControlRight", "CTRL"};
        case 0x12: // VK_MENU (Alt)
            return {isE0 ? "AltRight" : "AltLeft", "ALT"};
        case 0xA4: return {"AltLeft", "ALT"};
        case 0xA5: return {"AltRight", "ALT"};
        case 0x5B: return {"MetaLeft", "WIN"};
        case 0x5C: return {"MetaRight", "WIN"};
        case 0x26: return {"ArrowUp", "\xE2\x86\x91"};    // ↑
        case 0x28: return {"ArrowDown", "\xE2\x86\x93"};  // ↓
        case 0x25: return {"ArrowLeft", "\xE2\x86\x90"};  // ←
        case 0x27: return {"ArrowRight", "\xE2\x86\x92"}; // →
        case 0xBC: return {"Comma", ","};
        case 0xBE: return {"Period", "."};
        case 0xBF: return {"Slash", "/"};
        case 0xBA: return {"Semicolon", ";"};
        case 0xDE: return {"Quote", "'"};
        case 0xDB: return {"BracketLeft", "["};
        case 0xDD: return {"BracketRight", "]"};
        case 0xDC: return {"Backslash", "\\"};
        case 0xBD: return {"Minus", "-"};
        case 0xBB: return {"Equal", "="};
        case 0xC0: return {"Backquote", "`"};
        default:
            return {"KeyUnknown_" + std::to_string(vkey), ""};
    }
}

class ChibiPhysics {
public:
    RigSpec rig;
    KeycapLayout layout;

    // Springs matching chibi-engine.js
    Spring headYaw;
    Spring headPitch;
    Spring eyeX;
    Spring eyeY;
    Spring hairSway;
    Spring leftArmDown;
    Spring rightArmDown;
    Spring leftArmToKb;
    Spring rightArmToKb;
    Spring bodySquash;
    Spring mouseX;
    Spring mouseY;
    Spring dizzy;
    Spring happyBounce;

    // Targets
    double targetHeadYaw = 0.0;
    double targetHeadPitch = 0.0;
    double targetEyeX = 0.0;
    double targetEyeY = 0.0;
    double targetMouseX = 0.0;
    double targetMouseY = 0.0;
    double targetLeftKeyX = 182.0;
    double targetLeftKeyY = 270.0;
    double targetRightKeyX = 235.0;
    double targetRightKeyY = 270.0;

    // Smooth arm reach state
    double leftPress01 = 0.0;
    double rightPress01 = 0.0;
    double leftToKb = 0.0;
    double rightToKb = 0.0;
    double leftKbX = 182.0;
    double leftKbY = 270.0;
    double rightKbX = 235.0;
    double rightKbY = 270.0;
    SolvedArmTransform lastSolvedLeft;
    SolvedArmTransform lastSolvedRight;

    bool mousePressed = false;
    double leftHoldUntil = 0.0;
    double rightHoldUntil = 0.0;
    double leftKbUntil = 0.0;
    double rightKbUntil = 0.0;
    std::unordered_map<int, double> activeKeyIndices;
    std::string lastKeyLabel;
    double lastKeyTime = -10000.0;
    bool lastKeyIsLeft = true;
    double lastKeyX = 182.0;
    double lastKeyY = 270.0;

    // Expression state
    std::string currentExpression = "normal";
    double dizzyUntil = 0.0;
    double happyUntil = 0.0;
    double blinkEndAt = 0.0;
    double nextBlinkAt = 3200.0;
    double breathPhase = 0.0;
    double lastActivityAt = 0.0;

    // Accessories enabled map
    std::unordered_map<std::string, bool> accessoryEnabled;

    void init(const RigSpec& rigSpec, double nowMs, uint32_t rngSeed = 0x9E3779B9u) {
        rig = rigSpec;
        layout = buildKeycapLayout(rig.desk.keyboard);
        rngState_ = rngSeed ? rngSeed : 0x9E3779B9u;

        leftKbX = rig.desk.keyboard.x + rig.desk.keyboard.w * 0.28;
        leftKbY = rig.desk.keyboard.y + rig.desk.keyboard.h * 0.5;
        rightKbX = rig.anchors.rightHandTip.x;
        rightKbY = rig.anchors.rightHandTip.y;
        targetLeftKeyX = leftKbX;
        targetLeftKeyY = leftKbY;
        targetRightKeyX = rightKbX;
        targetRightKeyY = rightKbY;

        accessoryEnabled.clear();
        for (const auto& acc : rig.accessories) {
            accessoryEnabled[acc.id] = acc.defaultEnabled;
        }

        lastActivityAt = nowMs;
        nextBlinkAt = nowMs + 2600.0 + nextUnitRand() * 2200.0;
        currentExpression = "normal";
    }

    bool isAccessoryEnabled(const std::string& id) const {
        auto it = accessoryEnabled.find(id);
        return it != accessoryEnabled.end() && it->second;
    }

    void toggleAccessory(const std::string& id, double nowMs) {
        auto it = accessoryEnabled.find(id);
        if (it != accessoryEnabled.end()) {
            it->second = !it->second;
            markActive(nowMs);
        }
    }

    void markActive(double nowMs) {
        lastActivityAt = nowMs;
    }

    bool isIdle(double nowMs) const {
        if (nowMs - lastActivityAt < 2000.0) return false;
        if (nowMs < dizzyUntil || nowMs < happyUntil) return false;
        if (mousePressed || !activeKeyIndices.empty()) return false;
        if (nowMs < blinkEndAt) return false;
        return true;
    }

    void triggerKeyPress(const std::string& code, const std::string& label, double nowMs) {
        markActive(nowMs);
        if (layout.keys.empty()) return;

        int idx = -1;
        auto it = layout.codeToIdx.find(code);
        if (it != layout.codeToIdx.end()) {
            idx = it->second;
        } else {
            unsigned char first = code.empty() ? static_cast<unsigned char>('A') : static_cast<unsigned char>(code[0]);
            idx = static_cast<int>(first % layout.keys.size());
        }

        const KeycapRect& key = layout.keys[static_cast<size_t>(idx)];
        activeKeyIndices[idx] = nowMs + 170.0;

        if (key.isLeftHand) {
            targetLeftKeyX = key.cx;
            targetLeftKeyY = key.cy;
            if (leftToKb < 0.25) {
                leftKbX = key.cx;
                leftKbY = key.cy;
            }
            leftHoldUntil = nowMs + 150.0;
            leftKbUntil = nowMs + 280.0;
            leftArmDown.vel += 14.0;
            hairSway.vel -= 2.4;
            lastKeyIsLeft = true;
        } else {
            targetRightKeyX = key.cx;
            targetRightKeyY = key.cy;
            if (rightToKb < 0.25) {
                rightKbX = key.cx;
                rightKbY = key.cy;
            }
            rightHoldUntil = nowMs + 150.0;
            rightKbUntil = nowMs + 280.0;
            rightArmDown.vel += 14.0;
            hairSway.vel += 2.4;
            lastKeyIsLeft = false;
        }

        bodySquash.vel += 4.6;
        lastKeyLabel = !label.empty() ? label : key.label;
        lastKeyTime = nowMs;
        lastKeyX = key.cx;
        lastKeyY = key.cy;
    }

    void onMouseButton(bool pressed, double nowMs) {
        markActive(nowMs);
        mousePressed = pressed;
        if (pressed) {
            if (rig.isMouseLeft()) {
                leftArmDown.vel += 10.0;
            } else {
                rightArmDown.vel += 10.0;
            }
            bodySquash.vel += 2.2;
        }
    }

    void triggerDizzy(double durationMs, double nowMs) {
        markActive(nowMs);
        if (nowMs + durationMs > dizzyUntil) {
            dizzyUntil = nowMs + durationMs;
        }
        hairSway.vel += 7.5;
    }

    void triggerPet(double durationMs, double nowMs) {
        markActive(nowMs);
        if (nowMs + durationMs > happyUntil) {
            happyUntil = nowMs + durationMs;
        }
        happyBounce.vel += 8.0;
        bodySquash.vel += 3.5;
    }

    void onCursorSample(
        double screenXLogical,
        double nx,
        double ny,
        bool hasLocalPt,
        double localX,
        double localY,
        bool allowPetStroke,
        double nowMs
    ) {
        const double cx = clampVal(nx, -1.0, 1.0);
        const double cy = clampVal(ny, -1.0, 1.0);

        if (hasLastScreenX_) {
            const double dx = screenXLogical - lastScreenX_;
            if (std::abs(dx) >= 0.5 || std::abs(cx - targetHeadYaw) > 0.005 || std::abs(cy - targetHeadPitch) > 0.005) {
                markActive(nowMs);
                hairSway.vel += clampVal(dx * 0.045, -2.2, 2.2);
                trackShake(dx, nowMs);
            }
        }
        lastScreenX_ = screenXLogical;
        hasLastScreenX_ = true;

        targetHeadYaw = cx;
        targetHeadPitch = cy;
        targetEyeX = cx;
        targetEyeY = cy;
        targetMouseX = cx;
        targetMouseY = cy;

        if (allowPetStroke && hasLocalPt && isInPetZone(rig.petZone, localX, localY)) {
            if (hasPetLast_ && (nowMs - petLastStrokeAt_) < 350.0) {
                const double dist = std::hypot(localX - petLastX_, localY - petLastY_);
                if (dist < 42.0) {
                    petStrokeDist_ += dist;
                }
                if (petStrokeDist_ > 75.0 && nowMs > dizzyUntil) {
                    triggerPet(1500.0, nowMs);
                    petStrokeDist_ = 0.0;
                }
            } else {
                petStrokeDist_ = 0.0;
            }
            petLastX_ = localX;
            petLastY_ = localY;
            petLastStrokeAt_ = nowMs;
            hasPetLast_ = true;
        } else {
            hasPetLast_ = false;
            petStrokeDist_ = 0.0;
        }
    }

    void step(double dtSec, double nowMs) {
        const double dt = clampVal(dtSec, 0.001, 0.05);

        // Breathing phase
        breathPhase = std::fmod(breathPhase + dt * 2.2, kPi * 2.0);

        // Prune expired keycaps
        for (auto it = activeKeyIndices.begin(); it != activeKeyIndices.end(); ) {
            if (nowMs >= it->second) {
                it = activeKeyIndices.erase(it);
            } else {
                ++it;
            }
        }

        // Expression state machine: dizzy > happy > blink > normal
        const bool isDizzy = nowMs < dizzyUntil;
        const bool isHappy = nowMs < happyUntil;
        if (isDizzy && rig.expressions.count("dizzy")) {
            currentExpression = "dizzy";
        } else if (isHappy && rig.expressions.count("happy")) {
            currentExpression = "happy";
        } else {
            if (nowMs >= nextBlinkAt) {
                blinkEndAt = nowMs + 140.0;
                nextBlinkAt = nowMs + 2800.0 + nextUnitRand() * 2700.0;
            }
            if (nowMs < blinkEndAt && rig.expressions.count("blink")) {
                currentExpression = "blink";
            } else {
                currentExpression = "normal";
            }
        }

        // Springs
        stepSpring(dizzy, isDizzy ? 1.0 : 0.0, 90.0, 12.0, dt);

        const double dizzyWobbleX = dizzy.v * std::sin(nowMs * 0.015) * 0.42;
        const double dizzyWobbleY = dizzy.v * std::cos(nowMs * 0.019) * 0.22;

        stepSpring(headYaw, clampVal(targetHeadYaw + dizzyWobbleX, -1.1, 1.1), 115.0, 16.0, dt);
        stepSpring(headPitch, clampVal(targetHeadPitch + dizzyWobbleY, -1.1, 1.1), 115.0, 16.0, dt);
        stepSpring(eyeX, targetEyeX, 240.0, 22.0, dt);
        stepSpring(eyeY, targetEyeY, 240.0, 22.0, dt);

        const double targetSway = clampVal(-headYaw.vel * 0.14 + dizzyWobbleX * 0.85, -1.0, 1.0);
        stepSpring(hairSway, targetSway, 55.0, 7.5, dt);

        const bool mouseOnLeft = rig.isMouseLeft();
        const bool leftHoldingKey = nowMs < leftHoldUntil;
        const bool rightHoldingKey = nowMs < rightHoldUntil;
        const double targetLeftToKb = (nowMs < leftKbUntil) ? 1.0 : 0.0;
        const double targetRightToKb = (nowMs < rightKbUntil) ? 1.0 : 0.0;
        const double targetLeftPress = (leftHoldingKey || (mouseOnLeft && mousePressed && targetLeftToKb < 0.5)) ? 1.0 : 0.0;
        const double targetRightPress = (rightHoldingKey || (!mouseOnLeft && mousePressed && targetRightToKb < 0.5)) ? 1.0 : 0.0;

        leftPress01 = expApproach(leftPress01, targetLeftPress, targetLeftPress > leftPress01 ? 0.014 : 0.055, dt);
        rightPress01 = expApproach(rightPress01, targetRightPress, targetRightPress > rightPress01 ? 0.014 : 0.055, dt);

        leftToKb = expApproach(leftToKb, targetLeftToKb, targetLeftToKb > leftToKb ? 0.013 : 0.085, dt);
        rightToKb = expApproach(rightToKb, targetRightToKb, targetRightToKb > rightToKb ? 0.013 : 0.075, dt);

        leftKbX = expApproach(leftKbX, targetLeftKeyX, 0.013, dt);
        leftKbY = expApproach(leftKbY, targetLeftKeyY, 0.013, dt);
        rightKbX = expApproach(rightKbX, targetRightKeyX, 0.013, dt);
        rightKbY = expApproach(rightKbY, targetRightKeyY, 0.013, dt);

        stepSpring(leftArmDown, targetLeftPress, 320.0, 22.0, dt);
        stepSpring(rightArmDown, targetRightPress, 320.0, 22.0, dt);
        stepSpring(leftArmToKb, targetLeftToKb, 160.0, 18.0, dt);
        stepSpring(rightArmToKb, targetRightToKb, 160.0, 18.0, dt);

        stepSpring(bodySquash, 0.0, 190.0, 15.0, dt);
        stepSpring(happyBounce, isHappy ? std::sin(nowMs * 0.014) * 0.35 : 0.0, 130.0, 13.0, dt);

        stepSpring(mouseX, targetMouseX, 160.0, 18.0, dt);
        stepSpring(mouseY, targetMouseY, 160.0, 18.0, dt);

        // Update solved arms so callers & tests can inspect exact hand landing coordinates
        const double breathY = std::sin(breathPhase) * 1.45;
        const double happyHop = happyBounce.v * 3.8;
        const double shoulderBobY = breathY - happyHop * 0.4;
        const double mx = rig.desk.mouse.cx + mouseX.v * 7.5;
        const double my = rig.desk.mouse.cy + mouseY.v * 4.5;
        const double mousePalmX = mx;
        const double mousePalmY = my - 4.0;

        const double lToKb = clampVal(leftToKb, 0.0, 1.0);
        const double lPress = clampVal(leftPress01, 0.0, 1.0);
        const double leftRestX = mouseOnLeft ? mousePalmX : rig.anchors.leftHandTip.x;
        const double leftRestY = mouseOnLeft ? mousePalmY : rig.anchors.leftHandTip.y;
        const double leftTargetX = lerpVal(leftRestX, leftKbX, lToKb);
        const double leftKbHoverY = leftKbY - 3.5 * (1.0 - lPress);
        const double leftTargetY = lerpVal(leftRestY, leftKbHoverY, lToKb);
        lastSolvedLeft = solveArmTransform(
            rig.anchors.leftShoulder, rig.anchors.leftHandTip,
            leftTargetX, leftTargetY, lPress, shoulderBobY
        );

        const double rToKb = clampVal(rightToKb, 0.0, 1.0);
        const double rPress = clampVal(rightPress01, 0.0, 1.0);
        const double rightRestX = mouseOnLeft ? rig.anchors.rightHandTip.x : mousePalmX;
        const double rightRestY = mouseOnLeft ? rig.anchors.rightHandTip.y : mousePalmY;
        const double rightTargetX = lerpVal(rightRestX, rightKbX, rToKb);
        const double rightKbHoverY = rightKbY - 3.5 * (1.0 - rPress);
        const double rightTargetY = lerpVal(rightRestY, rightKbHoverY, rToKb);
        lastSolvedRight = solveArmTransform(
            rig.anchors.rightShoulder, rig.anchors.rightHandTip,
            rightTargetX, rightTargetY, rPress, shoulderBobY
        );
    }

private:
    uint32_t rngState_ = 0x9E3779B9u;
    bool hasLastScreenX_ = false;
    double lastScreenX_ = 0.0;
    int shakeLastDir_ = 0;
    double shakeAccumDx_ = 0.0;
    std::deque<double> shakeFlips_;

    bool hasPetLast_ = false;
    double petLastX_ = 0.0;
    double petLastY_ = 0.0;
    double petStrokeDist_ = 0.0;
    double petLastStrokeAt_ = 0.0;

    double nextUnitRand() {
        uint32_t x = rngState_;
        x ^= x << 13;
        x ^= x >> 17;
        x ^= x << 5;
        rngState_ = x;
        return static_cast<double>(x & 0xFFFFFFu) / static_cast<double>(0x1000000u);
    }

    void trackShake(double dx, double nowMs) {
        if (std::abs(dx) < 3.0) return;
        const int dir = dx > 0.0 ? 1 : -1;
        if (shakeLastDir_ == 0) {
            shakeLastDir_ = dir;
            shakeAccumDx_ = dx;
            return;
        }
        if (dir == shakeLastDir_) {
            shakeAccumDx_ += dx;
        } else {
            if (std::abs(shakeAccumDx_) >= 42.0) {
                shakeFlips_.push_back(nowMs);
                while (!shakeFlips_.empty() && (nowMs - shakeFlips_.front()) > 900.0) {
                    shakeFlips_.pop_front();
                }
                if (shakeFlips_.size() >= 4) {
                    triggerDizzy(1900.0, nowMs);
                    shakeFlips_.clear();
                }
            }
            shakeLastDir_ = dir;
            shakeAccumDx_ = dx;
        }
    }
};

} // namespace chibi
