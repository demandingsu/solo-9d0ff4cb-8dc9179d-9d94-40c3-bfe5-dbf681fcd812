"""报告复用 / 缺报告补算 / 换版领单的进程内流程断言（FastAPI TestClient）。

运行：.venv/bin/python tests/test_report_flow.py

使用独立临时 SQLite（DB_PATH 指向临时目录），启动完整 FastAPI 应用
（含 lifespan 建表与 1 号种子表），并给 ``app.main.analyze`` 包一层计数，
验证：
- 提交修订只触发 1 次完整核查，响应报告即库中存下的版本；
- 之后按编号查表 / 核当前 / 领单均不再求解（复用 check_json）；
- 旧库行 check_json 为空时按编号补算 1 次并回存；
- 无解修订 409 不写库，原表与领单状态沿用；
- 新修订生效后旧号领单 410；当前号仅全暗可领，已领幂等。
"""

from __future__ import annotations

import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_TMP = tempfile.mkdtemp(prefix="cue-report-flow-")
os.environ["DB_PATH"] = str(Path(_TMP) / "cue_report_flow.db")

from fastapi.testclient import TestClient  # noqa: E402

import app.main as main_mod  # noqa: E402
from app.main import app  # noqa: E402

PASS = 0


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS
    if not cond:
        raise AssertionError(f"FAIL: {name} {detail}")
    PASS += 1
    print(f"  ✓ {name}")


def load_example(name: str) -> dict:
    return json.loads((ROOT / "examples" / name).read_text(encoding="utf-8"))


class AnalyzeCounter:
    """包装 app.main.analyze，统计路由流程中的完整核查次数。"""

    def __init__(self) -> None:
        self.calls = 0
        self._orig = main_mod.analyze

    def __call__(self, sheet):
        self.calls += 1
        return self._orig(sheet)

    def install(self) -> None:
        main_mod.analyze = self

    def restore(self) -> None:
        main_mod.analyze = self._orig

    def reset(self) -> None:
        self.calls = 0


