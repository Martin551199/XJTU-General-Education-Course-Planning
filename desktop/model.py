"""Local state and the shared course planner. Each worker owns its JS context."""

import json
import os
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
        self.engine = Engine()
        self.bundled = json.loads((PUBLIC / "data/catalog.json").read_bytes())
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
        self.academic = Academic(out["school"], self.courses, self.term)
        return out

    def set_school(self, data):
        academic = Academic(data, self.courses, self.term)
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
        self.academic = Academic(self.state["school"], self.courses, self.term)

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
                    k: course.get(k, "")
                    for k in (
                        "name",
                        "code",
                        "module",
                        "credits",
                        "type",
                        "coreGroups",
                        "entrepreneurship",
                        "department",
                    )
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
