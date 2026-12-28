"""Parse a GitHub course-review issue and merge it into public/data/community-reviews.json."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from .review_fields import RATING_VALUES, parse_rating
else:
    from review_fields import RATING_VALUES, parse_rating

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = ROOT / "public/data/community-reviews.json"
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
    matches = list(JSON_BLOCK_RE.finditer(body))
    if len(matches) > 1:
        raise ValueError("只允许一条结构化评价")
    match = matches[0] if matches else None
    if match:
        try:
            raw = json.loads(match.group(1))
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON 块解析失败：{exc}") from exc

    if isinstance(raw, dict):
        name = str(raw.get("name") or "").strip()
        code = str(raw.get("code") or "").strip().upper()[:40]
        teacher = str(raw.get("teacher") or "").strip()[:80]
        term = str(raw.get("term") or "").strip()[:40]
        rating = str(raw.get("rating") or "").strip()
        comment = str(raw.get("comment") or "").strip()
        created_at = str(raw.get("createdAt") or "").strip()[:40]
    else:
        name = _extract_field(body, "课程名称")
        code = _extract_field(body, "课程号").upper()[:40]
        teacher = _extract_field(body, "授课教师")[:80]
        term = _extract_field(body, "修读学期")[:40]
        rating_raw = _extract_field(body, "推荐等级")
        rating = parse_rating(rating_raw)
        comment = ""
        m_comment = re.search(
            r"###\s*详细评价\s*\r?\n+(.*?)(?:\r?\n<!--|\r?\n```|\Z)",
            body,
            re.DOTALL,
        )
        if m_comment:
            comment = m_comment.group(1).strip()
        created_at = ""

    if not name:
        raise ValueError("缺少有效的课程名称")
    if len(name) > 120:
        raise ValueError("课程名称不能超过 120 字")
    if rating not in RATING_VALUES:
        raise ValueError("推荐等级必须为：强推 / 推荐 / 一般 / 避雷 / 强避雷")
    if not comment:
        raise ValueError("缺少评价内容")
    if len(comment) > 2000:
        raise ValueError("评价内容不能超过 2000 字")
    if code and not CODE_RE.fullmatch(code):
        code = ""
    if any(ch in name for ch in "\r\n\x00"):
        raise ValueError("课程名称不能包含换行或控制字符")
    # The file belongs to one repository. Only its Issue number owns this row.
    review_id = (
        f"issue-{issue_number}"
        if issue_number
        else "draft-" + hashlib.sha256(body.encode()).hexdigest()[:24]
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
    number = entry.get("issueNumber")
    if type(number) is not int or number <= 0 or entry.get("source") != "community":
        raise ValueError("需提供有效的 GitHub Issue 编号和来源")
    entry = {**entry, "id": f"issue-{number}"}
    pos = None
    for idx, existing in enumerate(reviews):
        same_issue = (
            existing.get("source") == "community"
            and existing.get("issueNumber") == number
        )
        if same_issue:
            if pos is not None:
                raise ValueError("一个 Issue 对应多条历史记录，请人工核对")
            pos = idx
        elif existing.get("id") == entry["id"]:
            raise ValueError("评价编号与其他来源冲突，请人工核对")
    if pos is None:
        reviews.append(entry)
    elif reviews[pos] == entry:
        return False, len(reviews)
    else:
        reviews[pos] = entry
    out = {
        "version": 1,
        "updatedAt": utc_now_iso(),
        "reviews": reviews,
    }
    target_path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(out, ensure_ascii=False, indent=2) + "\n"
    if len(text.encode()) > 4 * 1024 * 1024:
        raise ValueError("评价文件超出客户端接收上限")
    target_path.write_bytes(text.encode())
    return True, len(reviews)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--body-file", type=Path, help="Path to issue body text file")
    parser.add_argument("--issue-number", type=int, default=0)
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    parser.add_argument("--event", action="store_true")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args(argv)
    if args.event:
        event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_bytes())
        issue = event["issue"]
        approved = (
            event["action"] == "labeled"
            and event["label"]["name"] == "review-approved"
            and event["sender"]["login"] == event["repository"]["owner"]["login"]
        )
        if event["action"] != "opened" and not approved:
            raise ValueError("修改后的评价需要仓库维护者审核")
        if any(label["name"] == "review-rejected" for label in issue["labels"]):
            raise ValueError("该评价未获准收录")
        entry = parse_issue_review(
            issue.get("body") or "", issue_number=issue["number"]
        )
        entry["createdAt"] = issue["created_at"]
        if args.check_only:
            return 0
        if not approved and args.target.is_file():
            records = json.loads(args.target.read_bytes())["reviews"]
            if any(r.get("issueNumber") == issue["number"] for r in records):
                return 0  # Retried open event must not replace a later approved edit.
    else:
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
                "rating": entry["rating"],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
