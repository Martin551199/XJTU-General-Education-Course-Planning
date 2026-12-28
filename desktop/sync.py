"""Snapshot management for the native client. Local sync never publishes."""

import json
import re
import urllib.error
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QFileDialog, QMessageBox

from companion import desktop_sync

from .model import LIMIT, download, dump, merge, stamp, write_file
from .personal import scope_term, term_full_label
from .ui import button, dialog, muted, row


def load_details(model):
    details = {}
    cache_path = model.folder / "details.json"
    try:
        saved = json.loads(cache_path.read_bytes()) if cache_path.exists() else {}
        if isinstance(saved, dict):
            for code, entry in saved.items():
                if (
                    isinstance(code, str)
                    and re.fullmatch(r"[A-Z]+\d+", code)
                    and isinstance(entry, dict)
                    and (entry.get("department") or entry.get("detailText"))
                ):
                    details[code] = {
                        "department": str(entry.get("department", ""))[:200],
                        "exam": str(entry.get("exam", ""))[:200],
                        "detailText": str(entry.get("detailText", ""))[:60000],
                    }
    except (OSError, ValueError, TypeError):
        pass
    for c in (*model.bundled["courses"], *model.courses):
        code = c.get("code", "")
        if re.fullmatch(r"[A-Z]+\d+", code) and (
            c.get("department") or c.get("detailText")
        ):
            details[code] = {
                "department": str(c.get("department", ""))[:200],
                "exam": str(c.get("exam", ""))[:200],
                "detailText": str(c.get("detailText", ""))[:60000],
            }
    return details


def save_details(model, courses):
    try:
        details = load_details(model)
        changed = False
        for c in courses:
            code = c.get("code", "")
            if re.fullmatch(r"[A-Z]+\d+", code) and (
                c.get("department") or c.get("detailText")
            ):
                entry = {
                    "department": str(c.get("department", ""))[:200],
                    "exam": str(c.get("exam", ""))[:200],
                    "detailText": str(c.get("detailText", ""))[:60000],
                }
                if details.get(code) != entry:
                    details[code] = entry
                    changed = True
        if changed:
            write_file(model.folder / "details.json", dump(details))
    except (OSError, ValueError, TypeError):
        pass


def create_school_job(win):
    initial_msg = (
        "正在同一登录窗口打开选课系统…"
        if win.session.online
        else (
            "正在使用本地登录态自动同步通识课列表…"
            if win.model.auth.has_session() or win.model.auth.has_credentials()
            else "正在启动独立的 Edge 窗口…"
        )
    )
    return {
        "state": "opening",
        "message": initial_msg,
        "cancelled": False,
        "skip_details": False,
        "details": load_details(win.model),
    }


def school(win, apply):
    d, l = dialog(win, "从交大同步到本机", 510, 210)
    job = create_school_job(win)
    status = muted(job["message"])
    l.addWidget(status)

    def skip_details():
        skip.setEnabled(False)
        status.setText("正在跳过剩余详情，准备应用完整课程列表…")
        desktop_sync.update(job, skip_details=True)

    skip = button("跳过详情", skip_details)
    skip.hide()
    l.addWidget(row(skip, None, button("取消同步", d.reject)))

    try:
        worker = win.session.submit_catalog(job)
    except OSError as exc:
        d.deleteLater()
        win.warn(exc)
        return

    def check():
        with desktop_sync.LOCK:
            if not job.get("skip_details"):
                status.setText(job["message"])
            if job["state"] == "details" and not skip.isVisible():
                skip.show()
            if job.get("finished") or not worker.is_alive():
                d.accept()

    timer = QTimer(d)
    timer.timeout.connect(check)
    timer.start(200)
    accepted = d.exec()
    timer.stop()
    if not accepted:
        desktop_sync.update(job, cancelled=True)
    elif job["state"] == "done":
        apply(lambda: job["payload"], official=True)
    else:
        win.warn(job["message"])