def raw_db() -> sqlite3.Connection:
    conn = sqlite3.connect(os.environ["DB_PATH"], timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def null_check_report(number: int) -> None:
    with raw_db() as conn:
        conn.execute("UPDATE revision SET check_json = NULL WHERE number = ?", (number,))
        conn.commit()


def check_report_present(number: int) -> bool:
    with raw_db() as conn:
        row = conn.execute(
            "SELECT check_json FROM revision WHERE number = ?", (number,)
        ).fetchone()
    return bool(row["check_json"])


def main() -> int:
    counter = AnalyzeCounter()
    counter.install()
    try:
        with TestClient(app) as client:
            r = client.get("/api/health")
            health = r.json()
            check("健康检查 200", r.status_code == 200, r.text[:200])
            check("种子当前编号=1", health["current_number"] == 1, str(health))

            # ---- 已存报告：各种查表/核查/拒领都不应再触发 analyze ----
            counter.reset()
            r = client.get("/api/revisions/1")
            check("GET /revisions/1 200", r.status_code == 200, r.text[:300])
            body = r.json()
            check("1 号报告来源=stored", body["report_source"] == "stored",
                  body.get("report_source"))
            check("1 号种子报告 exposure_count=1",
                  body["report"]["exposure_count"] == 1, str(body["report"].get("exposure_count")))
            check("1 号报告带 solver_stats", "solver_stats" in body["report"])
            r = client.get("/api/revisions/current")
            check("GET /revisions/current 200 且编号 1",
                  r.status_code == 200 and r.json()["revision"]["number"] == 1)
            r = client.get("/api/verify/current")
            check("GET /verify/current 200", r.status_code == 200)
            r = client.get("/api/sheets/1")
            check("GET /sheets/1 别名 200", r.status_code == 200)
            r = client.post("/api/claim", json={"number": 1, "claimant": "舞监"})
            check("1 号露景领单 409", r.status_code == 409
                  and r.json()["error"] == "scene_exposed", r.text[:200])
            check("存报告路径下查表+拒领 analyze 次数=0", counter.calls == 0,
                  f"calls={counter.calls}")
            r = client.get("/api/revisions/1")
            check("拒领后 1 号仍 open", r.json()["revision"]["claim_state"] == "open")

            # ---- 旧库缺报告：置空 check_json 后按编号补算并回存 ----
            null_check_report(1)
            check("已人为清空 1 号报告", not check_report_present(1))
            counter.reset()
            r = client.get("/api/revisions/1")
            body = r.json()
            check("缺报告 GET 仍 200", r.status_code == 200, r.text[:300])
            check("补算来源=backfilled", body["report_source"] == "backfilled",
                  body.get("report_source"))
            check("补算报告为新版含共用统计",
                  body["report"]["solver_stats"]["bf_runs_total"] == 6
                  and body["report"]["solver_stats"]["distinct_lights_out_cues"] == 2,
                  str(body["report"].get("solver_stats")))
            check("补算触发恰好 1 次 analyze", counter.calls == 1, f"calls={counter.calls}")
            check("补算报告已回存 SQLite", check_report_present(1))
            counter.reset()
            r = client.get("/api/revisions/1")
            check("回存后再查来源=stored", r.json()["report_source"] == "stored")
            check("回存后再查不再求解", counter.calls == 0, f"calls={counter.calls}")

            # ---- 提交共用灯令修订：只做一次完整核查 ----
            shared = load_example("sheet_shared_lights.json")
            counter.reset()
            r = client.post("/api/revisions", json=shared)
            check("共用灯令修订 201", r.status_code == 201, r.text[:400])
            body = r.json()
            check("新编号=2 且当前", body["revision"]["number"] == 2
                  and body["revision"]["is_current"] is True)
            check("提交全程 analyze 恰好 1 次", counter.calls == 1, f"calls={counter.calls}")
            check("提交响应直接用存下报告 source=stored",
                  body["report_source"] == "stored", body.get("report_source"))
            st = body["report"]["solver_stats"]
            check("共用表 BF 次数=4（对旧法 12）",
                  st["bf_runs_total"] == 4 and st["legacy_per_scene_equivalent_bf_runs"] == 12,
                  str(st))
            exposed_codes = [e["code"] for e in body["report"]["exposures"]]
            check("共用表露景换景=SC1,SC2,SC4,SC5",
                  exposed_codes == ["SC1", "SC2", "SC4", "SC5"], str(exposed_codes))
            sc5 = next(s for s in body["report"]["scenes"] if s["code"] == "SC5")
            check("SC5 双分支取开工反例且见证来自 LO 共用推算",
                  sc5["violation"] == "start_before_lights_out"
                  and sc5["witness_source"] == "shared_lights_out:LO", str(sc5))
            check("claim_gate 对 2 号不可领",
                  body["claim_gate"]["claimable"] is False
                  and body["claim_gate"]["exposure_count"] == 4)

            # ---- 凭 2 号领单：复用存报告拦截，不再求解 ----
            counter.reset()
            r = client.post("/api/claim", json={"number": 2, "claimant": "舞监·核查"})
            check("2 号露景领单 409", r.status_code == 409
                  and r.json()["error"] == "scene_exposed", r.text[:300])
            check("领单拦截复用报告 analyze=0", counter.calls == 0, f"calls={counter.calls}")
            check("409 报告带共用统计",
                  r.json()["report"]["solver_stats"]["bf_runs_total"] == 4)
            r = client.get("/api/revisions/2")
            check("被拒后 2 号仍 open", r.json()["revision"]["claim_state"] == "open")

            # ---- 无解修订退回：不产生新编号，状态沿用 ----
            bad = load_example("sheet_infeasible.json")
            counter.reset()
            r = client.post("/api/revisions", json=bad)
            check("无解修订 409", r.status_code == 409
                  and r.json()["error"] == "revision_infeasible", r.text[:200])
            check("无解修订也只核查 1 次", counter.calls == 1, f"calls={counter.calls}")
            r = client.get("/api/revisions")
            numbers = [x["number"] for x in r.json()["revisions"]]
            check("编号列表仍为 [2,1]（无 3 号）", numbers == [2, 1], str(numbers))
            r = client.get("/api/revisions/current")
            check("当前仍是 2 号且 open",
                  r.json()["revision"]["number"] == 2
                  and r.json()["revision"]["claim_state"] == "open")

            # ---- 安全修订生效为 3 号：全暗可领 ----
            safe = load_example("sheet_safe.json")
            counter.reset()
            r = client.post("/api/revisions", json=safe)
            check("安全修订 201", r.status_code == 201, r.text[:300])
            body = r.json()
            check("新编号=3 当前", body["revision"]["number"] == 3
                  and body["revision"]["is_current"] is True)
            check("安全修订 analyze 恰好 1 次", counter.calls == 1, f"calls={counter.calls}")
            check("3 号 all_dark 且 claimable",
                  body["report"]["all_dark"] is True
                  and body["claim_gate"]["claimable"] is True,
                  str(body["claim_gate"]))
            r = client.get("/api/revisions/2")
            check("2 号已非当前", r.json()["revision"]["is_current"] is False)

            counter.reset()
            r = client.post("/api/claim", json={"number": 3, "claimant": "舞监·小李"})
            check("3 号领单成功 200", r.status_code == 200 and r.json()["ok"] is True,
                  r.text[:300])
            body = r.json()
            check("回执编号/领单人", body["receipt"]["number"] == 3
                  and body["receipt"]["claimant"] == "舞监·小李"
                  and body["receipt"]["claim_state"] == "claimed")
            check("成功响应附存下的基础参考排法",
                  bool(body.get("reference_schedule")) and len(body["reference_schedule"]) == 11)
            check("成功领单复用报告 analyze=0", counter.calls == 0, f"calls={counter.calls}")

            # ---- 换版后旧号一律 410 ----
            r = client.post("/api/claim", json={"number": 2})
            check("旧号 2 领单 → 410", r.status_code == 410
                  and r.json()["error"] == "old_sheet_stopped"
                  and r.json()["current_number"] == 3, r.text[:200])
            r = client.post("/api/claim", json={"number": 1})
            check("旧号 1 领单 → 410", r.status_code == 410
                  and r.json()["error"] == "old_sheet_stopped")
            r = client.post("/api/revisions/2/claim", json={"claimant": "x"})
            check("路径式旧号领单同样 410", r.status_code == 410)

            # ---- 当前号重复领幂等；清掉当前号报告后领单触发补算 ----
            r = client.post("/api/revisions/3/claim", json={"claimant": "舞监·小李"})
            check("3 号重复领幂等 200 already_claimed",
                  r.status_code == 200 and r.json()["already_claimed"] is True, r.text[:200])
            null_check_report(3)
            counter.reset()
            r = client.post("/api/claim", json={"number": 3, "claimant": "舞监·小李"})
            body = r.json()
            check("当前号缺报告领单仍 200 幂等",
                  r.status_code == 200 and body["already_claimed"] is True, r.text[:200])
            check("领单时补算 1 次", counter.calls == 1, f"calls={counter.calls}")
            check("补算来源标记 backfilled", body.get("report_source") == "backfilled",
                  body.get("report_source"))
            check("3 号报告已回存", check_report_present(3))

            # ---- 已领状态下再提交无解修订：退回且 3 号领单状态/领单人沿用 ----
            r = client.post("/api/revisions", json=bad)
            check("已领后无解修订仍 409", r.status_code == 409)
            r = client.get("/api/revisions/current")
            cur = r.json()
            check("当前仍 3 号", cur["revision"]["number"] == 3)
            check("claimed 状态沿用", cur["revision"]["claim_state"] == "claimed")
            check("领单人沿用", cur["revision"]["claimant"] == "舞监·小李")

            # ---- 审计序列 ----
            r = client.get("/api/claim-log")
            results = [x["result"] for x in r.json()["logs"]]
            for wanted in ("blocked_exposed", "issued", "stale_number", "already_claimed"):
                check(f"审计含 {wanted}", wanted in results, str(results))
            print("    审计序列：", results[:12])

            r = client.get("/api/examples/shared")
            check("示例接口 shared 200", r.status_code == 200
                  and r.json()["sheet"]["scene_changes"] and len(
                      r.json()["sheet"]["scene_changes"]) == 5)
            r = client.get("/docs")
            check("/docs 200 且为 Swagger", r.status_code == 200 and b"swagger" in r.content.lower())

    finally:
        counter.restore()

    print(f"\n报告复用/换版领单流程断言全部通过：{PASS} 项")
    print(f"临时 DB：{os.environ['DB_PATH']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
