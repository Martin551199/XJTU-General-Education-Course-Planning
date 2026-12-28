"""Read-only school records. Manual records and timetable edits stay independent."""

import math
import re
import unicodedata
from datetime import datetime

DEFAULT_TERM = "2026-2027-2"
TERM = DEFAULT_TERM
_TERM_FULL = {"1": "第一学期", "2": "第二学期", "3": "第三学期"}
_TERM_SEASON = {"1": "秋", "2": "春", "3": "夏"}
_TERM_MAP = {
    "一": "1",
    "二": "2",
    "三": "3",
    "1": "1",
    "2": "2",
    "3": "3",
    "秋": "1",
    "春": "2",
    "夏": "3",
}
_LAB_PREFIX_RE = re.compile(r"^\s*(?:【实】|\[实\]|（实）|\(实\))\s*")
_LAB_SUFFIX_RE = re.compile(r"^(.*?)\s*【([^【】]+)】(?:\s*-\d+)?\s*$")
_LAB_LOCATION_TOKENS = ("实验室", "实验中心", "实验楼", "实验机房")


def _parse_lab_name(raw_name):
    text = str(raw_name or "").strip()
    is_lab = bool(_LAB_PREFIX_RE.match(text))
    if not is_lab:
        return text, False, ""
    stripped = _LAB_PREFIX_RE.sub("", text, count=1).strip()
    match = _LAB_SUFFIX_RE.match(stripped)
    if match and match[1].strip():
        return match[1].strip(), True, match[2].strip()
    return stripped or text, True, ""


def _row_lab_info(row):
    base_name, name_is_lab, project = _parse_lab_name(row.get("KCM", ""))
    detail = str(row.get("SYXMMC") or "").strip() or project
    flag = any(
        str(row.get(k) or "").strip().lower() in ("1", "true", "是")
        for k in ("SFSY", "SFXY")
    )
    method = " ".join(
        str(row.get(k) or "")
        for k in ("SKFSDM_DISPLAY", "SKFS", "KCLXDM_DISPLAY", "KCLX")
    )
    location = str(row.get("JASMC") or "")
    loc_is_lab = any(token in location for token in _LAB_LOCATION_TOKENS)
    is_lab = name_is_lab or bool(detail) or flag or ("实验" in method) or loc_is_lab
    return base_name, is_lab, detail


def parse_term(term):
    m = re.fullmatch(r"(\d{4})-(\d{4})-([123])", str(term or ""))
    if not m or int(m[2]) != int(m[1]) + 1 or not 2000 <= int(m[1]) <= 2099:
        raise ValueError("规划学期格式无效")
    return int(m[1]), int(m[3])


def scope_term(scope):
    text = re.sub(
        r"[\s\u200b-\u200f\ufeff]+", "", unicodedata.normalize("NFKC", str(scope or ""))
    )
    text = re.sub(r"[–—−~至到]", "-", text).replace("切换", "")
    years = re.findall(r"(\d{4})[-/](\d{4})", text)
    terms = re.findall(r"(?:第?([一二三123])|([秋春夏])季?)学期", text)
    if len(years) != 1 or len(terms) != 1:
        raise ValueError("课程范围缺少有效学年或学期")
    start, end = int(years[0][0]), int(years[0][1])
    num = _TERM_MAP[terms[0][0] or terms[0][1]]
    term = f"{start}-{end}-{num}"
    parse_term(term)
    return term


def term_label(term):
    start, num = parse_term(term)
    year = start if num == 1 else start + 1
    return f"{year} {_TERM_SEASON[str(num)]}"


def term_full_label(term):
    start, num = parse_term(term)
    return f"{start}-{start + 1}学年 {_TERM_FULL[str(num)]}"


def scope_badge(scope):
    try:
        label_text = term_label(scope_term(scope))
    except ValueError:
        return str(scope or "").strip()
    m = re.search(r"([\u4e00-\u9fff]{2,6}校区)", str(scope or ""))
    campus = m[1] if m else "兴庆校区"
    return f"{label_text}    /    {campus}"


def norm(value):
    return "".join(
        c for c in unicodedata.normalize("NFKC", value).casefold() if c.isalnum()
    )


def earlier_terms(cohort, grades, term=DEFAULT_TERM):
    start, num = parse_term(term)
    years = [
        int(t[:4])
        for g in grades
        if re.fullmatch(r"\d{4}-\d{4}-[123]", t := g.get("XNXQDM", ""))
    ]
    for year in range(max(start - 8, min(cohort, *years, start)), start):
        for n in (1, 2, 3):
            yield f"{year}-{year + 1}-{n}"
    for n in range(1, num):
        yield f"{start}-{start + 1}-{n}"


