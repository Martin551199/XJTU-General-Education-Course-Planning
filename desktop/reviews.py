"""Community course review sync, validation, and dual-channel submission."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import uuid
from datetime import UTC, datetime
from pathlib import Path

from .updater import APP_VERSION, REPO

TENCENT_DOC_URL = "https://docs.qq.com/form/page/DYXpVd09wUEFKZFBD"
GITHUB_ISSUE_NEW_URL = f"https://github.com/{REPO}/issues/new"
ISSUE_URL_LIMIT = 6500
COMMUNITY_REVIEWS_URLS = (
    f"https://raw.githubusercontent.com/{REPO}/main/public/data/community-reviews.json",
    f"https://cdn.jsdelivr.net/gh/{REPO}@main/public/data/community-reviews.json",
    f"https://api.github.com/repos/{REPO}/contents/public/data/community-reviews.json",
)
# Optional Cloudflare Worker relay URL for zero-login direct submission.
# Maintainer can either deploy cloudflare/reviews-worker and set this constant
# or override via the XJTU_REVIEW_ENDPOINT environment variable.
REVIEW_SUBMIT_ENDPOINT = os.environ.get("XJTU_REVIEW_ENDPOINT", "").strip()

RATING_OPTIONS: tuple[tuple[str, int], ...] = (
    ("强推", 5),
    ("推荐", 4),
    ("一般", 3),
    ("避雷", 2),
    ("强避雷", 1),
)
RATING_VALUES: dict[str, int] = dict(RATING_OPTIONS)
VALUE_TO_RATING: dict[int, str] = {v: k for k, v in RATING_OPTIONS}

SYNC_TIMEOUT = 8
SUBMIT_TIMEOUT = 12
MAX_REVIEW_BYTES = 4 * 1024 * 1024
_CODE_RE = re.compile(r"^[A-Z]+\d+$")


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def format_review_date(iso_text: str) -> str:
    if not iso_text:
        return ""
    try:
        return datetime.fromisoformat(iso_text).astimezone().strftime("%Y-%m-%d")
    except ValueError:
        return str(iso_text)[:10]


def format_review_time(iso_text: str) -> str:
    if not iso_text:
        return ""
    try:
        return datetime.fromisoformat(iso_text).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return str(iso_text)[:16]


def is_allowed_review_url(url: str) -> bool:
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme != "https":
        return False
    host = (parsed.hostname or "").lower()
    return host in (
        "raw.githubusercontent.com",
        "cdn.jsdelivr.net",
        "api.github.com",
        "github.com",
    )


def normalize_review_item(
    raw: dict, *, default_source: str = "community"
) -> dict | None:
    if not isinstance(raw, dict):
        return None
    name = str(raw.get("name") or "").strip()[:120]
    if not name:
        return None
    code = str(raw.get("code") or "").strip().upper()[:40]
    if code and not _CODE_RE.fullmatch(code):
        code = ""
    rating = str(raw.get("rating") or "").strip()
    raw_val = raw.get("value")
    value: int | None = None
    if rating in RATING_VALUES:
        value = RATING_VALUES[rating]
    elif isinstance(raw_val, (int, float)) and int(raw_val) in VALUE_TO_RATING:
        value = int(raw_val)
        rating = VALUE_TO_RATING[value]
    else:
        rating = ""
        value = None

    comment = str(raw.get("comment") or "").strip()[:2000]
    if not rating and not comment:
        return None

    teacher = str(raw.get("teacher") or "").strip()[:80]
    term = str(raw.get("term") or "").strip()[:40]
    created_at = str(raw.get("createdAt") or "").strip()[:40] or utc_now_iso()
    review_id = str(raw.get("id") or "").strip()[:80]
    if not review_id:
        review_id = f"rev-{uuid.uuid4().hex[:12]}"
    source = str(raw.get("source") or default_source).strip()
    if source not in ("community", "local", "tencent"):
        source = default_source
    issue_num = raw.get("issueNumber")
    issue_number = int(issue_num) if isinstance(issue_num, int) and issue_num > 0 else 0
    return {
        "id": review_id,
        "code": code,
        "name": name,
        "teacher": teacher,
        "term": term,
        "rating": rating or None,
        "value": value,
        "comment": comment,
        "createdAt": created_at,
        "source": source,
        "issueNumber": issue_number,
        "pending": bool(raw.get("pending", source == "local")),
    }


def make_review_entry(
    *,
    name: str,
    rating: str,
    comment: str = "",
    code: str = "",
    teacher: str = "",
    term: str = "",
) -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("请填写或选择课程名称。")
    if len(name) > 120:
        raise ValueError("课程名称不能超过 120 字。")
    rating = (rating or "").strip()
    if rating not in RATING_VALUES:
        raise ValueError("请选择推荐等级（强推 / 推荐 / 一般 / 避雷 / 强避雷）。")
    comment = (comment or "").strip()
    if len(comment) > 2000:
        raise ValueError("评价内容不能超过 2000 字。")
    if not comment:
        raise ValueError("请填写至少一句课程体验或考核评价，帮助其他同学参考。")
    code = (code or "").strip().upper()
    if code and not _CODE_RE.fullmatch(code):
        raise ValueError("课程号格式无效（示例：CORE100101 或 GNED100116），可留空。")
    teacher = (teacher or "").strip()[:80]
    term = (term or "").strip()[:40]
    now = utc_now_iso()
    stamp = now[:10].replace("-", "")
    return {
        "id": f"rev-{stamp}-{uuid.uuid4().hex[:8]}",
        "code": code,
        "name": name,
        "teacher": teacher,
        "term": term,
        "rating": rating,
        "value": RATING_VALUES[rating],
        "comment": comment,
        "createdAt": now,
        "source": "local",
        "issueNumber": 0,
        "pending": True,
    }


def parse_community_payload(payload: dict) -> dict:
    if not isinstance(payload, dict) or payload.get("version") != 1:
        raise ValueError("社区评价文件版本不兼容")
    raw_items = payload.get("reviews")
    if not isinstance(raw_items, list):
        raise TypeError("社区评价列表格式无效")
    seen_ids: set[str] = set()
    clean: list[dict] = []
    for item in raw_items:
        norm = normalize_review_item(item, default_source="community")
        if not norm or norm["id"] in seen_ids:
            continue
        norm["pending"] = False
        if norm["source"] == "local":
            norm["source"] = "community"
        seen_ids.add(norm["id"])
        clean.append(norm)
    updated_at = str(payload.get("updatedAt") or "").strip()[:40]
    if updated_at:
        try:
            datetime.fromisoformat(updated_at).astimezone()
        except (ValueError, OverflowError, OSError) as exc:
            raise ValueError("社区评价发布时间无效") from exc
    return {"version": 1, "updatedAt": updated_at, "reviews": clean}


def to_catalog_review(item: dict) -> dict:
    date_part = format_review_date(item.get("createdAt", ""))
    tags = [p for p in (date_part, item.get("term", ""), item.get("teacher", "")) if p]
    cell_label = " · ".join(tags) if tags else "社区提交"
    comments = []
    if item.get("comment"):
        comments.append({"cell": cell_label, "text": item["comment"]})
    source = item.get("source", "community")
    if source == "local":
        sheet = "本机待同步"
    elif source == "tencent":
        sheet = "腾讯文档汇总"
    else:
        sheet = "社区评价"
    return {
        "id": item["id"],
        "code": item.get("code", ""),
        "name": item["name"],
        "teacher": item.get("teacher", ""),
        "term": item.get("term", ""),
        "sheet": sheet,
        "row": item.get("issueNumber", 0),
        "rating": item.get("rating"),
        "value": item.get("value"),
        "source": source,
        "createdAt": item.get("createdAt", ""),
        "pending": bool(item.get("pending", False)),
        "issueNumber": item.get("issueNumber", 0),
        "comments": comments,
    }


def merge_reviews(
    base_reviews: list[dict],
    remote_items: list[dict],
    local_items: list[dict],
) -> tuple[list[dict], list[dict]]:
    """Combine bundled table reviews, remote GitHub community reviews, and pending local items."""
    merged: list[dict] = []
    for row in base_reviews:
        entry = dict(row)
        entry.setdefault("source", "table")
        entry.setdefault("code", "")
        entry.setdefault("teacher", "")
        entry.setdefault("term", "")
        entry.setdefault("createdAt", "")
        entry.setdefault("pending", False)
        merged.append(entry)

    remote_ids: set[str] = set()
    remote_fingerprints: set[tuple[str, str, str]] = set()
    for raw in remote_items:
        norm = normalize_review_item(raw, default_source="community")
        if not norm or norm["id"] in remote_ids:
            continue
        norm["pending"] = False
        remote_ids.add(norm["id"])
        remote_fingerprints.add(
            (norm["name"].casefold(), norm.get("rating") or "", norm["comment"])
        )
        merged.append(to_catalog_review(norm))

    remaining_local: list[dict] = []
    seen_local: set[str] = set()
    for raw in local_items:
        norm = normalize_review_item(raw, default_source="local")
        if not norm or norm["id"] in seen_local:
            continue
        fp = (norm["name"].casefold(), norm.get("rating") or "", norm["comment"])
        if norm["id"] in remote_ids or fp in remote_fingerprints:
            continue
        norm["source"] = "local"
        norm["pending"] = True
        seen_local.add(norm["id"])
        remaining_local.append(norm)
        merged.append(to_catalog_review(norm))

    return merged, remaining_local


def load_cached_community(path: Path, fallback: Path | None = None) -> dict:
    for candidate in (path, fallback):
        if candidate is None or not Path(candidate).is_file():
            continue
        try:
            raw = json.loads(Path(candidate).read_bytes())
            return parse_community_payload(raw)
        except (OSError, ValueError, TypeError):
            continue
    return {"version": 1, "updatedAt": "", "reviews": []}


def load_local_reviews(path: Path) -> list[dict]:
    if not Path(path).is_file():
        return []
    try:
        raw = json.loads(Path(path).read_bytes())
        items = raw.get("reviews", []) if isinstance(raw, dict) else []
        if not isinstance(items, list):
            return []
        out = []
        for item in items:
            norm = normalize_review_item(item, default_source="local")
            if norm:
                norm["source"] = "local"
                norm["pending"] = True
                out.append(norm)
        return out
    except (OSError, ValueError, TypeError):
        return []


def fetch_community_reviews(
    urls: tuple[str, ...] | list[str] | None = None,
    *,
    timeout: int = SYNC_TIMEOUT,
    allow_any_host: bool = False,
) -> dict:
    """Fetch public/data/community-reviews.json from GitHub with CDN fallback."""
    candidates = list(urls) if urls else list(COMMUNITY_REVIEWS_URLS)
    last_error = "无法连接社区评价源"
    for url in candidates:
        if not allow_any_host and not is_allowed_review_url(url):
            last_error = "评价同步地址不在受信任的域名范围内"
            continue
        headers = {"User-Agent": f"XJTUCoursePlanner/{APP_VERSION}"}
        if "api.github.com" in url:
            headers["Accept"] = "application/vnd.github.raw+json"
            headers["X-GitHub-Api-Version"] = "2022-11-28"
        else:
            headers["Accept"] = "application/json"
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                geturl = getattr(resp, "geturl", None)
                final_url = geturl() if callable(geturl) else url
                if not allow_any_host and not is_allowed_review_url(final_url):
                    raise ValueError("评价同步跳转到了不受信任的域名")
                raw = resp.read(MAX_REVIEW_BYTES + 1)
                if len(raw) > MAX_REVIEW_BYTES:
                    raise ValueError("社区评价文件过大")
                parsed = parse_community_payload(json.loads(raw.decode("utf-8")))
                if not parsed["updatedAt"]:
                    raise ValueError("社区评价缺少发布时间")
                parsed["mirror"] = url
                return parsed
        except urllib.error.HTTPError as exc:
            last_error = f"HTTP {exc.code}"
        except (
            urllib.error.URLError,
            TimeoutError,
            OSError,
            ValueError,
            TypeError,
        ) as exc:
            last_error = str(exc)
    raise ValueError(f"同步云端评价失败（{last_error}）")


def build_issue_body(entry: dict) -> str:
    payload = {
        "id": entry["id"],
        "code": entry.get("code", ""),
        "name": entry["name"],
        "teacher": entry.get("teacher", ""),
        "term": entry.get("term", ""),
        "rating": entry["rating"],
        "value": entry["value"],
        "comment": entry["comment"],
        "createdAt": entry["createdAt"],
    }
    json_block = json.dumps(payload, ensure_ascii=False, indent=2)
    lines = [
        "### 通识课评价反馈",
        "",
        f"- **课程名称**：{entry['name']}",
        f"- **课程号**：{entry.get('code') or '未填写'}",
        f"- **授课教师**：{entry.get('teacher') or '未填写'}",
        f"- **修读学期**：{entry.get('term') or '未填写'}",
        f"- **推荐等级**：{entry['rating']}（{entry['value']}/5）",
        "",
        "### 详细评价",
        entry["comment"],
        "",
        "<!-- 请保留下方结构化数据块，首次提交通过校验后收录，修改需重新审核 -->",
        "```json xjtu-review",
        json_block,
        "```",
    ]
    return "\n".join(lines)


def build_github_issue_url(entry: dict) -> str:
    title = f"[课程评价] {entry['name']} · {entry['rating']}"
    body = build_issue_body(entry)
    params = urllib.parse.urlencode({"title": title, "body": body})
    url = f"{GITHUB_ISSUE_NEW_URL}?{params}"
    if len(url) > ISSUE_URL_LIMIT:
        # The caller offers the full text on the clipboard before opening this page.
        url = GITHUB_ISSUE_NEW_URL + "?" + urllib.parse.urlencode({"title": title})
    return url


def format_tencent_form_text(entry: dict) -> str:
    """Human-readable summary for pasting into the Tencent Doc feedback form."""
    lines = [
        f"课程名称：{entry.get('name', '')}",
        f"课程号：{entry.get('code') or '未填写'}",
        f"授课教师：{entry.get('teacher') or '未填写'}",
        f"修读学期：{entry.get('term') or '未填写'}",
        f"推荐等级：{entry.get('rating', '')}",
        f"详细评价：{entry.get('comment', '')}",
    ]
    return "\n".join(lines)


def format_tencent_row(entry: dict) -> str:
    """Tab-separated row matching the recommended Tencent Doc columns."""

    def clean(s) -> str:
        return re.sub(r"[\t\r\n]+", " ", str(s or "")).strip()

    return "\t".join(
        [
            clean(entry.get("code", "")),
            clean(entry.get("name", "")),
            clean(entry.get("teacher", "")),
            clean(entry.get("term", "")),
            clean(entry.get("rating", "")),
            clean(entry.get("comment", "")),
            format_review_date(entry.get("createdAt", "")),
        ]
    )


def submit_to_endpoint(
    entry: dict,
    endpoint: str | None = None,
    *,
    timeout: int = SUBMIT_TIMEOUT,
    allow_any_host: bool = False,
) -> dict:
    """Submit a review directly to the maintainer's Cloudflare Worker relay."""
    target = (REVIEW_SUBMIT_ENDPOINT if endpoint is None else endpoint).strip()
    if not target:
        raise ValueError("尚未配置直连提交中转接口")
    parsed = urllib.parse.urlparse(target)
    if not allow_any_host and parsed.scheme != "https":
        raise ValueError("提交接口必须使用 HTTPS 协议")
    body = json.dumps(
        {
            "id": entry["id"],
            "code": entry.get("code", ""),
            "name": entry["name"],
            "teacher": entry.get("teacher", ""),
            "term": entry.get("term", ""),
            "rating": entry["rating"],
            "value": entry["value"],
            "comment": entry["comment"],
            "createdAt": entry["createdAt"],
            "clientVersion": APP_VERSION,
        },
        ensure_ascii=False,
    ).encode("utf-8")
    req = urllib.request.Request(
        target,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Accept": "application/json",
            "User-Agent": f"XJTUCoursePlanner/{APP_VERSION}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read(256 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = ""
        try:
            err_body = json.loads(exc.read(4096).decode("utf-8"))
            detail = str(err_body.get("error") or err_body.get("message") or "")
        except (OSError, ValueError, UnicodeDecodeError):
            detail = ""
        raise ValueError(
            f"云端提交失败（HTTP {exc.code}{'：' + detail if detail else ''}）"
        ) from exc
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise ValueError(f"无法连接评价提交接口：{exc}") from exc
    if not isinstance(data, dict) or not data.get("ok"):
        raise ValueError(
            str(data.get("error") or "云端接口返回异常")
            if isinstance(data, dict)
            else "云端接口返回异常"
        )
    return data
