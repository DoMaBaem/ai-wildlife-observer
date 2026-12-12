"""Compare the real /api/agent response with the open session's SQLite database."""

import argparse
from datetime import datetime, time, timedelta, timezone
import json
from pathlib import Path
import sqlite3
import sys
from urllib.error import HTTPError

from check_runtime import get_json, require


KST = timezone(timedelta(hours=9))
CAT = "Domestic Cat"
CONDITIONAL = "오늘 Domestic Cat이 나왔으면 다음에 나타날 때 알려줘"


def snapshot(db, day):
    start = datetime.combine(day, time.min, KST)
    bounds = [(start + timedelta(days=i)).astimezone(timezone.utc).isoformat(timespec="microseconds")
              for i in (0, 1)]
    with db:
        db.execute("BEGIN")
        count, last = db.execute(
            "SELECT COUNT(*), MAX(last_seen_at) FROM accepted_observations "
            "WHERE species = ? AND first_seen_at >= ? AND first_seen_at < ?", (CAT, *bounds)
        ).fetchone()
        enabled = db.execute("SELECT 1 FROM alert_rules WHERE species = ?", (CAT,)).fetchone()
        return {"date": day.isoformat(), "species": CAT, "count": count, "last_seen_at": last,
                "alert_enabled": bool(enabled)}


def check(stage, db, base, report):
    day = datetime.now(KST).date()
    before = report["sqlite_before"] = snapshot(db, day)
    if stage == "before":
        require(before["count"] == 0 and not before["alert_enabled"], "첫 출현 전 조건을 확인하세요.")
    else:
        require(before["count"] > 0, "장면 ② 실제 출현이 아직 기록되지 않았습니다.")
    message = "오늘 Domestic Cat이 몇 번 나왔어?" if stage == "summary" else CONDITIONAL
    report["message"] = message
    result = report["api"] = get_json(base + "/api/agent", message=message, timeout=360)
    after = report["sqlite_after"] = snapshot(db, day)
    require(datetime.now(KST).date() == day, "검사 도중 한국 날짜가 바뀌었습니다.")
    require(result.get("provider") == "qwen", "실제 Qwen 응답이 필요합니다.")
    expected = ["get_daily_summary", "set_alert"] if stage == "after" else ["get_daily_summary"]
    calls = result["calls"]
    require([call["name"] for call in calls] == expected, "함수 호출 순서가 다릅니다.")
    require(before["count"] == after["count"] and before["last_seen_at"] == after["last_seen_at"],
            "요청 중 관측 행이 갱신됐습니다. 사진을 치우고 같은 단계에서 재검사하세요.")
    require(calls[0]["result"] == {key: after[key] for key in ("species", "date", "count", "last_seen_at")},
            "SQLite 집계와 응답이 다릅니다.")
    require(calls[0]["arguments"].get("species") == CAT and
            calls[0]["arguments"].get("date") in (day.isoformat(), "today"), "조회 인자가 다릅니다.")
    if stage == "after":
        require(calls[1]["arguments"] == {"species": CAT, "enabled": True}, "출현 표시 인자가 다릅니다.")
    require(after["alert_enabled"] == (True if stage == "after" else before["alert_enabled"]),
            "DB의 출현 표시 설정이 예상과 다릅니다.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("before", "after", "summary"))
    parser.add_argument("--data-dir", required=True, type=Path)
    parser.add_argument("--http-port", type=int, default=8080)
    args = parser.parse_args()
    path = (args.data_dir / "observations.sqlite3").resolve()
    report = {"stage": args.stage, "started_at": datetime.now(KST).isoformat(), "database": str(path)}
    try:
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        try:
            check(args.stage, db, f"http://127.0.0.1:{args.http_port}", report)
        finally:
            db.close()
    except HTTPError as error:
        report["error"] = f"{error}: {error.read(2048).decode(errors='replace')}"
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, IndexError) as error:
        report["error"] = str(error)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return int("error" in report)


if __name__ == "__main__":
    sys.exit(main())
