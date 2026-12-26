"""Parse a GitHub course-review issue and merge it into public/data/community-reviews.json."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = ROOT / "public/data/community-reviews.json"
RATING_VALUES = {"强推": 5, "推荐": 4, "一般": 3, "避雷": 2, "强避雷": 1}
CODE_RE = re.compile(r"^[A-Z]+\d+$")
JSON_BLOCK_RE = re.compile(
    r"```json\s+xjtu-review\s*\r?\n(.*?)\r?\n```", re.DOTALL | re.IGNORECASE
)


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _extract_field(body: str, label: str) -> str:
    pattern = rf"(?:^|\n)\s*[-*]?\s*\*\*{re.escape(label)}\*\*\s*[:：]\s*(.+)"
    match = re.search(pattern, body)
    if not match:
        pattern2 = rf"(?:^|\n)\s*{re.escape(label)}\s*[:：]\s*(.+)"
        match = re.search(pattern2, body)
    if not match:
        return ""
    value = match.group(1).strip()
    return "" if value in ("未填写", "无", "-") else value


def parse_issue_review(body: str, *, issue_number: int = 0) -> dict:
    body = body or ""
    raw = None
    match = JSON_BLOCK_RE.search(body)
    if match:
        try:
            raw = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 块解析失败：{exc}") from exc

    if isinstance(raw, dict):
        name = str(raw.get("name") or "").strip()[:120]
        code = str(raw.get("code") or "").strip().upper()[:40]
        teacher = str(raw.get("teacher") or "").strip()[:80]
        term = str(raw.get("term") or "").strip()[:40]
        rating = str(raw.get("rating") or "").strip()
        comment = str(raw.get("comment") or "").strip()[:2000]
        review_id = str(raw.get("id") or "").strip()[:80]
        created_at = str(raw.get("createdAt") or "").strip()[:40]
    else:
        name = _extract_field(body, "课程名称")[:120]
        code = _extract_field(body, "课程号").upper()[:40]
        teacher = _extract_field(body, "授课教师")[:80]
        term = _extract_field(body, "修读学期")[:40]
        rating_raw = _extract_field(body, "推荐等级")
        rating = next((k for k in RATING_VALUES if k in rating_raw), "")
        comment = ""
        m_comment = re.search(
            r"###\s*详细评价\s*\r?\n+(.*?)(?:\r?\n<!--|\r?\n```|\Z)",
            body,
            re.DOTALL,
        )
        if m_comment:
            comment = m_comment.group(1).strip()[:2000]
        review_id = ""
        created_at = ""

    if not name:
        raise ValueError("缺少有效的课程名称")
    if rating not in RATING_VALUES:
        raise ValueError("推荐等级必须为：强推 / 推荐 / 一般 / 避雷 / 强避雷")
    if not comment:
        raise ValueError("缺少评价内容")
    if code and not CODE_RE.fullmatch(code):
        code = ""
    if not review_id:
        review_id = (
            f"issue-{issue_number}"
            if issue_number
            else f"rev-{abs(hash((name, comment))) % 10**8}"
        )
    if not created_at:
        created_at = utc_now_iso()

    return {
        "id": review_id,
        "code": code,
        "name": name,
        "teacher": teacher,
        "term": term,
        "rating": rating,
        "value": RATING_VALUES[rating],
        "comment": comment,
        "createdAt": created_at,
        "source": "community",
        "issueNumber": int(issue_number or 0),
    }


def upsert_review(target_path: Path, entry: dict) -> tuple[bool, int]:
    if target_path.is_file():
        data = json.loads(target_path.read_text(encoding="utf-8"))
    else:
        data = {"version": 1, "updatedAt": "", "reviews": []}
    reviews = list(data.get("reviews") or [])
    replaced = False
    for idx, existing in enumerate(reviews):
        same_id = existing.get("id") == entry["id"]
        same_issue = (
            entry.get("issueNumber")
            and existing.get("issueNumber") == entry["issueNumber"]
        )
        if same_id or same_issue:
            if existing == entry:
                return False, len(reviews)
            reviews[idx] = entry
            replaced = True
            break
    if not replaced:
        reviews.append(entry)
    out = {
        "version": 1,
        "updatedAt": utc_now_iso(),
        "reviews": reviews,
    }
    target_path.parent.mkdir(parents=True, exist_ok=True)
    target_path.write_text(
        json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return True, len(reviews)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--body-file", type=Path, help="Path to issue body text file")
    parser.add_argument("--issue-number", type=int, default=0)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    args = parser.parse_args(argv)
    body = (
        args.body_file.read_text(encoding="utf-8")
        if args.body_file
        else sys.stdin.read()
    )
    entry = parse_issue_review(body, issue_number=args.issue_number)
    changed, total = upsert_review(args.target, entry)
    print(
        json.dumps(
            {
                "ok": True,
                "changed": changed,
                "total": total,
                "id": entry["id"],
                "name": entry["name"],
                "rating": entry["rating"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
