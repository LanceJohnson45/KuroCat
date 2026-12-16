#pragma once

#include <algorithm>
#include <cctype>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <map>
#include <string>
#include <unordered_map>
#include <vector>

namespace chibi {

constexpr double kPi = 3.14159265358979323846;

struct Vec2 {
    double x = 0.0;
    double y = 0.0;
};

struct ColorRGBA {
    uint8_t r = 0;
    uint8_t g = 0;
    uint8_t b = 0;
    uint8_t a = 255;
};

struct EyeSocket {
    double cx = 0.0;
    double cy = 0.0;
    double rx = 12.0;
    double ry = 8.0;
    double rotDeg = 0.0;
};

struct PetZone {
    double cx = 180.0;
    double cy = 118.0;
    double rx = 76.0;
    double ry = 66.0;
};

struct KeyboardGeom {
    double x = 144.0;
    double y = 252.0;
    double w = 182.0;
    double h = 54.0;
    double radius = 10.0;
    double depth = 7.0;
};

struct MouseGeom {
    double cx = 112.0;
    double cy = 276.0;
    double rx = 23.0;
    double ry = 21.0;
};

struct DeskStyle {
    std::string mousePlacement = "left";
    KeyboardGeom keyboard;
    MouseGeom mouse;
    ColorRGBA outline{0x3A, 0x3E, 0x4A, 255};
    ColorRGBA caseTop{0xF4, 0xF2, 0xEC, 255};
    ColorRGBA caseSide{0xCC, 0xC7, 0xBA, 255};
    ColorRGBA plate{0xE1, 0xDD, 0xD1, 255};
    ColorRGBA keyTop{0xFF, 0xFF, 0xFF, 255};
    ColorRGBA keySide{0xD5, 0xD0, 0xC3, 255};
    ColorRGBA accentTop{0xF7, 0xB7, 0x33, 255};
    ColorRGBA accentSide{0xCC, 0x8B, 0x12, 255};
    ColorRGBA pressTop{0x89, 0xBD, 0xF6, 255};
    ColorRGBA pressSide{0x4E, 0x82, 0xCA, 255};
    ColorRGBA pressGlow{247, 183, 51, 128};
    ColorRGBA mouseTop{0xFF, 0xFF, 0xFF, 255};
    ColorRGBA mouseSide{0xD4, 0xCF, 0xC4, 255};
    ColorRGBA mouseClick{0xF7, 0xC9, 0x48, 255};
    ColorRGBA mouseWheel{0x8A, 0x8D, 0x9A, 255};
    ColorRGBA shadow{22, 26, 36, 36};
};

struct ParallaxConfig {
    double maxHeadShiftX = 9.0;
    double maxHeadShiftY = 5.0;
    double maxHeadTiltDeg = 5.5;
    double backHair = -0.45;
    double headBase = 0.40;
    double face = 1.00;
    Vec2 pupils{3.4, 2.2};
    double frontHair = 1.25;
};

struct Anchors {
    Vec2 neck{179.1, 204.4};
    Vec2 faceCenter{180.0, 166.7};
    Vec2 leftShoulder{152.0, 220.0};
    Vec2 rightShoulder{206.0, 220.0};
    Vec2 leftHandTip{122.8, 262.4};
    Vec2 rightHandTip{235.6, 263.7};
    bool hasLeftHandTip = false;
    bool hasRightHandTip = false;
};

struct AccessorySpec {
    std::string id;
    std::string label;
    std::string file;
    std::string zSlot = "aboveFrontHair";
    double parallaxFactor = 1.0;
    bool hasParallaxFactor = false;
    bool defaultEnabled = false;
    double swayFactor = 0.3;
    bool hasSwayFactor = false;
};

struct RigSpec {
    std::string format;
    int formatVersion = 0;
    std::string id;
    std::string name;
    std::string subtitle;
    double canvasWidth = 360.0;
    double canvasHeight = 320.0;
    double artScale = 2.0;
    Anchors anchors;
    ParallaxConfig parallax;
    std::vector<EyeSocket> eyeSockets;
    PetZone petZone;
    DeskStyle desk;
    std::map<std::string, std::string> layers;
    std::map<std::string, std::string> expressions;
    std::map<std::string, std::string> expressionLabels;
    std::vector<AccessorySpec> accessories;

