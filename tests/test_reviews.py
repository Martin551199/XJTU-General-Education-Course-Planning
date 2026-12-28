"""Unit tests for community review sync, dual-channel submission, and repo scripts."""

import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

from desktop.reviews import (
    TENCENT_DOC_URL,
    build_github_issue_url,
    build_issue_body,
    fetch_community_reviews,
    format_tencent_row,
    is_allowed_review_url,
    make_review_entry,
    merge_reviews,
    parse_community_payload,
    submit_to_endpoint,
)
from scripts.import_reviews_csv import import_csv, import_file
from scripts.sync_reviews_from_issue import main, parse_issue_review, upsert_review


class ReviewsLogicTests(unittest.TestCase):
    def test_workflow_first_review_and_moderated_edits(self):
        with tempfile.TemporaryDirectory() as td:
            event_path = Path(td) / "event.json"
            dest = Path(td) / "output.json"
            review = make_review_entry(
                name="艺术 '与' 科学", rating="推荐", comment="示例"
            )
            event = {
                "action": "opened",
                "issue": {
                    "number": 24,
                    "body": build_issue_body(review),
                    "labels": [],
                    "created_at": "2026-12-27T14:00:00Z",
                },
                "sender": {"login": "student"},
                "repository": {"owner": {"login": "owner"}},
            }

            def run(*flags):
                event_path.write_text(json.dumps(event), encoding="utf-8")
                with (
                    patch.dict(os.environ, {"GITHUB_EVENT_PATH": str(event_path)}),
                    patch("builtins.print"),
                ):
                    return main(["--event", "--target", str(dest), *flags])

            self.assertEqual(run("--check-only"), 0)
            self.assertFalse(dest.exists())
            self.assertEqual(run(), 0)
            event["issue"]["body"] = build_issue_body(dict(review, comment="其他意见"))
            event["action"] = "edited"
            with self.assertRaises(ValueError):
                run()
            event.update(action="labeled", label={"name": "review-approved"})
            with self.assertRaises(ValueError):
                run()
            event["sender"]["login"] = "owner"
            self.assertEqual(run(), 0)
            data = json.loads(dest.read_bytes())["reviews"]
            self.assertEqual(len(data), 1)
            self.assertEqual(data[0]["comment"], "其他意见")
            self.assertEqual(data[0]["id"], "issue-24")
            review["name"] = "换行\n名称"
            with self.assertRaises(ValueError):
                parse_issue_review(build_issue_body(review), issue_number=27)

    def test_url_allowlist_and_entry_validation(self):
        self.assertTrue(
            is_allowed_review_url(
                "https://raw.githubusercontent.com/Martin551199/repo/main/reviews.json"
            )
        )
        self.assertTrue(
            is_allowed_review_url(
                "https://cdn.jsdelivr.net/gh/Martin551199/repo@main/reviews.json"
            )
        )
        self.assertFalse(is_allowed_review_url("http://raw.githubusercontent.com/a/b"))
        self.assertFalse(is_allowed_review_url("https://evil.example/reviews.json"))
        self.assertIn("docs.qq.com/form/", TENCENT_DOC_URL)

        entry = make_review_entry(
            name="电磁通史与技术前沿",
            code="core100101",
            teacher="示例教师",
            term="2026-2027学年 第二学期",
            rating="强推",
            comment="老师讲课幽默，平时作业轻松，给分很高。",
        )
        self.assertEqual(entry["code"], "CORE100101")
        self.assertEqual(entry["value"], 5)
        self.assertTrue(entry["pending"])

        for bad in (
            {"name": "", "rating": "强推", "comment": "好"},
            {"name": "课", "rating": "超神", "comment": "好"},
            {"name": "课", "rating": "推荐", "comment": "   "},
            {"name": "课", "code": "BAD CODE!", "rating": "推荐", "comment": "好"},
        ):
            with self.assertRaises(ValueError):
                make_review_entry(**bad)

    def test_issue_url_and_tencent_row_and_issue_parser_roundtrip(self):
        entry = make_review_entry(
            name="中国古典插花艺术鉴赏与实践",
            code="GNED100116",
            teacher="张老师",
            term="2026-2027学年 第二学期",
            rating="强推",
            comment="课堂动手插花很有趣\n期末交作品，给分友好。",
        )
        url = build_github_issue_url(entry)
        self.assertTrue(url.startswith("https://github.com/"))
        self.assertNotIn("labels=", url)

        row_tsv = format_tencent_row(entry)
        cols = row_tsv.split("\t")
        self.assertEqual(len(cols), 7)
        self.assertEqual(cols[0], "GNED100116")
        self.assertEqual(cols[1], "中国古典插花艺术鉴赏与实践")
        self.assertEqual(cols[4], "强推")
        self.assertNotIn("\n", cols[5])

        # Round-trip through the GitHub Action parser.
        body = build_issue_body(entry)
        parsed = parse_issue_review(body, issue_number=42)
        self.assertEqual(parsed["id"], "issue-42")
        self.assertEqual(parsed["code"], "GNED100116")
        self.assertEqual(parsed["rating"], "强推")
        self.assertEqual(parsed["value"], 5)
        self.assertEqual(parsed["issueNumber"], 42)

        # Fallback Markdown-only issue without JSON block also parses cleanly.
        md_only = (
            "- **课程名称**：音乐鉴赏\n"
            "- **课程号**：未填写\n"
            "- **授课教师**：李老师\n"
            "- **推荐等级**：推荐（4/5）\n\n"
            "### 详细评价\n"
            "听音乐写心得，轻松拿高分。\n"
        )
        parsed_md = parse_issue_review(md_only, issue_number=43)
        self.assertEqual(parsed_md["name"], "音乐鉴赏")
        self.assertEqual(parsed_md["teacher"], "李老师")
        self.assertEqual(parsed_md["value"], 4)

        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "community-reviews.json"
            changed, total = upsert_review(target, parsed)
            self.assertTrue(changed)
            self.assertEqual(total, 1)
            changed2, total2 = upsert_review(target, parsed)
            self.assertFalse(changed2)
            self.assertEqual(total2, 1)
            changed3, total3 = upsert_review(target, parsed_md)
            self.assertTrue(changed3)
            self.assertEqual(total3, 2)
            payload = parse_community_payload(json.loads(target.read_text("utf-8")))
            self.assertEqual(len(payload["reviews"]), 2)

    def test_issue_identity_and_long_comment(self):
        from urllib.parse import parse_qs, urlsplit

        entry = make_review_entry(name="音乐欣赏", rating="强避雷", comment="测" * 2000)
        params = parse_qs(urlsplit(build_github_issue_url(entry)).query)
        self.assertNotIn("body", params)
        body = build_issue_body(entry)
        first = parse_issue_review(body, issue_number=1)
        second = parse_issue_review(body, issue_number=2)
        self.assertEqual(first["comment"], entry["comment"])
        overlong = build_issue_body({**entry, "comment": entry["comment"] + "字"})
        for invalid in (overlong, overlong.split("<!--")[0]):
            with self.assertRaisesRegex(ValueError, "2000"):
                parse_issue_review(invalid, issue_number=3)
        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "test.json"
            upsert_review(dest, first)
            self.assertEqual(
                upsert_review(dest, dict(second, id=first["id"])), (True, 2)
            )
            self.assertEqual(
                upsert_review(dest, dict(second, comment="修改")), (True, 2)
            )
            data = json.loads(dest.read_bytes())["reviews"]
            self.assertEqual(data[0], first)
            self.assertEqual(data[1]["comment"], "修改")

    def test_rating_imports(self):
        from scripts.review_fields import RATING_VALUES

        with tempfile.TemporaryDirectory() as td:
            dest = Path(td) / "ratings.csv"
            dst = Path(td) / "ratings.json"
            rows = ["课程名称,推荐等级,详细评价"]
            for label, n in RATING_VALUES.items():
                rows.append(f"示例{n},{label}（{n}分）,示例")
                entry = make_review_entry(name="示例", rating=label, comment="示例")
                body = build_issue_body(entry).split("<!--")[0]
                self.assertEqual(parse_issue_review(body, issue_number=n)["value"], n)
            dest.write_text("\n".join(rows), encoding="utf-8-sig")
            self.assertEqual(import_csv(dest, dst), (5, 5))
            self.assertEqual(
                [i["value"] for i in json.loads(dst.read_bytes())["reviews"]],
                [5, 4, 3, 2, 1],
            )

    def test_merge_reviews_deduplicates_local_and_remote(self):
        base = [
            {
                "name": "华尔街",
                "sheet": "工作表1",
                "row": 2,
                "rating": "强推",
                "value": 5,
                "comments": [],
            }
        ]
        local_synced = make_review_entry(
            name="华尔街", rating="推荐", comment="不错的选修课"
        )
        local_only = make_review_entry(
            name="海洋安全", rating="一般", comment="中规中矩"
        )
        remote = [
            {
                **local_synced,
                "source": "community",
                "pending": False,
                "issueNumber": 7,
            }
        ]
        merged, remaining = merge_reviews(base, remote, [local_synced, local_only])
        self.assertEqual(len(merged), 3)
        self.assertEqual(len(remaining), 1)
        self.assertEqual(remaining[0]["id"], local_only["id"])

    def test_fetch_with_mirror_fallback_and_endpoint_submit(self):
        received_posts = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/fail":
                    self.send_response(503)
                    self.end_headers()
                elif self.path == "/ok":
                    body = json.dumps(
                        {
                            "version": 1,
                            "updatedAt": "2026-12-26T15:30:00Z",
                            "reviews": [
                                {
                                    "id": "rev-remote-1",
                                    "code": "CORE100101",
                                    "name": "制造与社会发展",
                                    "rating": "强推",
                                    "value": 5,
                                    "comment": "体验很好",
                                    "createdAt": "2026-12-26T15:00:00Z",
                                }
                            ],
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                data = json.loads(self.rfile.read(length).decode("utf-8"))
                received_posts.append(data)
                if self.path == "/submit-ok":
                    resp = json.dumps({"ok": True, "issueNumber": 18}).encode("utf-8")
                    self.send_response(200)
                else:
                    resp = json.dumps({"ok": False, "error": "限流保护"}).encode(
                        "utf-8"
                    )
                    self.send_response(429)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(resp)))
                self.end_headers()
                self.wfile.write(resp)

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        base = f"http://127.0.0.1:{server.server_port}"

        fetched = fetch_community_reviews(
            [f"{base}/fail", f"{base}/ok"], allow_any_host=True
        )
        self.assertEqual(len(fetched["reviews"]), 1)
        self.assertEqual(fetched["reviews"][0]["id"], "rev-remote-1")

        entry = make_review_entry(
            name="制造与社会发展", code="CORE100101", rating="推荐", comment="不错"
        )
        res = submit_to_endpoint(entry, f"{base}/submit-ok", allow_any_host=True)
        self.assertTrue(res["ok"])
        self.assertEqual(res["issueNumber"], 18)
        self.assertEqual(received_posts[-1]["name"], "制造与社会发展")

        with self.assertRaisesRegex(ValueError, "限流保护"):
            submit_to_endpoint(entry, f"{base}/submit-rate", allow_any_host=True)

    def test_tencent_csv_importer(self):
        import zipfile

        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "export.csv"
            target = Path(tmp) / "community-reviews.json"
            csv_path.write_text(
                "课程号,课程名称,授课教师,修读学期,推荐等级,详细评价,提交时间\n"
                "CORE100101,制造与社会发展,王老师,2026-2027学年 第二学期,强推,作业少给分高,2026-12-26\n"
                "CORE100101,制造与社会发展,王老师,2026-2027学年 第二学期,强推,作业少给分高,2026-12-26\n",
                encoding="utf-8-sig",
            )
            added, total = import_csv(csv_path, target)
            self.assertEqual((added, total), (1, 1))
            added2, total2 = import_csv(csv_path, target)
            self.assertEqual((added2, total2), (0, 1))

            # Tencent Doc Form exported .xlsx with numbered headers, sharedStrings, inlineStr, and Excel date serial.
            xlsx_path = Path(tmp) / "tencent_form.xlsx"
            shared_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" count="10" uniqueCount="10">'
                "<si><t>提交时间</t></si>"
                "<si><t>1.课程名称（必填）</t></si>"
                "<si><t>2.课程号（选填）</t></si>"
                "<si><t>3.授课教师</t></si>"
                "<si><t>4.修读学期</t></si>"
                "<si><t>5.推荐等级（必选）</t></si>"
                "<si><t>6.详细评价（考核方式/给分）</t></si>"
                "<si><t>电磁通史与技术前沿</t></si>"
                "<si><t>强推（5分）</t></si>"
                "<si><r><t>老师讲得很好，</t></r><r><t>期末小论文友好</t></r></si>"
                "</sst>"
            )
            sheet_xml = (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                "<sheetData>"
                '<row r="1">'
                '<c r="A1" t="s"><v>0</v></c>'
                '<c r="B1" t="s"><v>1</v></c>'
                '<c r="C1" t="s"><v>2</v></c>'
                '<c r="D1" t="s"><v>3</v></c>'
                '<c r="E1" t="s"><v>4</v></c>'
                '<c r="F1" t="s"><v>5</v></c>'
                '<c r="G1" t="s"><v>6</v></c>'
                "</row>"
                '<row r="2">'
                '<c r="A2"><v>46382.5</v></c>'
                '<c r="B2" t="s"><v>7</v></c>'
                '<c r="C2" t="inlineStr"><is><t>CORE100105</t></is></c>'
                '<c r="D2" t="inlineStr"><is><t>张老师</t></is></c>'
                '<c r="E2" t="inlineStr"><is><t>2026-2027学年 第二学期</t></is></c>'
                '<c r="F2" t="s"><v>8</v></c>'
                '<c r="G2" t="s"><v>9</v></c>'
                "</row>"
                "</sheetData>"
                "</worksheet>"
            )
            with zipfile.ZipFile(xlsx_path, "w") as zf:
                zf.writestr("xl/sharedStrings.xml", shared_xml)
                zf.writestr("xl/worksheets/sheet1.xml", sheet_xml)

            added3, total3 = import_file(xlsx_path, target)
            self.assertEqual((added3, total3), (1, 2))
            added4, total4 = import_file(xlsx_path, target)
            self.assertEqual((added4, total4), (0, 2))
            saved = json.loads(target.read_text("utf-8"))["reviews"]
            newest = saved[-1]
            self.assertEqual(newest["name"], "电磁通史与技术前沿")
            self.assertEqual(newest["code"], "CORE100105")
            self.assertEqual(newest["rating"], "强推")
            self.assertEqual(newest["value"], 5)
            self.assertEqual(newest["comment"], "老师讲得很好，期末小论文友好")
            self.assertEqual(newest["createdAt"], "2026-12-26")
