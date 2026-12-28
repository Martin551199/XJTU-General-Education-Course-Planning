"""Local state and the shared course planner. Each worker owns its JS context."""

import json
import math
import os
import re
import tempfile
import urllib.request
from datetime import datetime
from pathlib import Path

import quickjs

from .auth import CredentialStore
from .personal import Academic, scope_term
from .reviews import (
    load_cached_community,
    load_local_reviews,
    merge_reviews,
    parse_community_payload,
)

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
SNAPSHOT_URL = (
    "https://xjtu-general-course-planner.martin090519.chatgpt.site/api/sync/latest"
)
LIMIT = 16 * 1024 * 1024
MAX_TARGET = 3
MAX_TERM_CORE = 1
MAX_TERM_ELECTIVE = 2
TYPES = {"core": "核心课", "elective": "选修课", "external": "外部创新创业课"}
_CORE_GROUPS = ("经管类", "艺术类", "创新类")
_CODE_RE = re.compile(r"^[A-Z]+\d+$")
_TERM_RE = re.compile(r"^\d{4}-\d{4}-[123]$")


def _archive_entry(raw, term=""):
    if not isinstance(raw, dict):
        return None
    code = str(raw.get("code", "")).strip().upper()
    name = str(raw.get("name", "")).strip()
    kind = str(raw.get("type", "")).strip()
    if not _CODE_RE.fullmatch(code) or not name or kind not in ("core", "elective"):
        return None
    try:
        credits = float(raw.get("credits", 0))
    except (TypeError, ValueError):
        return None
    if not math.isfinite(credits) or not 0 < credits <= 30:
        return None
    raw_groups = raw.get("coreGroups")
    groups = (
        [g for g in dict.fromkeys(raw_groups) if g in _CORE_GROUPS]
        if isinstance(raw_groups, list)
        else []
    )
    last_term = str(term or raw.get("lastTerm", "")).strip()
    if not _TERM_RE.fullmatch(last_term):
        last_term = ""
    return {
        "code": code,
        "name": name[:120],
        "type": kind,
        "module": str(raw.get("module", "")).strip()[:100],
        "credits": credits,
        "coreGroups": groups,
        "entrepreneurship": bool(raw.get("entrepreneurship", False)),
        "department": str(raw.get("department", "")).strip()[:200],
        "lastTerm": last_term,
    }


def _merge_archive_entry(old, new):
    if not old:
        return new
    old_term, new_term = old.get("lastTerm", ""), new.get("lastTerm", "")
    if old_term and new_term and new_term < old_term:
        primary, fallback = old, new
    else:
        primary, fallback = new, old
    return {
        "code": primary["code"],
        "name": primary["name"] or fallback["name"],
        "type": primary["type"],
        "module": primary["module"] or fallback["module"],
        "credits": primary["credits"] or fallback["credits"],
        "coreGroups": list(primary["coreGroups"] or fallback["coreGroups"]),
        "entrepreneurship": bool(
            primary["entrepreneurship"]
            if primary["module"]
            else fallback["entrepreneurship"]
        ),
        "department": primary["department"] or fallback["department"],
        "lastTerm": max(old_term, new_term),
    }


def _load_archive_entries(path):
    entries = []
    if not path.exists():
        return entries
    try:
        raw = json.loads(path.read_bytes())
        items = raw.get("courses", []) if isinstance(raw, dict) else []
        if isinstance(items, list):
            for item in items:
                clean = _archive_entry(item)
                if clean:
                    entries.append(clean)
    except (OSError, ValueError, TypeError):
        pass
    return entries


def stamp(value):
    return datetime.fromisoformat(value).astimezone().strftime("%Y-%m-%d %H:%M")


