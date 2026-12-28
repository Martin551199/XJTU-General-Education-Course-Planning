"""Import exported Tencent Doc (.xlsx / .csv) reviews into public/data/community-reviews.json."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

if __package__:
    from .review_fields import RATING_VALUES, parse_rating
else:
    from review_fields import RATING_VALUES, parse_rating

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TARGET = ROOT / "public/data/community-reviews.json"
CODE_RE = re.compile(r"^[A-Z]+\d+$")
COL_REF_RE = re.compile(r"^([A-Za-z]+)")
LEADING_NUM_RE = re.compile(r"^\s*\d+\s*[.、)）:：-]\s*")
PAREN_HINT_RE = re.compile(r"[（(][^）)]*[）)]")


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _col_index(ref: str) -> int:
    match = COL_REF_RE.match(ref or "")
    if not match:
        return -1
    idx = 0
    for ch in match.group(1).upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _read_xlsx_rows(xlsx_path: Path) -> list[dict[str, str]]:
    """Read the first non-empty sheet of an .xlsx file using Python stdlib only."""
    with zipfile.ZipFile(xlsx_path, "r") as zf:
        names = set(zf.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root:
                if _local_tag(si.tag) != "si":
                    continue
                parts = [
                    elem.text or "" for elem in si.iter() if _local_tag(elem.tag) == "t"
                ]
                shared.append("".join(parts))

        sheet_target = "xl/worksheets/sheet1.xml"
        if "xl/workbook.xml" in names and "xl/_rels/workbook.xml.rels" in names:
            wb = ET.fromstring(zf.read("xl/workbook.xml"))
            rels = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            rel_map = {
                rel.attrib.get("Id", ""): rel.attrib.get("Target", "")
                for rel in rels
                if _local_tag(rel.tag) == "Relationship"
            }
            for elem in wb.iter():
                if _local_tag(elem.tag) == "sheet":
                    rid = next(
                        (
                            v
                            for k, v in elem.attrib.items()
                            if k.endswith("}id") or k == "r:id"
                        ),
                        "",
                    )
                    target = rel_map.get(rid, "").lstrip("/")
                    if target and not target.startswith("xl/"):
                        target = f"xl/{target}"
                    if target in names:
                        sheet_target = target
                        break
        if sheet_target not in names:
            candidates = sorted(
                n
                for n in names
                if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")
            )
            if not candidates:
                raise ValueError("Excel 文件中未找到工作表")
            sheet_target = candidates[0]

        sheet_root = ET.fromstring(zf.read(sheet_target))
        matrix: list[list[str]] = []
        for row_el in sheet_root.iter():
            if _local_tag(row_el.tag) != "row":
                continue
            cells: list[str] = []
            for c_el in row_el:
                if _local_tag(c_el.tag) != "c":
                    continue
                col = _col_index(c_el.attrib.get("r", ""))
                if col < 0:
                    col = len(cells)
                if col >= len(cells):
                    cells.extend([""] * (col - len(cells) + 1))
                cell_type = c_el.attrib.get("t", "")
                val_text = ""
                if cell_type == "inlineStr":
                    val_text = "".join(
                        t.text or "" for t in c_el.iter() if _local_tag(t.tag) == "t"
                    )
                else:
                    v_el = next(
                        (child for child in c_el if _local_tag(child.tag) == "v"), None
                    )
                    raw_v = (v_el.text or "") if v_el is not None else ""
                    if cell_type == "s" and raw_v.isdigit():
                        s_idx = int(raw_v)
                        val_text = shared[s_idx] if 0 <= s_idx < len(shared) else ""
                    else:
                        val_text = raw_v
                cells[col] = val_text.strip()
            if any(cells):
                matrix.append(cells)

    header_idx = next(
        (i for i, r in enumerate(matrix) if sum(1 for v in r if v) >= 2), -1
    )
    if header_idx < 0:
        return []
    headers = [h.strip() for h in matrix[header_idx]]
    out: list[dict[str, str]] = []
    for data_row in matrix[header_idx + 1 :]:
        record: dict[str, str] = {}
        for idx, h in enumerate(headers):
            if not h:
                continue
            record[h] = data_row[idx].strip() if idx < len(data_row) else ""
        if any(record.values()):
            out.append(record)
    return out


def _read_csv_rows(csv_path: Path) -> list[dict[str, str]]:
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        return [
            {
                str(k).strip(): str(v or "").strip()
                for k, v in row.items()
                if k is not None
            }
            for row in csv.DictReader(f)
        ]


def _read_table_rows(file_path: Path) -> list[dict[str, str]]:
    suffix = file_path.suffix.lower()
    if suffix == ".xlsx":
        return _read_xlsx_rows(file_path)
    if suffix == ".csv":
        return _read_csv_rows(file_path)
    raise ValueError(
        f"暂不支持的文件格式：{suffix or '无扩展名'}（请导出为 .xlsx 或 .csv）"
    )


def _norm_header(header: str) -> str:
    cleaned = LEADING_NUM_RE.sub("", str(header or "").strip())
    cleaned = PAREN_HINT_RE.sub("", cleaned)
    return re.sub(r"\s+", "", cleaned)


def _pick(
    row: dict[str, str],
    exact: tuple[str, ...],
    contains: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
) -> str:
    for key in exact:
        if key in row and str(row[key] or "").strip():
            return str(row[key]).strip()
    norm_map = [(_norm_header(k), str(v or "").strip()) for k, v in row.items()]
    for key in exact:
        for nk, val in norm_map:
            if nk == key and val:
                return val
    for kw in contains:
        for nk, val in norm_map:
            if kw in nk and val and not any(ex in nk for ex in exclude):
                return val
    return ""


def _parse_created_time(raw: str) -> str:
    text = (raw or "").strip()
    if not text:
        return utc_now_iso()
    try:
        serial = float(text)
        if 35000 <= serial <= 70000:
            dt = datetime(1899, 12, 30, tzinfo=UTC) + timedelta(days=serial)
            return dt.strftime("%Y-%m-%d")
    except ValueError:
        pass
    return text[:40]


def import_file(
    source_path: Path, target_path: Path = DEFAULT_TARGET
) -> tuple[int, int]:
    """Import reviews from an exported .xlsx or .csv file with deduplication."""
    source_path = Path(source_path)
    if not source_path.is_file():
        raise FileNotFoundError(f"找不到文件：{source_path}")

    if target_path.is_file():
        data = json.loads(target_path.read_text(encoding="utf-8"))
    else:
        data = {"version": 1, "updatedAt": "", "reviews": []}
    reviews = list(data.get("reviews") or [])
    seen_ids = {r.get("id") for r in reviews}
    seen_fp = {
        (
            str(r.get("name", "")).casefold(),
            str(r.get("rating", "")),
            str(r.get("comment", "")),
        )
        for r in reviews
    }

    rows = _read_table_rows(source_path)
    added = 0
    for row in rows:
        name = _pick(
            row,
            ("课程名称", "课程名", "课程"),
            contains=("课程名", "课程名称"),
            exclude=("课程号", "编号"),
        )[:120]
        if not name:
            continue
        code = _pick(
            row,
            ("课程号", "课程编号", "编号"),
            contains=("课程号", "课程编号"),
        ).upper()[:40]
        if code and not CODE_RE.fullmatch(code):
            code = ""
        teacher = _pick(
            row,
            ("授课教师", "任课教师", "教师", "老师"),
            contains=("教师", "老师"),
        )[:80]
        term = _pick(row, ("修读学期", "学期"), contains=("学期",))[:40]
        rating_raw = _pick(
            row,
            ("推荐等级", "评分", "等级"),
            contains=("推荐等级", "评分", "推荐度", "等级"),
        )
        rating = parse_rating(rating_raw)
        comment = _pick(
            row,
            ("详细评价", "评价内容", "评价", "考核方式与体验"),
            contains=("详细评价", "评价内容", "评价", "体验", "感受", "建议"),
            exclude=("推荐等级", "评分"),
        )[:2000]
        if not rating and not comment:
            continue
        fp = (name.casefold(), rating, comment)
        if fp in seen_fp:
            continue
        digest = hashlib.sha256(
            f"{code}|{name}|{teacher}|{rating}|{comment}".encode()
        ).hexdigest()[:10]
        review_id = f"tdoc-{digest}"
        if review_id in seen_ids:
            continue
        created = _parse_created_time(
            _pick(
                row,
                ("提交时间", "填写时间", "日期", "时间"),
                contains=("提交时间", "填写时间", "时间", "日期"),
            )
        )
        reviews.append(
            {
                "id": review_id,
                "code": code,
                "name": name,
                "teacher": teacher,
                "term": term,
                "rating": rating or None,
                "value": RATING_VALUES.get(rating),
                "comment": comment,
                "createdAt": created,
                "source": "tencent",
                "issueNumber": 0,
            }
        )
        seen_ids.add(review_id)
        seen_fp.add(fp)
        added += 1

    if added:
        out = {"version": 1, "updatedAt": utc_now_iso(), "reviews": reviews}
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_text(
            json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return added, len(reviews)


def import_csv(csv_path: Path, target_path: Path = DEFAULT_TARGET) -> tuple[int, int]:
    """Backward-compatible alias for import_file (supports both .csv and .xlsx)."""
    return import_file(csv_path, target_path)


def _choose_file_dialog() -> Path | None:
    downloads = Path.home() / "Downloads"
    start_dir = str(downloads if downloads.is_dir() else ROOT)
    try:
        from PySide6.QtWidgets import QApplication, QFileDialog

        app = QApplication.instance() or QApplication([])
        selected, _ = QFileDialog.getOpenFileName(
            None,
            "选择腾讯文档导出的评价表格（.xlsx 或 .csv）",
            start_dir,
            "表格文件 (*.xlsx *.csv);;所有文件 (*.*)",
        )
        app.quit()
        return Path(selected) if selected else None
    except Exception:  # noqa: BLE001
        raw = (
            input("请输入导出的 .xlsx 或 .csv 文件完整路径（直接回车取消）：")
            .strip()
            .strip('"')
        )
        return Path(raw) if raw else None


def _git_push_reviews(target_path: Path, added: int) -> None:
    rel = target_path.resolve().relative_to(ROOT.resolve()).as_posix()
    subprocess.run(["git", "-C", str(ROOT), "add", "--", rel], check=True)
    diff = subprocess.run(
        ["git", "-C", str(ROOT), "diff", "--cached", "--quiet", "--", rel],
        check=False,
    )
    if diff.returncode == 0:
        print("仓库中的评价数据已是最新，无需提交。")
        return
    msg = f"chore(reviews): sync {added} reviews from tencent form"
    subprocess.run(["git", "-C", str(ROOT), "commit", "-m", msg, "--", rel], check=True)
    subprocess.run(["git", "-C", str(ROOT), "push", "origin", "main"], check=True)
    print("已自动提交并推送到 GitHub（origin/main），所有用户下次打开应用将自动同步。")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "source_file",
        nargs="?",
        type=Path,
        help="Exported .xlsx or .csv file from Tencent Doc",
    )
    parser.add_argument(
        "--pick",
        action="store_true",
        help="Open a file dialog when no source_file is passed",
    )
    parser.add_argument(
        "--push",
        action="store_true",
        help="Commit only community-reviews.json and push to origin/main when new reviews are added",
    )
    parser.add_argument("--target", type=Path, default=DEFAULT_TARGET)
    args = parser.parse_args(argv)

    source = args.source_file
    if source is None:
        if not args.pick:
            parser.error(
                "请提供导出的 .xlsx / .csv 文件路径，或传入 --pick 弹窗选择文件"
            )
        source = _choose_file_dialog()
        if source is None:
            print("已取消选择文件。")
            return 0

    added, total = import_file(source, args.target)
    print(f"导入完成：新增 {added} 条评价，当前社区评价共 {total} 条。")
    if args.push:
        if added == 0:
            print("没有新增评价，跳过 Git 推送。")
        else:
            _git_push_reviews(args.target, added)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
