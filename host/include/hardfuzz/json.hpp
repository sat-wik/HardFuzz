// hardfuzz/json.hpp — minimal JSON parser (the subset campaign files need) + a loader.
#pragma once
#include "campaign.hpp"
#include <cctype>
#include <cstdlib>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace hardfuzz {

struct JsonValue {
    enum Type { Null, Bool, Num, Str, Arr, Obj } type = Null;
    bool        b = false;
    double      num = 0;
    std::string str;
    std::vector<JsonValue> arr;
    std::vector<std::pair<std::string, JsonValue>> obj;

    const JsonValue* find(const std::string& k) const {
        for (auto& kv : obj) if (kv.first == k) return &kv.second;
        return nullptr;
    }
    std::string as_str(const std::string& d = "") const { return type == Str ? str : d; }
    int         as_int(int d = 0) const { return type == Num ? (int)num : d; }
};

class JsonParser {
    const std::string& s; std::size_t i = 0; int depth = 0;
    static constexpr int MAX_DEPTH = 8;     // a campaign needs 4; the ESP32's stack is small
public:
    explicit JsonParser(const std::string& str) : s(str) {}
    // Reads {"name": ..., "faults": [ ... ]} and hands over one fault at a time, so the whole
    // file is never in memory as a tree: the ESP32 has no room for a long campaign that way.
    template <class OnField, class OnFault> void campaign(OnField on_field, OnFault on_fault) {
        skip();
        if (peek() != '{') err("a campaign is an object");
        members([&](const std::string& k) {
            skip();
            if (k == "faults" && peek() == '[') elements([&] { on_fault(value()); });
            else                                on_field(k, value());
        });
        skip();
        if (i < s.size()) err("text after the campaign");     // for example a second campaign
    }
private:
    void skip() { while (i < s.size() && (s[i]==' '||s[i]=='\t'||s[i]=='\n'||s[i]=='\r')) i++; }
    [[noreturn]] void err(const char* m) { throw std::runtime_error(std::string("json: ") + m); }
    char peek() { return i < s.size() ? s[i] : '\0'; }

    JsonValue value() {
        skip();
        char c = peek();
        if (c == '{' || c == '[') {
            if (++depth > MAX_DEPTH) err("nested too deep");
            JsonValue v = c == '{' ? object() : array();
            --depth;
            return v;
        }
        if (c == '"') { JsonValue v; v.type = JsonValue::Str; v.str = str_(); return v; }
        if (c == 't' || c == 'f') return boolean();
        if (c == 'n') { i += 4; return JsonValue{}; }
        return number();
    }
    std::string str_() {
        if (peek() != '"') err("expected string");
        i++;
        std::string o;
        while (i < s.size() && s[i] != '"') {
            char c = s[i++];
            if (c == '\\' && i < s.size()) {
                char e = s[i++];
                switch (e) { case 'n':o+='\n';break; case 't':o+='\t';break;
                             case '"':o+='"';break; case '\\':o+='\\';break;
                             case '/':o+='/';break; default:o+=e; }
            } else o += c;
        }
        if (peek() != '"') err("unterminated string");
        i++;
        return o;
    }
    JsonValue boolean() {
        JsonValue v; v.type = JsonValue::Bool;
        if (s.compare(i, 4, "true") == 0) { v.b = true;  i += 4; }
        else                              { v.b = false; i += 5; }
        return v;
    }
    JsonValue number() {
        std::size_t start = i;
        if (peek() == '-') i++;
        while (i < s.size() && (std::isdigit((unsigned char)s[i]) || s[i]=='.' ||
               s[i]=='e' || s[i]=='E' || s[i]=='+' || s[i]=='-')) i++;
        const std::string t = s.substr(start, i - start);
        char* end = nullptr;
        JsonValue v; v.type = JsonValue::Num;
        v.num = std::strtod(t.c_str(), &end);
        if (t.empty() || *end) err("expected a value");      // not 0, which is a valid parameter
        return v;
    }
    // on_element() / on_member(key) must read the value that comes next
    template <class F> void elements(F on_element) {
        i++; skip();
        if (peek() == ']') { i++; return; }
        while (true) {
            on_element(); skip();
            char c = peek();
            if (c == ',') { i++; continue; }
            if (c == ']') { i++; return; }
            err("expected , or ]");
        }
    }
    template <class F> void members(F on_member) {
        i++; skip();
        if (peek() == '}') { i++; return; }
        while (true) {
            skip(); std::string k = str_(); skip();
            if (peek() != ':') err("expected :");
            i++;
            on_member(k); skip();
            char c = peek();
            if (c == ',') { i++; continue; }
            if (c == '}') { i++; return; }
            err("expected , or }");
        }
    }
    JsonValue array() {
        JsonValue v; v.type = JsonValue::Arr;
        elements([&] { v.arr.push_back(value()); });
        return v;
    }
    JsonValue object() {
        JsonValue v; v.type = JsonValue::Obj;
        members([&](const std::string& k) { v.obj.push_back({k, value()}); });
        return v;
    }
};

// One fault. It accepts either role-named params (spi: frame/bit, i2c: byte/stretch_cycles,
// can: bit/width) or generic "a"/"b". Throws on a fault that would test something else than it
// says: a mistyped protocol or expectation, or a number that is missing or does not fit.
inline Fault fault_from_json(const JsonValue& e) {
    Fault f;
    if (auto* p = e.find("id")) f.id = p->as_str();
    const auto bad = [&](const std::string& what) { throw std::runtime_error("fault \"" + f.id + "\": " + what); };
    const auto number = [&](const char* name, const char* generic) {
        const JsonValue* p = e.find(name);
        if (!p) p = e.find(generic);
        if (!p || p->type != JsonValue::Num || !(p->num >= 0 && p->num <= 65535) || p->num != (int)p->num)
            bad(std::string(name) + " must be a whole number from 0 to 65535");
        return (int)p->num;
    };
    if (auto* p = e.find("protocol"))
        if (!protocol_from(p->as_str(), f.proto)) bad("unknown protocol");
    const auto pn = f.param_names();
    f.a = number(pn.first, "a");
    f.b = number(pn.second, "b");
    if (!fault_fits(f)) bad(std::string(pn.first) + " or " + pn.second + " is out of range");
    if (auto* p = e.find("expect"))      f.expect = p->as_str();
    if (f.expect != "detected" && f.expect != "tolerated") bad("expect must be detected or tolerated");
    if (auto* p = e.find("requirement")) f.requirement = p->as_str();
    return f;
}

// A whole campaign from its JSON text. Throws std::exception if it cannot be read.
inline FaultCampaign campaign_from_json(const std::string& text) {
    FaultCampaign c;
    JsonParser(text).campaign(
        [&](const std::string& k, const JsonValue& v) {
            if      (k == "name")     c.name     = v.as_str();
            else if (k == "target")   c.target   = v.as_str();
            else if (k == "standard") c.standard = v.as_str();
        },
        [&](const JsonValue& e) { c.faults.push_back(fault_from_json(e)); });
    return c;
}

}  // namespace hardfuzz
