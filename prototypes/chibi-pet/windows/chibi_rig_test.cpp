#include "ChibiPhysics.hpp"
#include "ChibiRig.hpp"

#include <cmath>
#include <cstdlib>
#include <fstream>
#include <iostream>
#include <sstream>
#include <string>

namespace {

int g_failures = 0;

void expect(bool cond, const std::string& msg) {
    if (!cond) {
        std::cerr << "[FAIL] " << msg << "\n";
        ++g_failures;
    }
}

void expectNear(double actual, double expected, double eps, const std::string& msg) {
    if (std::abs(actual - expected) > eps) {
        std::cerr << "[FAIL] " << msg << " (actual=" << actual << ", expected=" << expected << ")\n";
        ++g_failures;
    }
}

std::string readWholeFile(const std::string& path) {
    std::ifstream ifs(path, std::ios::binary);
    if (!ifs) return "";
    std::ostringstream oss;
    oss << ifs.rdbuf();
    return oss.str();
}

} // namespace

int main(int argc, char** argv) {
    const std::string rigPath = argc > 1 ? argv[1] : "prototypes/chibi-pet/characters/xhs-gold-oc/rig.json";
    const std::string jsonText = readWholeFile(rigPath);
    expect(!jsonText.empty(), "rig.json must exist and be non-empty at " + rigPath);
    if (jsonText.empty()) return 1;

    // 1. Parse real rig.json
    chibi::RigSpec rig;
    std::string err;
    const bool parsed = chibi::parseChibiRigJson(jsonText, rig, err);
    expect(parsed, "parseChibiRigJson should succeed: " + err);
    expect(rig.format == "kuro-chibi", "format == kuro-chibi");
    expect(rig.formatVersion == 1, "formatVersion == 1");
    expect(rig.id == "xhs-gold-oc", "id == xhs-gold-oc");
    expect(!rig.name.empty(), "name is non-empty UTF-8");
    expectNear(rig.canvasWidth, 360.0, 1e-6, "canvasWidth == 360");
    expectNear(rig.canvasHeight, 320.0, 1e-6, "canvasHeight == 320");

    // Anchors & parallax
    expectNear(rig.anchors.neck.x, 179.1, 1e-6, "neck.x");
    expectNear(rig.anchors.neck.y, 204.4, 1e-6, "neck.y");
    expectNear(rig.anchors.leftShoulder.x, 152.1, 1e-6, "leftShoulder.x");
    expectNear(rig.anchors.rightShoulder.x, 205.5, 1e-6, "rightShoulder.x");
    expectNear(rig.anchors.leftHandTip.x, 122.9, 1e-6, "leftHandTip.x");
    expectNear(rig.anchors.rightHandTip.x, 235.1, 1e-6, "rightHandTip.x");
    expectNear(rig.parallax.backHair, -0.45, 1e-6, "parallax.backHair");
    expectNear(rig.parallax.frontHair, 1.25, 1e-6, "parallax.frontHair");
    expectNear(rig.parallax.pupils.x, 3.4, 1e-6, "parallax.pupils.x");
    expectNear(rig.parallax.pupils.y, 2.2, 1e-6, "parallax.pupils.y");

    // Eye sockets & pet zone
    expect(rig.eyeSockets.size() == 2, "2 eye sockets defined");
    if (rig.eyeSockets.size() == 2) {
        expectNear(rig.eyeSockets[0].rotDeg, 3.0, 1e-6, "left eye socket rotDeg");
        expectNear(rig.eyeSockets[1].rotDeg, -3.0, 1e-6, "right eye socket rotDeg");
    }
    expect(chibi::isInPetZone(rig.petZone, 180.0, 136.0), "petZone center is inside");
    expect(!chibi::isInPetZone(rig.petZone, 10.0, 10.0), "far corner is outside petZone");

    // Desk geometry & colors
    expect(rig.isMouseLeft(), "mousePlacement == left");
    expectNear(rig.desk.keyboard.x, 138.0, 1e-6, "keyboard.x");
    expectNear(rig.desk.keyboard.w, 156.0, 1e-6, "keyboard.w");
    expectNear(rig.desk.mouse.cx, 107.0, 1e-6, "mouse.cx");
    expect(rig.desk.outline.r == 0x3B && rig.desk.outline.g == 0x53 && rig.desk.outline.b == 0x7B, "desk.outline parsed");
    expect(rig.desk.pressGlow.r == 255 && rig.desk.pressGlow.g == 212 && rig.desk.pressGlow.b == 74 && rig.desk.pressGlow.a == 140,
           "desk.pressGlow rgba parsed");

    // Layers, expressions, accessories
    expect(rig.layers.size() == 7, "7 base layers");
    expect(rig.expressions.size() == 5, "5 expressions");
    expect(rig.accessories.size() == 2, "2 accessories");
    if (rig.accessories.size() == 2) {
        expect(rig.accessories[0].id == "wings" && rig.accessories[0].zSlot == "behindBackHair", "wings accessory slot");
        expect(rig.accessories[1].id == "crown" && rig.accessories[1].zSlot == "aboveFrontHair", "crown accessory slot");
    }

    // 2. Keycap layout & hand routing
    const chibi::KeycapLayout layout = chibi::buildKeycapLayout(rig.desk.keyboard);
    expect(layout.keys.size() == 44, "44 keycaps built");
    expect(layout.codeToIdx.count("Space") == 1, "Space mapped");
    expect(layout.codeToIdx.count("Enter") == 1, "Enter mapped");
    expect(layout.codeToIdx.count("KeyA") == 1, "KeyA mapped");
    expect(layout.codeToIdx.count("KeyK") == 1, "KeyK mapped");
    expect(layout.codeToIdx.count("Escape") == 1, "Escape mapped");
    expect(layout.codeToIdx.count("Backspace") == 1, "Backspace mapped");
    if (layout.codeToIdx.count("Space")) {
        expect(!layout.keys[static_cast<size_t>(layout.codeToIdx.at("Space"))].isLeftHand, "Space routes to viewer-right arm");
    }
    if (layout.codeToIdx.count("Enter")) {
        expect(layout.keys[static_cast<size_t>(layout.codeToIdx.at("Enter"))].isLeftHand, "Enter routes to viewer-left arm");
    }

    // 3. Exact 2D arm-to-keycap solver verification across ALL 44 keycaps + mouse rest
    for (const auto& k : layout.keys) {
        const chibi::Vec2& shoulder = k.isLeftHand ? rig.anchors.leftShoulder : rig.anchors.rightShoulder;
        const chibi::Vec2& handTip = k.isLeftHand ? rig.anchors.leftHandTip : rig.anchors.rightHandTip;
        const auto tx = chibi::solveArmTransform(shoulder, handTip, k.cx, k.cy, 1.0, 0.8);
        expectNear(tx.actualHandX, k.cx, 1e-4, "arm lands exact X on keycap " + std::to_string(k.idx));
        expectNear(tx.actualHandY, k.cy + 2.0, 1e-4, "arm lands exact pressed Y on keycap " + std::to_string(k.idx));
        expect(tx.sLen >= 0.78 - 1e-9 && tx.sLen <= 1.48 + 1e-9, "sLen within clamp range");
        expect(tx.sPerp >= 0.85 - 1e-9 && tx.sPerp <= 1.12 + 1e-9, "sPerp within clamp range");
    }
    {
        const double palmX = rig.desk.mouse.cx;
        const double palmY = rig.desk.mouse.cy - 4.0;
        const auto tx = chibi::solveArmTransform(rig.anchors.leftShoulder, rig.anchors.leftHandTip, palmX, palmY, 0.0, 0.0);
        expectNear(tx.actualHandX, palmX, 1e-4, "viewer-left arm lands exact on mouse palm X");
        expectNear(tx.actualHandY, palmY, 1e-4, "viewer-left arm lands exact on mouse palm Y");
    }

    // 4. Physics runtime tests
    chibi::ChibiPhysics phys;
    double now = 1000.0;
    phys.init(rig, now, 12345u);
    phys.step(0.016, now);

    // Key press on viewer-left (Enter) reaches keyboard and returns smoothly to mouse
    phys.triggerKeyPress("Enter", "ENTER", now);
    expect(!phys.activeKeyIndices.empty(), "Enter lights up active keycap");
    for (int i = 0; i < 6; ++i) {
        now += 16.0;
        phys.step(0.016, now);
    }
    expect(phys.leftToKb > 0.85, "viewer-left arm reaches keyboard quickly on Enter");
    expect(phys.leftPress01 > 0.85, "viewer-left arm presses down on Enter");
    const auto enterKey = layout.keys[static_cast<size_t>(layout.codeToIdx.at("Enter"))];
    expect(std::abs(phys.lastSolvedLeft.actualHandX - enterKey.cx) < 2.5, "left hand near Enter keycap X");

    // Advance 700ms with no input -> arm glides back to mouse rest
    for (int i = 0; i < 45; ++i) {
        now += 16.0;
        phys.step(0.016, now);
    }
    expect(phys.leftToKb < 0.05, "viewer-left arm glides back to mouse");
    expect(phys.activeKeyIndices.empty(), "active keycaps expire cleanly");

    // Rapid horizontal shake triggers dizzy
    double sx = 500.0;
    for (int flip = 0; flip < 6; ++flip) {
        now += 70.0;
        sx += (flip % 2 == 0) ? 90.0 : -90.0;
        phys.onCursorSample(sx, 0.0, 0.0, false, 0.0, 0.0, true, now);
        phys.step(0.016, now);
    }
    expect(phys.currentExpression == "dizzy", "rapid shake triggers dizzy expression");

    // Let dizzy expire & verify petting triggers happy
    now += 2500.0;
    phys.step(0.016, now);
    expect(phys.currentExpression != "dizzy", "dizzy expires naturally");
    phys.triggerPet(1600.0, now);
    phys.step(0.016, now);
    expect(phys.currentExpression == "happy", "petting triggers happy expression");

    // Verify idle throttling after >= 2s of inactivity (stepping past any 140ms natural blink)
    now += 2500.0;
    phys.step(0.016, now);
    if (phys.currentExpression == "blink") {
        expect(!phys.isIdle(now), "natural blink stays active for 140ms");
        now += 160.0;
        phys.step(0.016, now);
    }
    expect(phys.isIdle(now), "engine enters idle power-saving after >= 2s inactivity");

    // Verify natural blink fires on schedule
    now = phys.nextBlinkAt + 1.0;
    phys.step(0.016, now);
    expect(phys.currentExpression == "blink", "natural blink triggers at nextBlinkAt");

    // 5. Win32 VK -> DOM code mapping
    expect(chibi::vkToDomCode(0x41, 0x1E, 0).code == "KeyA", "VK_A -> KeyA");
    expect(chibi::vkToDomCode(0x20, 0x39, 0).code == "Space", "VK_SPACE -> Space");
    expect(chibi::vkToDomCode(0x10, 0x2A, 0).code == "ShiftLeft", "Left Shift");
    expect(chibi::vkToDomCode(0x10, 0x36, 0).code == "ShiftRight", "Right Shift");
    expect(chibi::vkToDomCode(0x11, 0x1D, 0x02).code == "ControlRight", "Right Control (E0)");

    // 6. Reject invalid rig format
    chibi::RigSpec badRig;
    std::string badErr;
    expect(!chibi::parseChibiRigJson("{\"format\":\"other\",\"formatVersion\":1}", badRig, badErr),
           "rejects unsupported format");

    if (g_failures > 0) {
        std::cerr << "Total failures: " << g_failures << "\n";
        return 1;
    }
    std::cout << "[PASS] All chibi rig, arm-solver, physics, and VK mapping tests passed ("
              << layout.keys.size() << " keycaps verified).\n";
    return 0;
}
