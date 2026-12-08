#!/usr/bin/env bash
# /docs 演示流程的命令行复刻（与 README 第 7 节一致），面向一个**全新数据库**的服务。
#
# 用法：
#   scripts/curl_demo.sh [BASE_URL]
# 默认 http://localhost:8000（即 docker compose 映射的端口）。
#
# 预期序列（全新库首启种子为 1 号风险表）：
#   1) POST /api/verify examples/sheet_risks.json        -> SC1 露景
#   2) POST /api/claim {"number":1}                     -> 409 scene_exposed
#   3) POST /api/revisions sheet_infeasible.json         -> 409 revision_infeasible
#   4) POST /api/revisions sheet_safe.json               -> 201 编号 2 全暗
#   5) POST /api/claim {"number":2,"claimant":"舞监"}   -> 200 领单成功
#   6) POST /api/claim {"number":1}                     -> 410 old_sheet_stopped
#   7) POST /api/verify examples/sheet_shared_lights.json -> 共用灯令 4 次 BF
#   8) GET  /api/examples/shared                        -> 内置共用灯令载荷
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
B="${1:-http://localhost:8000}"

summary_verify() {
  python3 -c 'import sys,json
d=json.load(sys.stdin)
print("    => solvable=%s exposure_count=%s stats_bf=%s" % (d.get("solvable"), d.get("exposure_count"), (d.get("solver_stats") or {}).get("bf_runs_total")))
for e in d.get("exposures", []):
    print("    => 露景", e["code"], e["violation"], "见证来源:", e.get("witness_source"))'
}

# 捕获响应体与 HTTP 状态码，打印一行紧凑结论（完整体存 /tmp/curl-demo-*.json）。
show_status() {
  local file="$1"
  python3 -c 'import sys,json
raw=open(sys.argv[1],encoding="utf-8").read()
status=raw.rsplit("\nHTTP ",1)[-1].strip() if "\nHTTP " in raw else "?"
body=raw.rsplit("\nHTTP ",1)[0] if "\nHTTP " in raw else raw
try:
    d=json.loads(body)
    print("    => HTTP %s error=%s" % (status, d.get("error")))
    if d.get("message"):
        print("    => message:", d["message"][:160])
except Exception:
    print("    => HTTP", status, "body:", body[:200])' "$file"
}

echo "== curl 演示目标：$B =="
curl -sS -m 5 "$B/api/health"; echo

echo; echo "--- 1) 核查 1 号风险表（完整报告见下，末尾为摘要） ---"
curl -sS -X POST "$B/api/verify" -H 'Content-Type: application/json' \
  --data-binary @"$ROOT/examples/sheet_risks.json" > /tmp/curl-demo-verify-risk.json
python3 -m json.tool /tmp/curl-demo-verify-risk.json | tail -20
summary_verify < /tmp/curl-demo-verify-risk.json

echo; echo "--- 2) 凭当前编号 1 领单（预期 409 scene_exposed） ---"
curl -sS -w '\nHTTP %{http_code}\n' -X POST "$B/api/claim" \
  -H 'Content-Type: application/json' -d '{"number":1,"claimant":"舞监"}' \
  > /tmp/curl-demo-claim1.txt
cat /tmp/curl-demo-claim1.txt | cut -c1-220; echo
show_status /tmp/curl-demo-claim1.txt

echo; echo "--- 3) 提交无解修订（预期 409 revision_infeasible，不产生新编号） ---"
curl -sS -w '\nHTTP %{http_code}\n' -X POST "$B/api/revisions" \
  -H 'Content-Type: application/json' --data-binary @"$ROOT/examples/sheet_infeasible.json" \
  > /tmp/curl-demo-bad.txt
cat /tmp/curl-demo-bad.txt | cut -c1-220; echo
show_status /tmp/curl-demo-bad.txt

echo; echo "--- 4) 提交安全修订（预期 201，成为编号 2，all_dark=true） ---"
curl -sS -X POST "$B/api/revisions" -H 'Content-Type: application/json' \
  --data-binary @"$ROOT/examples/sheet_safe.json" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); print("number=",d["revision"]["number"],"current=",d["revision"]["is_current"],"all_dark=",d["report"]["all_dark"],"claimable=",d["claim_gate"]["claimable"],"report_source=",d.get("report_source"))'

echo; echo "--- 5) 领 2 号单（预期 200） ---"
curl -sS -w '\nHTTP %{http_code}\n' -X POST "$B/api/claim" \
  -H 'Content-Type: application/json' -d '{"number":2,"claimant":"舞监"}' \
  > /tmp/curl-demo-claim2.txt
python3 -c 'import json; t=open("/tmp/curl-demo-claim2.txt",encoding="utf-8").read(); body,_,code=t.rpartition("\nHTTP "); d=json.loads(body); print("HTTP",code.strip(),"receipt=",d.get("receipt"),"already=",d.get("already_claimed"),"ref_schedule_len=",len(d.get("reference_schedule") or {}),"report_source=",d.get("report_source"))'

echo; echo "--- 6) 再领旧编号 1（预期 410 old_sheet_stopped） ---"
curl -sS -w '\nHTTP %{http_code}\n' -X POST "$B/api/claim" \
  -H 'Content-Type: application/json' -d '{"number":1}'

echo; echo "--- 7) 核查共用灯令表（5 景共用 LO/ON；预期 BF=4 vs 旧法 12） ---"
curl -sS -X POST "$B/api/verify" -H 'Content-Type: application/json' \
  --data-binary @"$ROOT/examples/sheet_shared_lights.json" \
  > /tmp/curl-demo-verify-shared.json
summary_verify < /tmp/curl-demo-verify-shared.json
python3 -c 'import json; d=json.load(open("/tmp/curl-demo-verify-shared.json")); print("    stats:", json.dumps(d["solver_stats"], ensure_ascii=False))'

echo; echo "--- 8) 内置共用灯令示例接口 ---"
curl -sS "$B/api/examples/shared" \
  | python3 -c 'import sys,json; d=json.load(sys.stdin); s=d["sheet"]; print("示例:", d["name"], "| cues=",len(s["cues"]), "| scenes=",len(s["scene_changes"]), "| 共用熄灯=", {x["lights_out"] for x in s["scene_changes"]}, "共用亮灯=", {x["lights_on"] for x in s["scene_changes"]})'

echo; echo "== curl 演示完成；交互文档见 $B/docs =="
