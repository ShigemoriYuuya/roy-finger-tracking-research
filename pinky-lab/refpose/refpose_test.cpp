// PINKY_WIP 02L1: checks of the reference pose reader on the mock source only (no OpenVR call).
#include <openvr.h>
#include "refpose_core.hpp"
#include <iostream>
#include <sstream>
#include <string>

using namespace refpose;

static int failures = 0;
static void expect(bool ok, const std::string& what) {
    if (!ok) { ++failures; std::cerr << "FAIL " << what << "\n"; }
}
static bool has(const Report& r, const std::string& note) {
    for (const auto& n : r.notes) if (n.find(note) != std::string::npos) return true;
    return false;
}
static Report run(const std::string& sc, const std::string& side = "right") {
    Mock m(sc);
    return read_static(m, side);
}

int main() {
    {
        Report r = run("ok");
        for (const char* p : {"BindPose", "OpenHand", "Fist", "GripLimit"})
            expect(r.status[p] == "ok", std::string("ok ") + p + " " + r.status[p]);
        expect(r.notes.empty(), "ok has no notes");
        expect(r.model_err_mm["Fist"] < 0.01 && r.model_err_deg["Fist"] < 0.01,
               "model space consistent " + std::to_string(r.model_err_mm["Fist"]) + " " +
               std::to_string(r.model_err_deg["Fist"]));
        const double fist = qangle(q_of(r.poses["Fist"]["Parent"].b[23]), q_of(r.poses["OpenHand"]["Parent"].b[23]));
        expect(std::fabs(fist - 80.0) < 0.01, "Fist joint 23 is 80 deg from OpenHand");
        std::ostringstream o;
        write_json(o, r);
        const std::string j = o.str();
        expect(j.find("\"units\"") != std::string::npos && j.find("\"Fist\"") != std::string::npos, "json");
        expect(j.find("\"2\":") == std::string::npos, "only the kept bones are written");
    }
    {
        Report r = run("ok", "left");
        expect(r.status["OpenHand"] == "ok", "left side mock");
    }
    expect(run("missing_fist").status["Fist"].find("取得できない") != std::string::npos, "missing Fist");
    expect(run("missing_fist").status["OpenHand"] == "ok", "missing Fist keeps OpenHand");
    expect(run("nan_fist").status["Fist"].find("異常値") != std::string::npos, "non-finite Fist");
    expect(run("identical").status["Fist"].find("全関節が同じ値") != std::string::npos, "identical joints");
    expect(run("fist_equals_open").status["Fist"].find("OpenHand と同じ") != std::string::npos,
           "Fist = OpenHand: " + run("fist_equals_open").status["Fist"]);
    {
        Report r = run("wrong_hand");
        expect(has(r, "左右違い"), "wrong hand noted");
        expect(r.status["Fist"].find("未評価") == 0, "wrong hand: unevaluated");
    }
    {
        Report r = run("switch");
        expect(has(r, "切り替わった"), "source switch noted");
        expect(r.status["OpenHand"].find("未評価") == 0, "switch: unevaluated");
    }
    {
        Report r = run("bones30");
        expect(has(r, "骨数"), "bone count noted");
        expect(r.poses.empty(), "30 bones: no reference read");
    }
    expect(has(run("parent"), "親表"), "parent table noted");
    expect(run("parent").status["Fist"].find("未評価") == 0, "parent: unevaluated");
    expect(!run("inactive").start_error.empty(), "inactive action");
    expect(run("model_mismatch").status["Fist"].find("整合しない") != std::string::npos, "model mismatch");
    {
        Mock m("ok");
        Report r = read_dynamic(m, "right", 2);
        expect(r.rows.size() > 150 && r.rows.size() < 200, "dynamic rows ~ 11 ms for 2 s");
        expect(r.notes.empty(), "dynamic ok");
        Mock m2("switch");
        Report r2 = read_dynamic(m2, "right", 2);
        expect(has(r2, "切り替わった") && r2.rows.size() <= 2, "dynamic stops on a switch");
        Mock m3("ok");
        expect(read_dynamic(m3, "right", 60).rows.size() < 1900, "dynamic capped at 20 s");
    }
    std::cout << (failures ? "FAILED " : "OK ") << failures << "\n";
    return failures ? 1 : 0;
}