    bool isMouseLeft() const {
        return desk.mousePlacement != "right";
    }
};

struct KeycapRect {
    int idx = 0;
    double x = 0.0;
    double y = 0.0;
    double w = 0.0;
    double h = 0.0;
    double cx = 0.0;
    double cy = 0.0;
    bool isLeftHand = false; // true = viewer-LEFT arm, false = viewer-RIGHT arm
    bool accent = false;
    std::string label;
    std::vector<std::string> codes;
};

struct KeycapLayout {
    std::vector<KeycapRect> keys;
    std::unordered_map<std::string, int> codeToIdx;
};

struct SolvedArmTransform {
    double baseShoulderX = 0.0;
    double baseShoulderY = 0.0;
    double finalShoulderX = 0.0;
    double finalShoulderY = 0.0;
    double a0 = 0.0;
    double at = 0.0;
    double dAngle = 0.0;
    double sLen = 1.0;
    double sPerp = 1.0;
    double actualHandX = 0.0;
    double actualHandY = 0.0;
    double targetX = 0.0;
    double targetY = 0.0;
};

inline double clampVal(double v, double lo, double hi) {
    return v < lo ? lo : (v > hi ? hi : v);
}

inline double lerpVal(double a, double b, double t) {
    return a + (b - a) * t;
}

inline double expApproach(double current, double target, double tauSec, double dt) {
    if (tauSec <= 1e-4) return target;
    const double alpha = 1.0 - std::exp(-dt / tauSec);
    return current + (target - current) * alpha;
}

/**
 * Exact 2D Shoulder-to-Target arm reach solver (1:1 aligned with chibi-engine.js).
 */
inline SolvedArmTransform solveArmTransform(
    const Vec2& shoulder,
    const Vec2& handTip,
    double targetX,
    double targetY,
    double press01 = 0.0,
    double shoulderBobY = 0.0
) {
    const double v0x = handTip.x - shoulder.x;
    const double v0y = handTip.y - shoulder.y;
    const double L0 = std::max(1e-3, std::hypot(v0x, v0y));
    const double a0 = std::atan2(v0y, v0x);

    const double effTargetX = targetX;
    const double effTargetY = targetY + 2.0 * clampVal(press01, 0.0, 1.0);

    const double baseSx = shoulder.x;
    const double baseSy = shoulder.y + shoulderBobY;

    const double followX = clampVal((effTargetX - baseSx) * 0.16, -10.0, 10.0);
    const double followY = clampVal((effTargetY - baseSy) * 0.16, -4.0, 8.0);
    const double shiftSx = baseSx + followX;
    const double shiftSy = baseSy + followY;

    const double vx = effTargetX - shiftSx;
    const double vy = effTargetY - shiftSy;
    const double Lt = std::hypot(vx, vy);
    const double at = Lt > 1e-4 ? std::atan2(vy, vx) : a0;
    const double dAngle = at - a0;

    const double sLen = clampVal(Lt / L0, 0.78, 1.48);
    const double sPerp = clampVal(1.0 / std::sqrt(sLen), 0.85, 1.12);

    const double rem = Lt - L0 * sLen;
    const double ux = Lt > 1e-4 ? vx / Lt : std::cos(a0);
    const double uy = Lt > 1e-4 ? vy / Lt : std::sin(a0);
    const double finalSx = shiftSx + rem * ux;
    const double finalSy = shiftSy + rem * uy;

    const double actualHandX = finalSx + L0 * sLen * ux;
    const double actualHandY = finalSy + L0 * sLen * uy;

    SolvedArmTransform out;
    out.baseShoulderX = shoulder.x;
    out.baseShoulderY = shoulder.y;
    out.finalShoulderX = finalSx;
    out.finalShoulderY = finalSy;
    out.a0 = a0;
    out.at = at;
    out.dAngle = dAngle;
    out.sLen = sLen;
    out.sPerp = sPerp;
    out.actualHandX = actualHandX;
    out.actualHandY = actualHandY;
    out.targetX = effTargetX;
    out.targetY = effTargetY;
    return out;
}

inline KeycapLayout buildKeycapLayout(const KeyboardGeom& kb) {
    struct KeyDef {
        const char* label;
        double w;
        bool accent;
        std::vector<const char*> codes;
    };

    const std::vector<std::vector<KeyDef>> rows = {
        // Row 0 (TOP — Spacebar row closest to character)
        {
            {"⇧", 1.7, false, {"ShiftRight", "ControlRight", "AltRight", "MetaRight", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"}},
            {"M", 1.0, false, {"KeyM", "Comma", "Period", "Slash"}},
            {"N", 1.0, false, {"KeyN"}},
            {"SPACE", 3.1, true, {"Space", "KeyB"}},
            {"V", 1.0, false, {"KeyV"}},
            {"C", 1.0, false, {"KeyC"}},
            {"X", 1.0, false, {"KeyX"}},
            {"Z", 1.0, false, {"KeyZ"}},
            {"⇧", 1.8, false, {"ShiftLeft", "ControlLeft", "AltLeft", "MetaLeft"}},
        },
        // Row 1 (ASDF / Enter)
        {
            {"⏎", 2.05, true, {"Enter"}},
            {"L", 1.0, false, {"KeyL", "Semicolon", "Quote"}},
            {"K", 1.0, false, {"KeyK"}},
            {"J", 1.0, false, {"KeyJ"}},
            {"H", 1.0, false, {"KeyH"}},
            {"G", 1.0, false, {"KeyG"}},
            {"F", 1.0, false, {"KeyF"}},
            {"D", 1.0, false, {"KeyD"}},
            {"S", 1.0, false, {"KeyS"}},
            {"A", 1.0, false, {"KeyA"}},
            {"CAPS", 1.55, false, {"CapsLock"}},
        },
        // Row 2 (QWERTY)
        {
            {"", 1.25, false, {}},
            {"P", 1.0, false, {"KeyP", "BracketLeft", "BracketRight", "Backslash"}},
            {"O", 1.0, false, {"KeyO"}},
            {"I", 1.0, false, {"KeyI"}},
            {"U", 1.0, false, {"KeyU"}},
            {"Y", 1.0, false, {"KeyY"}},
            {"T", 1.0, false, {"KeyT"}},
            {"R", 1.0, false, {"KeyR"}},
            {"E", 1.0, false, {"KeyE"}},
            {"W", 1.0, false, {"KeyW"}},
            {"Q", 1.0, false, {"KeyQ"}},
            {"TAB", 1.35, false, {"Tab"}},
        },
        // Row 3 (BOTTOM — ESC / Number row closest to viewer)
        {
            {"⌫", 1.45, false, {"Backspace", "Delete"}},
            {"0", 1.0, false, {"Digit0", "Minus", "Equal"}},
            {"9", 1.0, false, {"Digit9"}},
            {"8", 1.0, false, {"Digit8"}},
            {"7", 1.0, false, {"Digit7"}},
            {"6", 1.0, false, {"Digit6"}},
            {"5", 1.0, false, {"Digit5"}},
            {"4", 1.0, false, {"Digit4"}},
            {"3", 1.0, false, {"Digit3"}},
            {"2", 1.0, false, {"Digit2"}},
            {"1", 1.0, false, {"Digit1"}},
            {"ESC", 1.15, true, {"Escape", "Backquote"}},
        },
    };

    KeycapLayout layout;
    const double padX = 6.0;
    const double padY = 5.0;
    const double gapX = 2.0;
    const double gapY = 2.2;
    const double innerW = kb.w - padX * 2.0;
    const double innerH = kb.h - padY * 2.0 - 2.0;
    const double rowH = (innerH - gapY * static_cast<double>(rows.size() - 1)) / static_cast<double>(rows.size());
    const double kbCenterX = kb.x + kb.w * 0.5;

    for (size_t rowIdx = 0; rowIdx < rows.size(); ++rowIdx) {
        const auto& row = rows[rowIdx];
        double totalUnits = 0.0;
        for (const auto& k : row) totalUnits += k.w;
        const double unitW = (innerW - gapX * static_cast<double>(row.size() - 1)) / totalUnits;
        double cursorX = kb.x + padX;
        const double y = kb.y + padY + static_cast<double>(rowIdx) * (rowH + gapY);

        for (const auto& k : row) {
            const double w = k.w * unitW;
            const int idx = static_cast<int>(layout.keys.size());
            const double cx = cursorX + w * 0.5;
            const double cy = y + rowH * 0.5;
            bool isSpace = false;
            std::vector<std::string> codeVec;
            codeVec.reserve(k.codes.size());
            for (const char* c : k.codes) {
                std::string cs(c);
                if (cs == "Space") isSpace = true;
                codeVec.push_back(cs);
                layout.codeToIdx[cs] = idx;
            }
            const bool isLeftHand = isSpace ? false : (cx < kbCenterX);

            KeycapRect rect;
            rect.idx = idx;
            rect.x = cursorX;
            rect.y = y;
            rect.w = w;
            rect.h = rowH;
            rect.cx = cx;
            rect.cy = cy;
            rect.isLeftHand = isLeftHand;
            rect.accent = k.accent;
            rect.label = k.label;
            rect.codes = std::move(codeVec);
            layout.keys.push_back(std::move(rect));

            cursorX += w + gapX;
        }
    }
    return layout;
}

inline bool isInPetZone(const PetZone& z, double x, double y) {
    if (z.rx <= 1e-3 || z.ry <= 1e-3) return false;
    const double dx = (x - z.cx) / z.rx;
    const double dy = (y - z.cy) / z.ry;
    return dx * dx + dy * dy <= 1.0;
}

// --- Locale-independent minimal JSON parser & CSS color parser ---

namespace detail {

inline bool parseAsciiDouble(const std::string& s, size_t start, size_t* endPos, double& outVal) {
    size_t i = start;
    const size_t n = s.size();
    while (i < n && std::isspace(static_cast<unsigned char>(s[i]))) ++i;
    if (i >= n) return false;

    double sign = 1.0;
    if (s[i] == '-') {
        sign = -1.0;
        ++i;
    } else if (s[i] == '+') {
        ++i;
    }

    bool hasDigits = false;
    double val = 0.0;
    while (i < n && s[i] >= '0' && s[i] <= '9') {
        val = val * 10.0 + static_cast<double>(s[i] - '0');
        hasDigits = true;
        ++i;
    }

    if (i < n && s[i] == '.') {
        ++i;
        double frac = 0.1;
        while (i < n && s[i] >= '0' && s[i] <= '9') {
            val += static_cast<double>(s[i] - '0') * frac;
            frac *= 0.1;
            hasDigits = true;
            ++i;
        }
    }
    if (!hasDigits) return false;

    if (i < n && (s[i] == 'e' || s[i] == 'E')) {
        size_t expStart = i++;
        int expSign = 1;
        if (i < n && (s[i] == '+' || s[i] == '-')) {
            if (s[i] == '-') expSign = -1;
            ++i;
        }
        int expVal = 0;
        bool hasExpDigits = false;
        while (i < n && s[i] >= '0' && s[i] <= '9') {
            if (expVal < 1000) expVal = expVal * 10 + (s[i] - '0');
            hasExpDigits = true;
            ++i;
        }
        if (!hasExpDigits) {
            i = expStart;
        } else {
            val *= std::pow(10.0, static_cast<double>(expSign * expVal));
        }
    }

    outVal = sign * val;
    if (endPos) *endPos = i;
    return true;
}

inline int hexDigit(char c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return 10 + (c - 'a');
    if (c >= 'A' && c <= 'F') return 10 + (c - 'A');
    return -1;
}

inline bool parseCssColor(const std::string& raw, ColorRGBA& out) {
    std::string s;
    for (char c : raw) {
        if (!std::isspace(static_cast<unsigned char>(c))) s.push_back(c);
    }
    if (s.empty()) return false;

    if (s[0] == '#') {
        if (s.size() == 7 || s.size() == 9) {
            int h[8] = {};
            const size_t digits = s.size() - 1;
            for (size_t i = 0; i < digits; ++i) {
                h[i] = hexDigit(s[i + 1]);
                if (h[i] < 0) return false;
            }
            out.r = static_cast<uint8_t>((h[0] << 4) | h[1]);
            out.g = static_cast<uint8_t>((h[2] << 4) | h[3]);
            out.b = static_cast<uint8_t>((h[4] << 4) | h[5]);
            out.a = digits == 8 ? static_cast<uint8_t>((h[6] << 4) | h[7]) : 255;
            return true;
        }
        if (s.size() == 4) {
            int r = hexDigit(s[1]), g = hexDigit(s[2]), b = hexDigit(s[3]);
            if (r < 0 || g < 0 || b < 0) return false;
            out.r = static_cast<uint8_t>((r << 4) | r);
            out.g = static_cast<uint8_t>((g << 4) | g);
            out.b = static_cast<uint8_t>((b << 4) | b);
            out.a = 255;
            return true;
        }
        return false;
    }

    std::string lower = s;
    for (char& c : lower) c = static_cast<char>(std::tolower(static_cast<unsigned char>(c)));
    if ((lower.rfind("rgba(", 0) == 0 || lower.rfind("rgb(", 0) == 0) && lower.back() == ')') {
        const bool hasAlpha = lower[3] == 'a';
        const size_t openPos = lower.find('(');
        std::string inner = lower.substr(openPos + 1, lower.size() - openPos - 2);
        std::vector<double> vals;
        size_t pos = 0;
        while (pos < inner.size()) {
            size_t comma = inner.find(',', pos);
            std::string part = (comma == std::string::npos) ? inner.substr(pos) : inner.substr(pos, comma - pos);
            double v = 0.0;
            size_t endP = 0;
            if (!parseAsciiDouble(part, 0, &endP, v)) return false;
            vals.push_back(v);
            if (comma == std::string::npos) break;
            pos = comma + 1;
        }
        if ((hasAlpha && vals.size() != 4) || (!hasAlpha && vals.size() != 3)) return false;
        out.r = static_cast<uint8_t>(clampVal(std::round(vals[0]), 0.0, 255.0));
        out.g = static_cast<uint8_t>(clampVal(std::round(vals[1]), 0.0, 255.0));
        out.b = static_cast<uint8_t>(clampVal(std::round(vals[2]), 0.0, 255.0));
        out.a = hasAlpha ? static_cast<uint8_t>(clampVal(std::round(vals[3] * 255.0), 0.0, 255.0)) : 255;
        return true;
    }
    return false;
}

struct JsonValue {
    enum class Type { Null, Bool, Number, String, Array, Object };
    Type type = Type::Null;
    bool boolVal = false;
    double numVal = 0.0;
    std::string strVal;
    std::vector<JsonValue> arrVal;
    std::map<std::string, JsonValue> objVal;

    const JsonValue* get(const std::string& key) const {
        if (type != Type::Object) return nullptr;
        auto it = objVal.find(key);
        return it == objVal.end() ? nullptr : &it->second;
    }

    bool asString(std::string& out) const {
        if (type != Type::String) return false;
        out = strVal;
        return true;
    }

    bool asDouble(double& out) const {
        if (type != Type::Number) return false;
        out = numVal;
        return true;
    }

    bool asBool(bool& out) const {
        if (type != Type::Bool) return false;
        out = boolVal;
        return true;
    }
};

class JsonParser {
public:
    explicit JsonParser(const std::string& src) : src_(src) {}

    bool parse(JsonValue& out, std::string& err) {
        skipWs();
        if (pos_ + 3 <= src_.size() &&
            static_cast<unsigned char>(src_[0]) == 0xEF &&
            static_cast<unsigned char>(src_[1]) == 0xBB &&
            static_cast<unsigned char>(src_[2]) == 0xBF) {
            pos_ = 3;
            skipWs();
        }
        if (!parseValue(out, err, 0)) return false;
        skipWs();
        if (pos_ != src_.size()) {
            err = "Unexpected trailing characters in JSON";
            return false;
        }
        return true;
    }

private:
    const std::string& src_;
    size_t pos_ = 0;

    void skipWs() {
        while (pos_ < src_.size() && std::isspace(static_cast<unsigned char>(src_[pos_]))) {
            ++pos_;
        }
    }

    static void appendUtf8(std::string& out, uint32_t cp) {
        if (cp <= 0x7F) {
            out.push_back(static_cast<char>(cp));
        } else if (cp <= 0x7FF) {
            out.push_back(static_cast<char>(0xC0 | (cp >> 6)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else if (cp <= 0xFFFF) {
            out.push_back(static_cast<char>(0xE0 | (cp >> 12)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        } else if (cp <= 0x10FFFF) {
            out.push_back(static_cast<char>(0xF0 | (cp >> 18)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 12) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | ((cp >> 6) & 0x3F)));
            out.push_back(static_cast<char>(0x80 | (cp & 0x3F)));
        }
    }

    bool parseHex4(uint32_t& codeUnit) {
        if (pos_ + 4 > src_.size()) return false;
        uint32_t v = 0;
        for (int i = 0; i < 4; ++i) {
            int d = hexDigit(src_[pos_++]);
            if (d < 0) return false;
            v = (v << 4) | static_cast<uint32_t>(d);
        }
        codeUnit = v;
        return true;
    }

    bool parseString(std::string& out, std::string& err) {
        if (pos_ >= src_.size() || src_[pos_] != '"') {
            err = "Expected '\"'";
            return false;
        }
        ++pos_;
        out.clear();
        while (pos_ < src_.size()) {
            char c = src_[pos_++];
            if (c == '"') return true;
            if (static_cast<unsigned char>(c) < 0x20) {
                err = "Unescaped control char in JSON string";
                return false;
            }
            if (c == '\\') {
                if (pos_ >= src_.size()) {
                    err = "Unterminated escape sequence";
                    return false;
                }
                char esc = src_[pos_++];
                switch (esc) {
                    case '"': out.push_back('"'); break;
                    case '\\': out.push_back('\\'); break;
                    case '/': out.push_back('/'); break;
                    case 'b': out.push_back('\b'); break;
                    case 'f': out.push_back('\f'); break;
                    case 'n': out.push_back('\n'); break;
                    case 'r': out.push_back('\r'); break;
                    case 't': out.push_back('\t'); break;
                    case 'u': {
                        uint32_t u1 = 0;
                        if (!parseHex4(u1)) {
                            err = "Invalid \\u escape";
                            return false;
                        }
                        if (u1 >= 0xD800 && u1 <= 0xDBFF && pos_ + 2 <= src_.size() &&
                            src_[pos_] == '\\' && src_[pos_ + 1] == 'u') {
                            pos_ += 2;
                            uint32_t u2 = 0;
                            if (!parseHex4(u2) || u2 < 0xDC00 || u2 > 0xDFFF) {
                                err = "Invalid UTF-16 surrogate pair";
                                return false;
                            }
                            uint32_t cp = 0x10000 + (((u1 - 0xD800) << 10) | (u2 - 0xDC00));
                            appendUtf8(out, cp);
                        } else {
                            appendUtf8(out, u1);
                        }
                        break;
                    }
                    default:
                        err = "Unknown escape sequence in JSON string";
                        return false;
                }
            } else {
                out.push_back(c);
            }
        }
        err = "Unterminated JSON string";
        return false;
    }

    bool parseValue(JsonValue& out, std::string& err, int depth) {
        if (depth > 32) {
            err = "JSON nesting too deep";
            return false;
        }
        skipWs();
        if (pos_ >= src_.size()) {
            err = "Unexpected end of JSON";
            return false;
        }
        char c = src_[pos_];
        if (c == '{') {
            ++pos_;
            out.type = JsonValue::Type::Object;
            skipWs();
            if (pos_ < src_.size() && src_[pos_] == '}') {
                ++pos_;
                return true;
            }
            while (pos_ < src_.size()) {
                skipWs();
                std::string key;
                if (!parseString(key, err)) return false;
                skipWs();
                if (pos_ >= src_.size() || src_[pos_] != ':') {
                    err = "Expected ':' in JSON object";
                    return false;
                }
                ++pos_;
                JsonValue val;
                if (!parseValue(val, err, depth + 1)) return false;
                out.objVal[std::move(key)] = std::move(val);
                skipWs();
                if (pos_ < src_.size() && src_[pos_] == ',') {
                    ++pos_;
                    continue;
                }
                if (pos_ < src_.size() && src_[pos_] == '}') {
                    ++pos_;
                    return true;
                }
                err = "Expected ',' or '}' in JSON object";
                return false;
            }
            err = "Unterminated JSON object";
            return false;
        }
        if (c == '[') {
            ++pos_;
            out.type = JsonValue::Type::Array;
            skipWs();
            if (pos_ < src_.size() && src_[pos_] == ']') {
                ++pos_;
                return true;
            }
            while (pos_ < src_.size()) {
                JsonValue elem;
                if (!parseValue(elem, err, depth + 1)) return false;
                out.arrVal.push_back(std::move(elem));
                skipWs();
                if (pos_ < src_.size() && src_[pos_] == ',') {
                    ++pos_;
                    continue;
                }
                if (pos_ < src_.size() && src_[pos_] == ']') {
                    ++pos_;
                    return true;
                }
                err = "Expected ',' or ']' in JSON array";
                return false;
            }
            err = "Unterminated JSON array";
            return false;
        }
        if (c == '"') {
            out.type = JsonValue::Type::String;
            return parseString(out.strVal, err);
        }
        if (c == 't' && src_.compare(pos_, 4, "true") == 0) {
            pos_ += 4;
            out.type = JsonValue::Type::Bool;
            out.boolVal = true;
            return true;
        }
        if (c == 'f' && src_.compare(pos_, 5, "false") == 0) {
            pos_ += 5;
            out.type = JsonValue::Type::Bool;
            out.boolVal = false;
            return true;
        }
        if (c == 'n' && src_.compare(pos_, 4, "null") == 0) {
            pos_ += 4;
            out.type = JsonValue::Type::Null;
            return true;
        }
        if (c == '-' || (c >= '0' && c <= '9')) {
            size_t endP = pos_;
            double v = 0.0;
            if (!parseAsciiDouble(src_, pos_, &endP, v)) {
                err = "Invalid number in JSON";
                return false;
            }
            pos_ = endP;
            out.type = JsonValue::Type::Number;
            out.numVal = v;
            return true;
        }
        err = "Unexpected token in JSON";
        return false;
    }
};

inline void readVec2(const JsonValue* obj, Vec2& out) {
    if (!obj || obj->type != JsonValue::Type::Object) return;
    if (const auto* xv = obj->get("x")) xv->asDouble(out.x);
    if (const auto* yv = obj->get("y")) yv->asDouble(out.y);
}

inline void readColorField(const JsonValue* obj, const char* key, ColorRGBA& out) {
    if (!obj) return;
    const auto* v = obj->get(key);
    std::string s;
    if (v && v->asString(s)) {
        ColorRGBA parsed;
        if (parseCssColor(s, parsed)) out = parsed;
    }
}

inline bool isSafeRelativePath(const std::string& p) {
    if (p.empty() || p[0] == '/' || p[0] == '\\') return false;
    if (p.find(':') != std::string::npos) return false;
    if (p.find("..") != std::string::npos) return false;
    return true;
}

} // namespace detail

inline bool parseChibiRigJson(const std::string& jsonText, RigSpec& out, std::string& err) {
    detail::JsonValue root;
    detail::JsonParser parser(jsonText);
    if (!parser.parse(root, err)) return false;
    if (root.type != detail::JsonValue::Type::Object) {
        err = "rig.json root must be a JSON object";
        return false;
    }

    RigSpec rig;
    if (const auto* v = root.get("format")) v->asString(rig.format);
    double fv = 0.0;
    if (const auto* v = root.get("formatVersion"); v && v->asDouble(fv)) {
        rig.formatVersion = static_cast<int>(std::round(fv));
    }
    if (rig.format != "kuro-chibi" || rig.formatVersion != 1) {
        err = "Unsupported rig format or formatVersion";
        return false;
    }

    if (const auto* v = root.get("id")) v->asString(rig.id);
    if (const auto* v = root.get("name")) v->asString(rig.name);
    if (const auto* v = root.get("subtitle")) v->asString(rig.subtitle);
    if (const auto* v = root.get("artScale")) v->asDouble(rig.artScale);

    if (const auto* cv = root.get("canvas"); cv && cv->type == detail::JsonValue::Type::Object) {
        double w = rig.canvasWidth, h = rig.canvasHeight;
        if (const auto* vw = cv->get("width")) vw->asDouble(w);
        if (const auto* vh = cv->get("height")) vh->asDouble(h);
        if (w >= 64.0 && w <= 2048.0) rig.canvasWidth = w;
        if (h >= 64.0 && h <= 2048.0) rig.canvasHeight = h;
    }

    if (const auto* anc = root.get("anchors"); anc && anc->type == detail::JsonValue::Type::Object) {
        detail::readVec2(anc->get("neck"), rig.anchors.neck);
        detail::readVec2(anc->get("faceCenter"), rig.anchors.faceCenter);
        detail::readVec2(anc->get("leftShoulder"), rig.anchors.leftShoulder);
        detail::readVec2(anc->get("rightShoulder"), rig.anchors.rightShoulder);
        if (const auto* lh = anc->get("leftHandTip"); lh && lh->type == detail::JsonValue::Type::Object) {
            detail::readVec2(lh, rig.anchors.leftHandTip);
            rig.anchors.hasLeftHandTip = true;
        }
        if (const auto* rh = anc->get("rightHandTip"); rh && rh->type == detail::JsonValue::Type::Object) {
            detail::readVec2(rh, rig.anchors.rightHandTip);
            rig.anchors.hasRightHandTip = true;
        }
    }
    if (!rig.anchors.hasLeftHandTip) {
        rig.anchors.leftHandTip = {rig.anchors.leftShoulder.x - 29.2, rig.anchors.leftShoulder.y + 42.4};
    }
    if (!rig.anchors.hasRightHandTip) {
        rig.anchors.rightHandTip = {rig.anchors.rightShoulder.x + 29.6, rig.anchors.rightShoulder.y + 43.7};
    }

    if (const auto* p = root.get("parallax"); p && p->type == detail::JsonValue::Type::Object) {
        if (const auto* v = p->get("maxHeadShiftX")) v->asDouble(rig.parallax.maxHeadShiftX);
        if (const auto* v = p->get("maxHeadShiftY")) v->asDouble(rig.parallax.maxHeadShiftY);
        if (const auto* v = p->get("maxHeadTiltDeg")) v->asDouble(rig.parallax.maxHeadTiltDeg);
        if (const auto* v = p->get("backHair")) v->asDouble(rig.parallax.backHair);
        if (const auto* v = p->get("headBase")) v->asDouble(rig.parallax.headBase);
        if (const auto* v = p->get("face")) v->asDouble(rig.parallax.face);
        detail::readVec2(p->get("pupils"), rig.parallax.pupils);
        if (const auto* v = p->get("frontHair")) v->asDouble(rig.parallax.frontHair);
    }

    if (const auto* socks = root.get("eyeSockets"); socks && socks->type == detail::JsonValue::Type::Array) {
        for (const auto& item : socks->arrVal) {
            if (item.type != detail::JsonValue::Type::Object) continue;
            EyeSocket es;
            if (const auto* v = item.get("cx")) v->asDouble(es.cx);
            if (const auto* v = item.get("cy")) v->asDouble(es.cy);
            if (const auto* v = item.get("rx")) v->asDouble(es.rx);
            if (const auto* v = item.get("ry")) v->asDouble(es.ry);
            if (const auto* v = item.get("rotDeg")) v->asDouble(es.rotDeg);
            rig.eyeSockets.push_back(es);
        }
    }

    if (const auto* pz = root.get("petZone"); pz && pz->type == detail::JsonValue::Type::Object) {
        if (const auto* v = pz->get("cx")) v->asDouble(rig.petZone.cx);
        if (const auto* v = pz->get("cy")) v->asDouble(rig.petZone.cy);
        if (const auto* v = pz->get("rx")) v->asDouble(rig.petZone.rx);
        if (const auto* v = pz->get("ry")) v->asDouble(rig.petZone.ry);
    }

    if (const auto* d = root.get("desk"); d && d->type == detail::JsonValue::Type::Object) {
        if (const auto* v = d->get("mousePlacement")) v->asString(rig.desk.mousePlacement);
        if (const auto* kb = d->get("keyboard"); kb && kb->type == detail::JsonValue::Type::Object) {
            if (const auto* v = kb->get("x")) v->asDouble(rig.desk.keyboard.x);
            if (const auto* v = kb->get("y")) v->asDouble(rig.desk.keyboard.y);
            if (const auto* v = kb->get("w")) v->asDouble(rig.desk.keyboard.w);
            if (const auto* v = kb->get("h")) v->asDouble(rig.desk.keyboard.h);
            if (const auto* v = kb->get("radius")) v->asDouble(rig.desk.keyboard.radius);
            if (const auto* v = kb->get("depth")) v->asDouble(rig.desk.keyboard.depth);
        }
        if (const auto* mg = d->get("mouse"); mg && mg->type == detail::JsonValue::Type::Object) {
            if (const auto* v = mg->get("cx")) v->asDouble(rig.desk.mouse.cx);
            if (const auto* v = mg->get("cy")) v->asDouble(rig.desk.mouse.cy);
            if (const auto* v = mg->get("rx")) v->asDouble(rig.desk.mouse.rx);
            if (const auto* v = mg->get("ry")) v->asDouble(rig.desk.mouse.ry);
        }
        detail::readColorField(d, "outline", rig.desk.outline);
        detail::readColorField(d, "caseTop", rig.desk.caseTop);
        detail::readColorField(d, "caseSide", rig.desk.caseSide);
        detail::readColorField(d, "plate", rig.desk.plate);
        detail::readColorField(d, "keyTop", rig.desk.keyTop);
        detail::readColorField(d, "keySide", rig.desk.keySide);
        detail::readColorField(d, "accentTop", rig.desk.accentTop);
        detail::readColorField(d, "accentSide", rig.desk.accentSide);
        detail::readColorField(d, "pressTop", rig.desk.pressTop);
        detail::readColorField(d, "pressSide", rig.desk.pressSide);
        detail::readColorField(d, "pressGlow", rig.desk.pressGlow);
        detail::readColorField(d, "mouseTop", rig.desk.mouseTop);
        detail::readColorField(d, "mouseSide", rig.desk.mouseSide);
        detail::readColorField(d, "mouseClick", rig.desk.mouseClick);
        detail::readColorField(d, "mouseWheel", rig.desk.mouseWheel);
        detail::readColorField(d, "shadow", rig.desk.shadow);
    }

    if (const auto* layers = root.get("layers"); layers && layers->type == detail::JsonValue::Type::Object) {
        for (const auto& kv : layers->objVal) {
            std::string p;
            if (kv.second.asString(p) && detail::isSafeRelativePath(p)) {
                rig.layers[kv.first] = p;
            }
        }
    }

    if (const auto* exprs = root.get("expressions"); exprs && exprs->type == detail::JsonValue::Type::Object) {
        for (const auto& kv : exprs->objVal) {
            std::string p;
            if (kv.second.asString(p) && detail::isSafeRelativePath(p)) {
                rig.expressions[kv.first] = p;
            }
        }
    }

    if (const auto* labels = root.get("expressionLabels"); labels && labels->type == detail::JsonValue::Type::Object) {
        for (const auto& kv : labels->objVal) {
            std::string lbl;
            if (kv.second.asString(lbl)) {
                rig.expressionLabels[kv.first] = lbl;
            }
        }
    }

    if (const auto* accs = root.get("accessories"); accs && accs->type == detail::JsonValue::Type::Array) {
        for (const auto& item : accs->arrVal) {
            if (item.type != detail::JsonValue::Type::Object) continue;
            AccessorySpec acc;
            if (const auto* v = item.get("id")) v->asString(acc.id);
            if (const auto* v = item.get("label")) v->asString(acc.label);
            if (const auto* v = item.get("file")) v->asString(acc.file);
            if (const auto* v = item.get("zSlot")) v->asString(acc.zSlot);
            if (const auto* v = item.get("parallaxFactor"); v && v->asDouble(acc.parallaxFactor)) {
                acc.hasParallaxFactor = true;
            }
            if (const auto* v = item.get("defaultEnabled")) v->asBool(acc.defaultEnabled);
            if (const auto* v = item.get("swayFactor"); v && v->asDouble(acc.swayFactor)) {
                acc.hasSwayFactor = true;
            }
            if (!acc.id.empty() && detail::isSafeRelativePath(acc.file)) {
                if (acc.label.empty()) acc.label = acc.id;
                rig.accessories.push_back(std::move(acc));
            }
        }
    }

    if (rig.layers.empty() && rig.expressions.empty()) {
        err = "rig.json does not define any layers or expressions";
        return false;
    }

    out = std::move(rig);
    return true;
}

} // namespace chibi
