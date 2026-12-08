"""共用灯令 + 报告复用/换版领单的端到端 HTTP 冒烟（对真实 uvicorn 服务）。

用法：
    .venv/bin/python scripts/smoke_shared_flow.py [BASE_URL]
默认 http://127.0.0.1:8012

前置：已用新代码启动服务，且使用**全新数据库**（首启自动种子 1 号风险表）。
若服务的 DB 文件在本机可访问（例如本地 uvicorn 设了 DB_PATH），
会额外直接清空某编号 check_json 验证“旧库缺报告按编号补算”；
容器内 DB 不可见时该段自动跳过（同逻辑已由 tests/test_report_flow.py 覆盖）。

退出码非 0 表示有断言失败。
"""

from __future__ import annotations

import json
import sqlite3
import sys
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parent.parent
BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8012"

PASS = 0
FAILURES: list[str] = []


def step(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if cond:
        PASS += 1
        print(f"  PASS  {name}" + (f"  [{detail}]" if detail else ""))
    else:
        FAILURES.append(f"{name} {detail}")
        print(f"  FAIL  {name}  {detail}")


def load_example(name: str) -> dict:
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


def validate_witness(payload: dict, w: dict) -> list[str]:
    problems: list[str] = []
    cues = {c["code"]: c for c in payload["cues"]}
    for code, t in w.items():
        if code not in cues:
            problems.append(f"未知口令 {code}")
        elif not (cues[code]["earliest"] <= t <= cues[code]["latest"]):
            problems.append(f"{code}={t} 越界")
    for con in payload.get("constraints", []):
        if w[con["after"]] - w[con["before"]] < con["min_interval"]:
            problems.append(f"约束 {con['before']}->{con['after']} 违反")
    for sc in payload.get("scene_changes", []):
        if not w[sc["start"]] < w[sc["finish"]]:
            problems.append(f"{sc['code']} 开工未早于收工")
        if not w[sc["lights_out"]] < w[sc["lights_on"]]:
            problems.append(f"{sc['code']} 熄灯未早于亮灯")
    return problems


def wait_for_health(client: httpx.Client, tries: int = 40) -> dict:
    for _ in range(tries):
        try:
            r = client.get("/api/health", timeout=2)
            if r.status_code == 200:
                return r.json()
        except httpx.TransportError:
            pass
        time.sleep(0.5)
    raise RuntimeError(f"服务在 {tries * 0.5}s 内未就绪：{BASE}")


def main() -> int:
    print(f"== 共用灯令/报告复用 冒烟目标：{BASE} ==")
    shared = load_example("sheet_shared_lights.json")
    safe = load_example("sheet_safe.json")
    bad = load_example("sheet_infeasible.json")

    with httpx.Client(base_url=BASE, timeout=20) as client:
        health = wait_for_health(client)
        step("健康检查 ok", health.get("ok") is True, json.dumps(health, ensure_ascii=False))
        step("全新库种子当前编号=1", health.get("current_number") == 1,
             f"current={health.get('current_number')}")
        db_path = health.get("db_path") or ""
        print(f"    服务 DB_PATH = {db_path}")

        # 0. /docs 与新示例接口
        r = client.get("/docs")
        step("GET /docs 200 Swagger", r.status_code == 200 and "swagger" in r.text.lower())
        r = client.get("/api/examples/shared")
        step("GET /api/examples/shared 200 且 5 景",
             r.status_code == 200 and len(r.json()["sheet"]["scene_changes"]) == 5)
        r = client.get("/api/rules")
        rules = r.json()
        step("/api/rules 说明共用推算与报告复用",
             "shared_light_cue_solve" in rules and "report_reuse" in rules)

        # 1. 无状态核查共用灯令表：次数与逐景结论
        r = client.post("/api/verify", json=shared)
        step("POST /api/verify shared 200", r.status_code == 200, r.text[:200])
        rep = r.json()
        st = rep.get("solver_stats", {})
        step("shared 基础可行", rep.get("solvable") is True)
        step("shared BF 总次数=4", st.get("bf_runs_total") == 4, json.dumps(st, ensure_ascii=False))
        step("shared 旧法等价次数=12",
             st.get("legacy_per_scene_equivalent_bf_runs") == 12, str(st.get("legacy_per_scene_equivalent_bf_runs")))
        step("shared 共用 LO/ON 推算各 1 次",
             st.get("breakdown", {}).get("shared_lights_out_derivation") == 1
             and st.get("breakdown", {}).get("shared_lights_on_derivation") == 1)
        step("shared 不同灯令数均为 1",
             st.get("distinct_lights_out_cues") == 1 and st.get("distinct_lights_on_cues") == 1)
        codes = {s["code"]: s for s in rep["scenes"]}
        step("五景齐全", set(codes) == {"SC1", "SC2", "SC3", "SC4", "SC5"}, str(set(codes)))
        step("SC1/SC2 仅 A", codes["SC1"]["branch_start_before_lights_out_feasible"]
             and not codes["SC1"]["branch_finish_after_lights_on_feasible"]
             and codes["SC2"]["branch_start_before_lights_out_feasible"]
             and not codes["SC2"]["branch_finish_after_lights_on_feasible"])
        step("SC3 全暗", not codes["SC3"]["exposed"])
        step("SC4 仅 B", not codes["SC4"]["branch_start_before_lights_out_feasible"]
             and codes["SC4"]["branch_finish_after_lights_on_feasible"])
        step("SC5 双分支且取 A",
             codes["SC5"]["branch_start_before_lights_out_feasible"]
             and codes["SC5"]["branch_finish_after_lights_on_feasible"]
             and codes["SC5"]["violation"] == "start_before_lights_out")

        w1 = codes["SC1"]["witness_schedule"]
        w2 = codes["SC2"]["witness_schedule"]
        w5 = codes["SC5"]["witness_schedule"]
        w4 = codes["SC4"]["witness_schedule"]
        step("SC1/SC2/SC5 共用同一份 LO 见证对象内容",
             w1 == w2 == w5 and codes["SC1"]["witness_source"] == "shared_lights_out:LO"
             and codes["SC5"]["witness_source"] == "shared_lights_out:LO",
             f"sources={codes['SC1']['witness_source']},{codes['SC5']['witness_source']}")
        step("SC4 见证来自 ON 共用推算",
             codes["SC4"]["witness_source"] == "shared_lights_on:ON")
        for code, w, expect in (("SC1", w1, "A"), ("SC2", w2, "A"),
                                 ("SC5", w5, "A"), ("SC4", w4, "B")):
            problems = validate_witness(shared, w)
            step(f"{code} 见证覆盖全部 {len(shared['cues'])} 条口令且合法",
                 w is not None and len(w) == len(shared["cues"]) and not problems,
                 str(problems))
            if expect == "A":
                step(f"{code} 见证确实开工早于 LO", w["S" + code[-1]] < w["LO"]
                     if code != "SC5" else w["S5"] < w["LO"],
                     f"S={w.get('S' + code[-1])} LO={w['LO']}")
            else:
                step("SC4 见证确实收工晚于 ON", w4["F4"] > w4["ON"],
                     f"F4={w4['F4']} ON={w4['ON']}")
        print(f"    LO 共用见证关键值：LO={w1['LO']} S1={w1['S1']} S2={w1['S2']} S5={w1['S5']}")
        print(f"    ON 共用见证关键值：ON={w4['ON']} F4={w4['F4']}")

        # 2. 种子 1 号仍按原流程被拦截
        r = client.post("/api/claim", json={"number": 1, "claimant": "舞监"})
        step("种子 1 号领单 409 scene_exposed",
             r.status_code == 409 and r.json().get("error") == "scene_exposed",
             f"status={r.status_code}")
        r = client.get("/api/revisions/1")
        step("1 号报告来源 stored（种子已存新报告）",
             r.json().get("report_source") == "stored"
             and r.json()["report"]["solver_stats"]["bf_runs_total"] == 6,
             r.json().get("report_source"))

        # 3. 旧库缺报告补算（仅当 DB 文件在本机可访问）
        db_file = Path(db_path) if db_path else None
        if db_file is not None and db_file.exists():
            print(f"    检测到本机 DB 文件 {db_file}，执行缺报告补算演练")
            conn = sqlite3.connect(str(db_file), timeout=30)
            try:
                conn.execute("UPDATE revision SET check_json=NULL WHERE number=1")
                conn.commit()
            finally:
                conn.close()
            r = client.get("/api/revisions/1")
            body = r.json()
            step("清空 1 号报告后 GET 触发补算 source=backfilled",
                 r.status_code == 200 and body.get("report_source") == "backfilled"
                 and "solver_stats" in body["report"], body.get("report_source"))
            conn = sqlite3.connect(str(db_file), timeout=30)
            try:
                row = conn.execute(
                    "SELECT check_json FROM revision WHERE number=1").fetchone()
            finally:
                conn.close()
            step("补算报告已回存 check_json", bool(row[0]))
            r = client.get("/api/revisions/1")
            step("回存后再查 source=stored", r.json().get("report_source") == "stored")
            # 当前号缺报告领单也应补算后按存报告口径拦截
            conn = sqlite3.connect(str(db_file), timeout=30)
            try:
                conn.execute("UPDATE revision SET check_json=NULL WHERE number=1")
                conn.commit()
            finally:
                conn.close()
            r = client.post("/api/claim", json={"number": 1})
            step("缺报告的当前(1)领单仍 409 且响应带 backfilled 报告",
                 r.status_code == 409 and r.json().get("report_source") == "backfilled"
                 and r.json()["error"] == "scene_exposed",
                 f"status={r.status_code} source={r.json().get('report_source')}")
        else:
            print(f"    SKIP  DB 文件 {db_path!r} 不在冒烟脚本主机可见路径，"
                  "缺报告补算由 tests/test_report_flow.py 覆盖")

        # 4. 提交共用灯令修订 -> 2 号当前（带露景，领单被拦）
        r = client.post("/api/revisions", json=shared)
        step("提交 shared 修订 201", r.status_code == 201, r.text[:300])
        body = r.json()
        step("新编号 2 且当前", body["revision"]["number"] == 2
             and body["revision"]["is_current"] is True)
        step("2 号报告即提交时一次核查的存报告",
             body.get("report_source") == "stored"
             and body["report"]["solver_stats"]["bf_runs_total"] == 4)
        r = client.post("/api/claim", json={"number": 2, "claimant": "舞监·共用灯令"})
        step("2 号（有露景）领单 409", r.status_code == 409
             and r.json().get("error") == "scene_exposed", f"status={r.status_code}")
        step("2 号拒领报告含共用统计与见证来源",
             r.json()["report"]["solver_stats"]["bf_runs_total"] == 4
             and any(s.get("witness_source", "").startswith("shared_")
                     for s in r.json()["report"]["scenes"]))
        r = client.get("/api/revisions/2")
        step("拒领后 2 号仍 open", r.json()["revision"]["claim_state"] == "open")

        # 5. 无解修订退回，不产生编号
        r = client.post("/api/revisions", json=bad)
        step("无解修订 409 退回", r.status_code == 409
             and r.json().get("error") == "revision_infeasible", r.text[:150])
        r = client.get("/api/revisions")
        nums = [x["number"] for x in r.json()["revisions"]]
        step("编号列表 [2,1]，无解修订未入库", nums == [2, 1], str(nums))

        # 6. 安全修订 -> 3 号全暗可领
        r = client.post("/api/revisions", json=safe)
        step("安全修订 201 为 3 号", r.status_code == 201
             and r.json()["revision"]["number"] == 3, r.text[:200])
        step("3 号 all_dark / claimable",
             r.json()["report"]["all_dark"] is True
             and r.json()["claim_gate"]["claimable"] is True)
        r = client.post("/api/claim", json={"number": 3, "claimant": "舞监·小李"})
        step("领 3 号成功 200", r.status_code == 200 and r.json().get("ok") is True,
             r.text[:200])
        step("成功回执与参考排法",
             r.json()["receipt"]["number"] == 3
             and r.json()["receipt"]["claimant"] == "舞监·小李"
             and bool(r.json().get("reference_schedule")))

        # 7. 换版后旧号拒绝 + 幂等
        r = client.post("/api/claim", json={"number": 2})
        step("旧号 2 → 410 old_sheet_stopped",
             r.status_code == 410 and r.json().get("error") == "old_sheet_stopped"
             and r.json().get("current_number") == 3)
        r = client.post("/api/claim", json={"number": 1})
        step("旧号 1 → 410", r.status_code == 410 and r.json().get("error") == "old_sheet_stopped")
        r = client.post("/api/revisions/3/claim", json={"claimant": "舞监·小李"})
        step("3 号路径式重复领幂等", r.status_code == 200 and r.json().get("already_claimed") is True)

        # 8. 已领状态下无解修订仍退回，状态沿用
        r = client.post("/api/revisions", json=bad)
        step("已领后无解修订仍 409", r.status_code == 409)
        r = client.get("/api/revisions/current")
        cur = r.json()
        step("当前仍 3 号 claimed 且领单人不变",
             cur["revision"]["number"] == 3
             and cur["revision"]["claim_state"] == "claimed"
             and cur["revision"]["claimant"] == "舞监·小李")

        r = client.get("/api/claim-log")
        results = [x["result"] for x in r.json()["logs"]]
        for wanted in ("blocked_exposed", "issued", "stale_number", "already_claimed"):
            step(f"审计含 {wanted}", wanted in results, str(results))

    print(f"\n== 结果：{PASS} 项通过，{len(FAILURES)} 项失败 ==")
    if FAILURES:
        for f in FAILURES:
            print("  -", f)
        return 1
    print("共用灯令/报告复用冒烟全流程通过 ✅")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
