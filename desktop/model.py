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

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = ROOT / "public"
SNAPSHOT_URL = (
    "https://xjtu-general-course-planner.martin090519.chatgpt.site/api/sync/latest"
)
LIMIT = 16 * 1024 * 1024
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
        "avoidNegative": True,
        "allowPractice": False,
        "tutorial": True,
        "tour": True,
        "skippedVersion": "",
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
        self.engine = Engine()
        self.bundled = json.loads((PUBLIC / "data/catalog.json").read_bytes())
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
            if k in s and k != "curriculum":
                if type(s[k]) is not type(v):
                    raise ValueError("个人记录格式错误")
                out[k] = s[k]
        if s.get("curriculum") is not None:
            out["curriculum"] = self.engine("validate", s["curriculum"])
        if (
            out["target"] not in (1, 2)
            or out["step"] not in range(4)
            or not 2000 <= out["cohort"] <= 2035
        ):
            raise ValueError("选课设置无效")
        if len(out["retained"]) > 2 or not all(
            isinstance(k, str) for k in out["retained"] + out["busy"]
        ):
            raise ValueError("课表记录无效")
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
        updated["target"] = max(updated["target"], min(count, 2))
        write_file(self.profile, dump(updated))
        self.state.update(updated)
        self.academic = academic

    @property
    def planning(self):
        return self.academic.planning(self.state, self.by_id)

    def install(self, data):
        result = self.engine("init", data)
        self.data = data
        self.term = scope_term(data["meta"]["scope"])
        self.courses = result["courses"]
        self.by_id = {c["id"]: c for c in self.courses}
        self.modules = result["modules"]
        self._merge_archive(self.courses, self.term)
        self._rebuild_known()
        self.academic = Academic(
            self.state["school"], self.courses, self.term, self.known_courses
        )

    def save(self):
        write_file(self.profile, dump(self.state))

    @property
    def program(self):
        return (self.state["curriculum"] or {}).get("name", "能源互联网工程")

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
            if len(self.planning["retained"]) >= 2:
                raise ValueError("本学期最多保留两门通识课。")
            s["retained"].append(course["id"])
            s["target"] = max(s["target"], len(self.planning["retained"]))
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
            if (i["key"] == "energy" or i["key"].startswith("required-"))
            and not i["current"]
        )
        lines.extend(
            [
                "",
                "仅提交一套方案。第二志愿有落选风险，余量不代表录取概率。",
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