def download():
    request = urllib.request.Request(
        SNAPSHOT_URL, headers={"Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=20) as response:
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("课程文件过大")
        return json.loads(data)


def write_file(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(text.encode("utf-8"))
            f.close()
            os.replace(tmp, path)
        finally:
            f.close()
            tmp.unlink(missing_ok=True)


def dump(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False)


def defaults():
    return {
        "version": 1,
        "school": {},
        "curriculum": None,
        "cohort": 2026,
        "target": 2,
        "completed": [],
        "busy": [],
        "retained": [],
        "excluded": [],
        "avoidNegative": True,
        "allowPractice": False,
        "autoSyncCatalog": False,
        "tutorial": True,
        "tour": True,
        "skippedVersion": "",
        "theme": "light",
        "motion": "standard",
        "step": 0,
    }


class Engine:
    def __init__(self):
        self.ctx = quickjs.Context()
        for file in [
            PUBLIC / "curriculum.js",
            PUBLIC / "engine.js",
            PUBLIC / "sync-core.js",
            ROOT / "desktop/bridge.js",
        ]:
            self.ctx.eval(file.read_text(encoding="utf-8"))
        self.invoke = self.ctx.get("invoke")

    def __call__(self, action, data=None):
        try:
            return json.loads(self.invoke(action, dump(data)))
        except quickjs.JSException as exc:
            raise ValueError(str(exc).splitlines()[0].removeprefix("Error: ")) from exc


def generate(data, state):
    engine = Engine()
    engine("init", data)
    return engine("generate", state)


def merge(raw, bundled, current, *, official=False):
    return Engine()(
        "sync",
        {"raw": raw, "bundled": bundled, "current": current, "official": official},
    )


class Model:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.auth = CredentialStore(self.folder)
        self.profile = self.folder / "profile.json"
        self.cache = self.folder / "courses.json"
        self.archive_path = self.folder / "course-archive.json"
        self.community_reviews_path = self.folder / "community-reviews.json"
        self.local_reviews_path = self.folder / "local-reviews.json"
        self.engine = Engine()
        self.bundled = json.loads((PUBLIC / "data/catalog.json").read_bytes())
        self.base_reviews = list(self.bundled.get("reviews", []))
        self.community_cache = load_cached_community(
            self.community_reviews_path, PUBLIC / "data/community-reviews.json"
        )
        self.local_reviews = load_local_reviews(self.local_reviews_path)
        self.review_revision = 0
        self.reviews_synced_at = ""
        self.archive = {}
        self.known_courses = []
        self._load_archives()
        self.warnings = []
        data = self.bundled
        if self.cache.exists():
            try:
                data = merge(json.loads(self.cache.read_bytes()), data, data)["next"]
            except (OSError, ValueError, TypeError):
                self.warnings.append("本地课程快照无效，已使用内置数据。")
        self.state = defaults()
        self.install(data)
        if self.profile.exists():
            try:
                self.state = self.validate(json.loads(self.profile.read_bytes()))
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                # Never overwrite an unreadable profile.
                backup = self.profile.with_name(
                    f"profile-{datetime.now():%Y%m%d-%H%M%S-%f}.bak"
                )
                self.profile.rename(backup)
                self.warnings.append(f"个人记录无法读取，已备份至 {backup}")

    def _merge_archive(self, courses, term=""):
        for raw in courses:
            entry = _archive_entry(raw, term)
            if entry:
                code = entry["code"]
                self.archive[code] = _merge_archive_entry(self.archive.get(code), entry)

    def _load_archives(self):
        self.archive = {}
        for path in (PUBLIC / "data/history-courses.json", self.archive_path):
            self._merge_archive(_load_archive_entries(path))
        try:
            bundled_term = scope_term(self.bundled["meta"]["scope"])
        except (KeyError, ValueError, TypeError):
            bundled_term = ""
        self._merge_archive(self.bundled.get("courses", []), bundled_term)

    def _rebuild_known(self):
        current_codes = {c["code"] for c in self.courses}
        current_items, past_items = [], []
        for code in sorted(self.archive):
            item = {
                **self.archive[code],
                "coreGroups": list(self.archive[code]["coreGroups"]),
                "inCurrent": code in current_codes,
            }
            if item["inCurrent"]:
                current_items.append(item)
            else:
                past_items.append(item)
        self.known_courses = current_items + past_items

    def save_archive(self, courses=None, term=""):
        self._merge_archive(self.courses, getattr(self, "term", ""))
        if courses:
            self._merge_archive(courses, term)
        payload = {
            "version": 1,
            "courses": [self.archive[k] for k in sorted(self.archive)],
        }
        try:
            write_file(self.archive_path, dump(payload))
        except OSError:
            pass

    def validate(self, s):
        if not isinstance(s, dict) or s.get("version") != 1:
            raise ValueError("个人记录版本不兼容")
        out = defaults()
        for k, v in out.items():
            if k in s and k not in ("curriculum", "theme", "motion", "autoSyncCatalog"):
                if type(s[k]) is not type(v):
                    raise ValueError("个人记录格式错误")
                out[k] = s[k]
        if s.get("curriculum") is not None:
            out["curriculum"] = self.engine("validate", s["curriculum"])
        if s.get("theme") in ("light", "dark", "system"):
            out["theme"] = s["theme"]
        if s.get("motion") in ("standard", "reduced", "off"):
            out["motion"] = s["motion"]
        out["autoSyncCatalog"] = s.get("autoSyncCatalog") is True
        if 1 <= out["target"] <= 6:
            out["target"] = min(out["target"], MAX_TARGET)
        if (
            not 1 <= out["target"] <= MAX_TARGET
            or out["step"] not in range(4)
            or not 2000 <= out["cohort"] <= 2035
        ):
            raise ValueError("选课设置无效")
        if len(out["retained"]) > MAX_TARGET or not all(
            isinstance(k, str) for k in out["retained"] + out["busy"]
        ):
            raise ValueError("课表记录无效")
        clean_excluded = []
        seen_excluded = set()
        for item in out["excluded"]:
            if isinstance(item, str):
                text = item.strip()
                if not text:
                    continue
                code = text.upper() if _CODE_RE.fullmatch(text.upper()) else ""
                name = "" if code else text[:120]
            elif isinstance(item, dict):
                code = str(item.get("code", "")).strip().upper()[:40]
                name = str(item.get("name", "")).strip()[:120]
                if not code and not name:
                    continue
            else:
                raise TypeError("已排除课程记录无效")
            key = code or name.casefold()
            if key in seen_excluded:
                continue
            seen_excluded.add(key)
            clean_excluded.append({"code": code, "name": name})
        out["excluded"] = clean_excluded
        for c in out["completed"]:
            if (
                not c["name"].strip()
                or c["type"] not in TYPES
                or not 0 < c["credits"] <= 30
                or not isinstance(c["coreGroups"], list)
            ):
                raise ValueError("已修记录无效")
        self.academic = Academic(
            out["school"], self.courses, self.term, self.known_courses
        )
        return out

    def set_school(self, data):
        academic = Academic(data, self.courses, self.term, self.known_courses)
        updated = {**self.state, "school": data}
        count = len(academic.planning(updated, self.by_id)["retained"])
        updated["target"] = max(updated["target"], min(count, MAX_TARGET))
        write_file(self.profile, dump(updated))
        self.state.update(updated)
        self.academic = academic

    @property
    def planning(self):
        return self.academic.planning(self.state, self.by_id)

    def install(self, data):
        merged_reviews, remaining_local = merge_reviews(
            self.base_reviews,
            self.community_cache.get("reviews", []),
            self.local_reviews,
        )
        if remaining_local != self.local_reviews:
            try:
                self._save_local_reviews(remaining_local)
            except OSError:
                self.warnings.append(
                    "本地待同步评价清单未能更新，请检查目录权限和磁盘空间。"
                )
            self.local_reviews = remaining_local
        enriched = self.engine(
            "attachReviews", {"data": data, "reviews": merged_reviews}
        )
        result = self.engine("init", enriched)
        self.data = enriched
        self.term = scope_term(enriched["meta"]["scope"])
        self.courses = result["courses"]
        self.by_id = {c["id"]: c for c in self.courses}
        self.modules = result["modules"]
        self._merge_archive(self.courses, self.term)
        self._rebuild_known()
        self.academic = Academic(
            self.state["school"], self.courses, self.term, self.known_courses
        )

        self.review_revision += 1

    def _save_local_reviews(self, items):
        write_file(self.local_reviews_path, dump({"version": 1, "reviews": items}))

    def rebuild_reviews(self):
        self.install(self.data)

    def apply_remote_reviews(self, payload):
        parsed = parse_community_payload(payload)
        previous = self.community_cache
        old = {r["id"]: r for r in previous["reviews"]}
        new = {r["id"]: r for r in parsed["reviews"]}
        synced = datetime.now().strftime("%Y-%m-%d %H:%M")
        if not parsed["updatedAt"]:
            raise ValueError("远端评价缺少发布时间，已保留当前数据。")
        if previous.get("updatedAt"):
            before = datetime.fromisoformat(previous["updatedAt"]).astimezone()
            after = datetime.fromisoformat(parsed["updatedAt"]).astimezone()
            if after < before:
                raise ValueError("远端评价比本地缓存旧，已保留当前数据。")
        # A newer publication may contain the same reviews. Persist the timestamp
        # so a stale mirror cannot undo it after the next restart.
        if old != new or previous.get("updatedAt") != parsed["updatedAt"]:
            write_file(self.community_reviews_path, dump(parsed))
            self.community_cache = parsed
        if old != new:
            self.rebuild_reviews()
        self.reviews_synced_at = synced
        return len(new.keys() - old.keys()), len(new)

    def add_local_review(self, entry):
        items = [r for r in self.local_reviews if r.get("id") != entry.get("id")] + [
            entry
        ]
        self._save_local_reviews(items)
        self.local_reviews = items
        self.rebuild_reviews()

    def remove_local_review(self, review_id):
        items = [r for r in self.local_reviews if r.get("id") != review_id]
        if len(items) == len(self.local_reviews):
            return False
        self._save_local_reviews(items)
        self.local_reviews = items
        self.rebuild_reviews()
        return True

    def review_counts(self):
        reviews = self.data.get("reviews", [])
        table_n = sum(1 for r in reviews if r.get("source", "table") == "table")
        community_n = sum(
            1 for r in reviews if r.get("source") in ("community", "tencent")
        )
        local_n = sum(1 for r in reviews if r.get("source") == "local")
        return {
            "total": len(reviews),
            "table": table_n,
            "community": community_n,
            "local": local_n,
            "matched": self.data.get("meta", {}).get("matchedCourses", 0),
        }

    def presets(self):
        return self.engine("presets")

    def exclude_course(self, course):
        code = str(course.get("code", "")).strip().upper()
        name = str(course.get("name", "")).strip()
        if not code and not name:
            return False
        for item in self.state["excluded"]:
            if (code and item.get("code") == code) or (
                not code and name and item.get("name") == name
            ):
                return False
        self.state["excluded"].append({"code": code, "name": name})
        return True

    def restore_excluded(self, entry):
        code = (
            entry.get("code", "").strip().upper()
            if isinstance(entry, dict)
            else str(entry).strip().upper()
        )
        name = entry.get("name", "").strip() if isinstance(entry, dict) else ""
        before = len(self.state["excluded"])
        self.state["excluded"] = [
            item
            for item in self.state["excluded"]
            if not (
                (code and item.get("code", "").upper() == code)
                or (name and item.get("name") == name)
            )
        ]
        return len(self.state["excluded"]) != before

    def clear_excluded(self):
        if not self.state["excluded"]:
            return False
        self.state["excluded"] = []
        return True

    def is_excluded(self, course):
        code = str(course.get("code", "")).strip().upper()
        name = str(course.get("name", "")).strip()
        return any(
            (code and item.get("code", "").upper() == code)
            or (name and item.get("name") == name)
            for item in self.state["excluded"]
        )

    def save(self):
        write_file(self.profile, dump(self.state))

    @property
    def program(self):
        return (self.state["curriculum"] or {}).get("name", "全校通用通识方案")

    @property
    def fixed(self):
        return [self.by_id[k] for k in self.planning["retained"] if k in self.by_id]

    def add(self, course, retained=False):
        s = self.state
        if self.engine(
            "duplicate",
            {
                "course": course,
                "others": [
                    c
                    for c in self.planning["completed"]
                    if retained or c.get("module") != "待确认"
                ]
                + self.fixed,
            },
        ):
            raise ValueError("这门课已在已修或在修记录中，同一课程只能记一次。")
        if retained:
            if len(self.planning["retained"]) >= MAX_TARGET:
                raise ValueError(
                    f"本学期最多保留 {MAX_TARGET} 门通识课（{MAX_TERM_CORE} 核心 + {MAX_TERM_ELECTIVE} 选修）。"
                )
            limit = MAX_TERM_CORE if course["type"] == "core" else MAX_TERM_ELECTIVE
            if sum(c["type"] == course["type"] for c in self.fixed) >= limit:
                raise ValueError(
                    f"本学期{TYPES[course['type']]}已达 {limit} 门上限，请先核对在修记录。"
                )
            s["retained"].append(course["id"])
            s["target"] = max(
                s["target"], min(len(self.planning["retained"]), MAX_TARGET)
            )
        else:
            s["completed"].append(
                {
                    "name": course.get("name", ""),
                    "code": course.get("code", ""),
                    "module": course.get("module", ""),
                    "credits": course.get("credits", 0),
                    "type": course.get("type", ""),
                    "coreGroups": list(course.get("coreGroups") or []),
                    "entrepreneurship": bool(course.get("entrepreneurship", False)),
                    "department": course.get("department", ""),
                }
            )

    def export(self, plan):
        meta = self.data["meta"]
        lines = [
            "西交通识选课方案 · " + plan["title"],
            meta["scope"],
            "课程采集时间  " + stamp(meta["capturedAt"]),
            "培养方案  " + self.program,
            "生成时间  " + datetime.now().strftime("%Y-%m-%d %H:%M"),
            "",
        ]
        for i, c in enumerate(self.fixed + plan["courses"]):
            role = (
                "本学期在修"
                if i < len(self.fixed)
                else f"第{i - len(self.fixed) + 1}志愿"
            )
            lines.extend(
                [
                    f"{role}  {c['name']}  {c['id']}  {c['teachers']}",
                    f"{c['module']} · {TYPES[c['type']]} · {c['credits']} 学分",
                    *c["scheduleText"],
                    f"余量 {c['remaining']} / 容量 {c['capacity']}  已选 {c['enrolledText']}  "
                    + self.engine("pressure", c),
                    "民间评价  " + rating(c),
                    *c["remarks"],
                    "",
                ]
            )
        lines.extend(["预计进展", *plan["differences"], *plan["after"]["violations"]])
        lines.extend(
            "尚缺必修  " + i["label"]
            for i in plan["after"]["items"]
            if i["key"].startswith("required-") and not i["current"]
        )
        lines.extend(
            [
                "",
                "以上顺序为不同课程的规划优先级。学校系统中的教学班志愿请按选课通知填写。",
                "余量不代表录取概率。钱学森学院学生请按学院规定核对选课上限。",
                "请在学校系统核对课程时间与余量并手动提交。",
            ]
        )
        return "\ufeff" + "\n".join(lines)


def rating(c):
    return (
        "暂无评分"
        if c["reviewScore"] is None
        else f"{c['reviewScore']:.1f} / 5" + (" · 有分歧" if c["reviewMixed"] else "")
    )