def record(row, term=None):
    name, _, _ = _parse_lab_name(row["KCM"])
    if not name or (term and row.get("XNXQDM") and row["XNXQDM"] != term):
        raise ValueError("课程名称或学期异常，已保留原记录。")
    match = re.search(r"([A-Za-z]+\d+)\s*[\[【(（](\d+)", row.get("JXBMC", ""))
    code = (row.get("KCH") or (match[1] if match else "")).upper()
    section = row.get("KXH") or (match[2] if match else "")
    nature = " ".join(
        dict.fromkeys(
            filter(
                None,
                (
                    row.get(key)
                    for key in (
                        "KCXZDM_DISPLAY",
                        "KCXZ",
                        "KCLBDM_DISPLAY",
                        "XGXKLBDM_DISPLAY",
                    )
                ),
            )
        )
    )
    category = row.get("XGXKLBDM")
    kind = ""
    if (
        code.startswith("CORE")
        or category == "07"
        or ("通识" in nature and "核心" in nature)
    ):
        kind = "core"
    elif (
        code.startswith("GNED")
        or category == "06"
        or ("通识" in nature and "选修" in nature)
    ):
        kind = "elective"
    elif "通识" in nature:
        kind = "unknown"
    credits = float(row.get("XF") or 0)
    if not math.isfinite(credits) or not 0 <= credits <= 100:
        raise ValueError("学分异常")
    return {
        "name": name,
        "code": code,
        "section": section,
        "term": term or row.get("XNXQDM", ""),
        "nature": nature,
        "type": kind,
        "credits": credits,
        "teachers": row.get("SKJS", ""),
        "sessions": [],
        "status": "曾选",
    }


def session(row):
    bits = row["SKZC"]
    if not re.fullmatch("[01]{1,64}", bits) or "1" not in bits:
        raise ValueError("课表周次无法识别")
    day, start, end = (int(row[k]) for k in ("SKXQ", "KSJC", "JSJC"))
    if not (1 <= day <= 7 and 1 <= start <= end <= 24):
        raise ValueError("课表节次无法识别")
    _, is_lab, detail = _row_lab_info(row)
    slot = {
        "weeks": [i for i, b in enumerate(bits, 1) if b == "1"],
        "day": day,
        "start": start,
        "end": end,
        "location": row.get("JASMC", ""),
    }
    if is_lab:
        slot["lab"] = True
    if detail:
        slot["detail"] = detail
    return slot


def identity(course):
    return course["code"] or norm(course["name"])


def snapshot(schedule, grades, previous, term=DEFAULT_TERM):
    parse_term(term)
    active, history = {}, {}
    rows = []
    for row in schedule:
        c = record(row, term)
        key = (identity(c), c["section"])
        rows.append((key, c, row))
        group = active.setdefault(key, c.copy())
        group["status"] = "在修"
        # A lab may be listed before the lecture and lack its credit or nature.
        if "实验" in group["name"] and "实验" not in c["name"]:
            group["name"] = c["name"]
        for field in ("type", "credits", "nature", "teachers"):
            group[field] = group[field] or c[field]
    for key, c, row in rows:
        group = active[key]
        if any(row.get(k) for k in ("SKZC", "SKXQ", "KSJC", "JSJC")):
            slot = session(row)
            if "实验" in c["name"] and "实验" not in group["name"]:
                slot["lab"] = True
            if slot not in group["sessions"]:
                group["sessions"].append(slot)
    for old_term, rows in previous.items():
        for row in rows:
            c = record(row, old_term)
            history[old_term, identity(c)] = c
    for row in grades:
        c = record(row)
        valid = row.get("SFYX", "").lower() in ("", "1", "true", "是")
        flag = row["SFJG"].lower()
        if flag not in ("1", "0", "true", "false", "是", "否", ""):
            raise ValueError("无法识别通过状态")
        passed = flag in ("1", "true", "是") and valid
        if passed and row.get("XF") in (None, ""):
            raise ValueError("缺少已修学分")
        c["status"] = "已通过" if passed else ("未通过" if valid and flag else "曾选")
        key = c["term"], identity(c)
        old = history.get(key)
        if old:
            if old["status"] == "已通过" and not passed:
                continue
            c["type"] = c["type"] or old["type"]
            c["nature"] = c["nature"] or old["nature"]
        history[key] = c
    return {
        "term": term,
        "updated": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "current": list(active.values()),
        "history": sorted(history.values(), key=lambda c: c["term"], reverse=True),
    }


def slots(c):
    return {
        f"{w}-{s['day']}-{p}"
        for s in c["sessions"]
        for w in s["weeks"]
        for p in range(s["start"], s["end"] + 1)
    }


def same(a, b):
    return (a["code"] and a["code"] == b["code"]) or norm(a["name"]) == norm(b["name"])


def choose(c, choices):
    if c["section"]:
        section = c["section"].strip("[]").zfill(2)
        return next((v for v in choices if v["id"].endswith(f"[{section}]")), None)
    if c["sessions"]:
        choices = [v for v in choices if slots(v) == slots(c)]
    if len(choices) > 1 and c["teachers"]:
        choices = [v for v in choices if norm(c["teachers"]) == norm(v["teachers"])]
    return choices[0] if len(choices) == 1 else None