def apply_merged(win, result, *, official=False, target_page=4):
    m = win.model
    diff = result["diff"]
    meta = result["next"]["meta"]
    old_term = m.term
    new_term = scope_term(meta["scope"])
    term_changed = new_term != old_term
    if result["missing"]:
        fields = "、".join(result["missing"])
        question = (
            f"学校返回「{result['received']}」\n未能识别{fields}。\n\n"
            f"请核对学校页面，确认实际范围为「{meta['scope']}」吗？\n"
            "不确定请选 No，保留原课程库。"
        )
        if (
            QMessageBox.question(
                win,
                "核对选课范围",
                question,
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            != QMessageBox.Yes
        ):
            if target_page is not None:
                win.go(target_page)
            return False
    lines = [
        meta["scope"],
        f"{stamp(meta['capturedAt'])}  ·  {meta['classes']} 个教学班",
        f"新增 {diff['added']}，移除 {diff['removed']}，变化 {diff['changed']}。",
    ]
    if term_changed:
        lines.append(
            f"\n规划学期将从「{term_full_label(old_term)}」切换为「{term_full_label(new_term)}」。"
        )
        if win.s["school"] and win.s["school"].get("term") != new_term:
            lines.append(
                "已同步的旧学期个人课表将暂停避让，更新后请在「交大账号与同步」刷新个人信息。"
            )
    lines.append("\n应用到本机？")
    summary = "\n".join(lines)
    if (
        QMessageBox.question(
            win,
            "确认更新",
            summary,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        != QMessageBox.Yes
    ):
        if target_page is not None:
            win.go(target_page)
        return False
    try:
        write_file(m.cache, dump(result["clean"]))
        save_details(m, result["clean"]["courses"])
        m.save_archive(result["next"]["courses"], new_term)
        m.install(result["next"])
        win.refresh_scope()
        win.save()
        win.mark_catalog_synced(meta if official else None, diff)
        notices = []
        if any(k not in m.by_id for k in win.s["retained"]):
            notices.append("部分在修课已不在课程库，请到修读记录核对。")
        if m.academic.term_mismatch:
            notices.append(
                f"已同步的个人课表属于 {term_full_label(m.academic.term)}，"
                f"与新学期（{term_full_label(m.term)}）不一致，已暂停按旧课表避让。"
                "请点击左下角账号卡片打开「交大账号与同步」更新个人信息。"
            )
        if notices:
            win.warn("\n".join(notices))
    except OSError as exc:
        win.warn(exc)
        if target_page is not None:
            win.go(target_page)
        return False
    if target_page is not None:
        win.go(target_page)
    return True


def manage(win, direct=False):
    m = win.model

    def apply(fetch, *, official=False):
        win.saved.setText("正在读取并校验课程数据…")

        def load():
            try:
                return merge(fetch(), m.bundled, m.data, official=official)
            except (OSError, urllib.error.URLError, json.JSONDecodeError) as exc:
                raise ValueError(
                    "读取失败，已保留原课程。请检查网络或课程文件。"
                ) from exc

        win.run(load, lambda result: apply_merged(win, result, official=official))

    if direct:
        school(win, apply)
        return
    d, l = dialog(win, "更新课程数据", 580, 395)
    l.addWidget(
        muted(
            m.data["meta"]["scope"]
            + "\n当前采集时间  "
            + stamp(m.data["meta"]["capturedAt"])
        )
    )

    def choose():
        filename, _ = QFileDialog.getOpenFileName(
            d, "选择同步助手导出的课程文件", "", "课程文件 (*.json)"
        )
        if filename:

            def read():
                path = Path(filename)
                if path.stat().st_size > LIMIT:
                    raise ValueError("课程文件过大")
                return json.loads(path.read_bytes())

            d.accept()
            apply(read)

    def export():
        name, _ = QFileDialog.getSaveFileName(
            d, "保存课程快照", "交大通识课程.json", "课程文件 (*.json)"
        )
        if name:
            try:
                write_file(name, dump(json.loads(m.cache.read_bytes())))
            except (ValueError, OSError) as e:
                win.warn(e)

    def reset():
        if (
            QMessageBox.question(
                d, "恢复内置课程", "将移除本地同步快照，保留个人修读记录。继续？"
            )
            == QMessageBox.Yes
        ):
            try:
                m.cache.unlink(missing_ok=True)
                m.install(m.bundled)
                win.mark_catalog_synced()
                win.refresh_scope()
                d.accept()
                win.save()
                win.go(4)
            except OSError as exc:
                win.warn(exc)

    def official():
        d.accept()
        school(win, apply)

    def public():
        d.accept()
        apply(download)

    l.addWidget(button("下载公共课程快照", public, "primary"))
    l.addWidget(
        muted(
            "公共快照由维护者定期更新。需要最新余量时，可在独立 Edge 窗口完成学校验证，仅更新本机。"
        )
    )
    l.addWidget(button("从交大同步到本机", official))
    backup = button("导出同步快照", export)
    restore = button("恢复内置快照", reset)
    backup.setEnabled(bool(m.data["meta"].get("synced")))
    restore.setEnabled(m.cache.exists())
    l.addWidget(row(button("导入课程文件", choose), backup, restore, None))
    l.addWidget(row(None, button("关闭", d.reject)))
    d.exec()