class Academic:
    def __init__(self, data, catalog, term=DEFAULT_TERM, archive=None):
        parse_term(term)
        self.target_term = term
        self.term = ""
        self.term_mismatch = False
        if data:
            if not isinstance(data.get("updated"), str) or not all(
                isinstance(data.get(k), list) for k in ("current", "history")
            ):
                raise ValueError("教务课表格式异常")
            parse_term(data.get("term"))
            self.term = data["term"]
            self.term_mismatch = self.term != term
        self.current, self.history, self.earned, self.completed = [], [], [], []
        self.warnings = []
        if self.term_mismatch:
            self.warnings.append(
                f"教务课表为 {term_full_label(self.term)}，与当前课程库（{term_full_label(term)}）不一致，已暂停按旧课表避让"
            )
        by_code, by_name = {}, {}
        ref_by_code, ref_by_name = {}, {}
        for item in catalog:
            by_code.setdefault(item["code"], []).append(item)
            by_name.setdefault(norm(item["name"]), []).append(item)
            ref_by_code.setdefault(item["code"], item)
            ref_by_name.setdefault(norm(item["name"]), item)
        for item in archive or ():
            if item.get("code"):
                ref_by_code.setdefault(item["code"], item)
            if item.get("name"):
                ref_by_name.setdefault(norm(item["name"]), item)
        seen = set()
        for source in ("current", "history"):
            for raw in data.get(source, []):
                c = raw.copy()
                if (
                    not isinstance(c["sessions"], list)
                    or not 0 <= c["credits"] <= 100
                    or c.get("type") not in ("core", "elective", "unknown", "")
                ):
                    raise ValueError("个人课程格式异常")
                for k in (
                    "section",
                    "name",
                    "code",
                    "type",
                    "nature",
                    "status",
                    "term",
                    "teachers",
                ):
                    if not isinstance(c[k], str):
                        raise TypeError("课程字段异常")
                for slot in c["sessions"]:
                    if not (
                        1 <= slot["day"] <= 7
                        and 1 <= slot["start"] <= slot["end"] <= 24
                        and all(1 <= w <= 64 for w in slot["weeks"])
                        and isinstance(slot["location"], str)
                        and isinstance(slot.get("lab", False), bool)
                        and isinstance(slot.get("detail", ""), str)
                    ):
                        raise ValueError("课表时间无效")
                choices = (
                    by_code.get(c["code"], [])
                    if c["code"]
                    else by_name.get(norm(c["name"]), [])
                )
                ref = (
                    ref_by_code.get(c["code"])
                    if c["code"]
                    else ref_by_name.get(norm(c["name"]))
                )
                if choices:
                    c["type"], c["code"] = choices[0]["type"], choices[0]["code"]
                    c["credits"] = c["credits"] or choices[0]["credits"]
                elif ref:
                    c["type"], c["code"] = ref["type"], ref["code"]
                    c["credits"] = c["credits"] or ref["credits"]
                if source == "current":
                    if self.term_mismatch:
                        continue
                    self.current.append(c)
                    if not c["sessions"]:
                        self.warnings.append(c["name"] + " 未排定时间，请手动补充忙时")
                    if c["type"]:
                        section = choose(c, choices)
                        if section:
                            c["id"] = section["id"]
                    continue
                self.history.append(c)
                if c["status"] != "已通过" or identity(c) in seen:
                    continue
                seen.add(identity(c))
                self.earned.append(c)
                if c["type"] in ("core", "elective") and c["credits"]:
                    meta = ref or {}
                    module = meta.get("module") or "待确认"
                    if module == "待确认":
                        self.warnings.append(
                            c["name"] + " 模块待确认，可手动录入同课程号补全"
                        )
                    self.completed.append(
                        {
                            "name": c["name"],
                            "code": c["code"],
                            "type": c["type"],
                            "credits": c["credits"],
                            "module": module,
                            "coreGroups": list(meta.get("coreGroups", [])),
                            "entrepreneurship": bool(
                                meta.get("entrepreneurship", False)
                            ),
                            "department": meta.get("department", ""),
                        }
                    )
                elif c["type"]:
                    self.warnings.append(c["name"] + " 类别或学分待确认，请手动录入")
        self.credits = round(sum(c["credits"] for c in self.earned), 3)

    def planning(self, state, by_id):
        merged = {k: v for k, v in state.items() if k != "school"}
        completed = state["completed"].copy()
        for c in self.completed:
            if not any(same(c, m) for m in completed):
                completed.append(c)
        retained = state["retained"].copy()
        busy = set(state["busy"])
        unresolved = []
        for c in self.current:
            match = c.get("id")
            if c["type"]:
                if not match:
                    match = next(
                        (k for k in retained if k in by_id and same(c, by_id[k])), None
                    )
                if match:
                    if match not in retained:
                        retained.append(match)
                    busy.update(slots(c) - slots(by_id[match]))
                    continue
                unresolved.append(c["name"])
            busy.update(slots(c))
        merged.update(
            completed=completed,
            retained=retained,
            busy=sorted(busy),
            unresolved=unresolved,
        )
        return merged
