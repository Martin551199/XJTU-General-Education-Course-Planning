"""Illustrated, non-modal handbook. The examples use a disposable demonstration profile."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QCheckBox, QDialog, QHBoxLayout
from shiboken6 import isValid

from .model import ROOT
from .ui import ACCENT, MUTE, box, button, dialog, label, row, scroll
from .updater import APP_VERSION

# Keep topic order aligned with Window.go so help opens at the current screen.
TOPICS = [
    (
        "安排时段",
        "把没空的时间标出来",
        (
            "可先点左下角交大账号卡片导入课表。每周都忙就选「全学期」，只有部分周忙就选「前 8 周」「后 8 周」或「自选周次」。",
            "从第一节拖到最后一节，松开鼠标保存。留白表示可以排课，斜纹表示只有部分周没空。",
            "从已标满的格子开始拖动可取消标记。「清空所选周」只清除当前周次，误操作可按 Ctrl+Z。",
        ),
        "每周一上午都有课，前 8 周的周三第 3、4 节还有实验。先选全学期，拖选周一第 1 至 4 节。再选前 8 周，拖选周三第 3 至 4 节。切回全学期就能看到斜纹。",
    ),
    (
        "修读记录",
        "分开登记已修课和在修课",
        (
            "核对入学年份。点「更改培养方案」可查看默认要求，其他专业可按学院文件自定义。",
            "点「添加已修课」搜索课程名或课程号。往年课程查不到时用「手动录入」，填好学分、类别和模块。",
            "本学期已选上的课放在右栏。点击「添加在修课」，核对教学班编号、教师与时间。没有记录可以直接继续。",
        ),
        "上学期修完的「制造与社会发展」放在左栏，计入已修学分。本学期选上的「3D打印材料之光」放在右栏，先占用时段和名额，修完后再改为已修。移除记录只影响本机。",
    ),
    (
        "选课偏好",
        "算清还要选几门",
        (
            "选择本学期通识课的总门数，最多两门。下方会显示扣除在修课程后还能安排几个志愿。",
            "勾选评价筛选后，平均分低于 3 分的课程会被排除，没有评分的课程仍可参与规划。",
            "有些课程的实践时间尚未排定。只有能自行确认时间时，才勾选允许此类课程。核对待修必修课后点击「生成志愿方案」。",
        ),
        "已经选上 1 门，想再选 1 门，就把目标设为 2 门。若目标设为 1 门，在修课已经占满名额，系统不会再推荐新志愿。",
    ),
    (
        "志愿方案",
        "比较组合并导出一套方案",
        (
            "切换「均衡安排」「余量优先」「口碑优先」「补齐要求」比较组合。符合条件的课程不足时，显示的方向可能少于四种。",
            "点击「查看详情」核对考核、时间和评价。打开「预览课表」检查志愿与在修课的排布，具体周次以课程文字为准。",
            "选好后点击「导出当前方案」保存 TXT。在学校系统核实最新余量并手动提交，桌面应用不会代选。",
        ),
        "本学期已保留 1 门时，方案中只会新增 1 个志愿。不要把几套方案叠加提交。若完全没有方案，先检查忙时与在修课，再到课程库看被排除的原因。",
    ),
    (
        "课程库",
        "查教学班和排除原因",
        (
            "输入课程名、教师或编号，搭配类别、模块和状态筛选。选择「符合当前条件」可只看能参与规划的教学班。",
            "双击一行，或选中后点「课程详情与评价」，核对教师、剩余容量和上课安排。未纳入方案的原因也在这里。",
            "点「更新交大通识课列表」读取当前选课批次。「更新课程数据」可导入文件或下载公共快照。确认采集时间、校区和变更数量后再应用。",
        ),
        "搜索 CORE100103，对照同名课程的不同教学班。一个班满员时，另一个班仍可能有余量。快照只反映采集当时的情况，提交前请再核对。",
    ),
    (
        "培养方案",
        "按学院文件设置要求",
        (
            "先核对专业预设和入学年份。点击「查看要求原图」可对照预设依据。若要求不同，点击「自定义培养方案」。",
            "填写总学分、核心和选修学分。模块覆盖数和每模块门数上限填 0 表示不限。添加类别时指定适用课程和匹配条件。",
            "添加必修课时优先填写课程号，最后点击「应用培养方案」。修改后会重新计算学分进度和推荐结果。",
        ),
        "学院要求覆盖至少 3 个模块，每个模块最多 2 门，就分别填 3 和 2。若一门课不能同时计入多个类别，选「仅计入首个匹配类别」，并按认定顺序录入。",
    ),
    (
        "学分进度",
        "核对毕业要求和剩余缺口",
        (
            "每行左边是要求，右边是当前值和目标值。这里仅统计已修完的课程，不预先计入在修课或推荐志愿。",
            "依次核对总学分、核心与选修学分、模块和必修课。总量达标后，仍要检查每个分项。",
            "发现漏记时，点「编辑修读记录」补录。目标值有误则点「查看要求」核对培养方案。",
        ),
        "默认要求为 12 个通识学分。已修一门 2 学分核心课、另有一门在修时，当前只记 2 学分。要安排剩余课程，可在志愿方案中优先看「补齐要求」。",
    ),
    (
        "账号与同步",
        "从交大教务系统同步课程",
        (
            "先在修读记录核对入学年份。点击左下角交大账号卡片打开「交大账号与同步」，选择「登录交大账号并同步」或「保存登录账号」。完成交大验证并切换至学生身份后等待同步。",
            "核对课表、必修、已选与曾选通识。「已修学分」汇总全部有效通过的课程，左侧进度只统计通识。教务未标记为必修的课程也会占用课表时段。",
            "点击「更新个人信息」重新读取。点「更新交大通识课列表」打开选课系统，选目标学期兴庆校区，核对学期与变化后确认。退出登录会保留本机记录，清除同步记录会保留手动录入。",
        ),
        "周一第 1、2 节已有高等数学，第一步会自动显示「课表」。已选通识会进入在修栏。若教学班显示待核对，更新课程库后仍未匹配，可在修读记录添加对应班次。",
    ),
]


class Guide(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("使用指南 · 西交通识选课规划")
        area = window.screen().availableGeometry()
        self.resize(min(920, area.width() - 50), min(690, area.height() - 70))
        self.setMinimumSize(740, 510)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        rail, nav = box(gap=5, pad=(16, 21, 16, 18), kind="rail")
        rail.setFixedWidth(173)
        layout.addWidget(rail)
        nav.addWidget(label("使用指南", 22, bold=True))
        nav.addSpacing(12)
        self.links = []
        for i, (name, *_) in enumerate(TOPICS):
            b = button(f"{i + 1:02}    {name}", lambda i=i: self.show_topic(i), "nav")
            b.setCheckable(True)
            nav.addWidget(b)
            self.links.append(b)
        nav.addStretch()
        nav.addWidget(label(f"当前版本  v{APP_VERSION}", 12, MUTE))
        self.check_update = button("检查更新", self.run_update_check, "link")
        nav.addWidget(self.check_update)
        self.replay_tour = button("重看操作指引", self.start_tour, "link")
        nav.addWidget(self.replay_tour)
        nav.addSpacing(4)
        self.tutorial = QCheckBox("显示顶部引导")
        self.tutorial.clicked.connect(window.set_tutorial)
        nav.addWidget(self.tutorial)
        area, body = box(gap=13, pad=(24, 20, 24, 18))
        layout.addWidget(area, 1)
        self.title = label("", 22, bold=True)
        self.page = label("", 15, ACCENT, True)
        body.addWidget(row(self.title, None, self.page))
        body.addWidget(box(kind="rule")[0])
        self.reader = scroll(box()[0])
        self.reader.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        body.addWidget(self.reader, 1)
        self.prev = button("上一节", lambda: self.show_topic(self.index - 1))
        self.next = button("下一节", lambda: self.show_topic(self.index + 1))
        body.addWidget(
            row(self.prev, self.next, None, button("关闭指南", self.close, "primary"))
        )
        self.show_topic(window.page)

    def show_topic(self, index):
        self.index = index
        self.tutorial.setChecked(self.parent().s["tutorial"])
        for j, b in enumerate(self.links):
            b.setChecked(index == j)
        self.prev.setEnabled(index > 0)
        self.next.setEnabled(index + 1 < len(TOPICS))
        name, heading, steps, example = TOPICS[index]
        self.title.setText(heading)
        self.page.setText(f"{index + 1:02}  /  {len(TOPICS):02}")
        content, section = box(gap=11, pad=(0, 0, 10, 0))
        for n, text in enumerate(steps, 1):
            num = label(f"{n:02}", 14, ACCENT, True)
            num.setAlignment(Qt.AlignTop | Qt.AlignLeft)
            section.addWidget(row(num, (label(text, 14, wrap=True), 1), gap=12))
        demo, case = box(gap=6, pad=13, kind="quiet")
        case.addWidget(label("操作示例", 14, bold=True))
        case.addWidget(label(example, 14, wrap=True))
        section.addWidget(demo)
        self.image = QPixmap(str(ROOT / f"desktop/examples/{index + 1}.png"))
        section.addWidget(
            row(
                label(f"{name}   /   示例数据", 13, MUTE),
                None,
                button("放大查看", self.zoom, "link", "search"),
            )
        )
        self.figure = label("")
        self.figure.setAccessibleName(heading + "示例截图")
        self.figure.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        section.addWidget(self.figure)
        section.addStretch()
        self.reader.setWidget(content)
        self.reader.verticalScrollBar().setValue(0)
        self.fit()

    def fit(self):
        if self.image.isNull():
            self.figure.setText("示例图未加载，请检查应用文件是否完整。")
            return
        width = max(260, self.reader.viewport().width() - 22)
        self.figure.setPixmap(self.scaled(width))

    def scaled(self, width):
        ratio = self.devicePixelRatioF()
        pix = self.image.scaledToWidth(round(width * ratio), Qt.SmoothTransformation)
        pix.setDevicePixelRatio(ratio)
        return pix

    def showEvent(self, event):
        super().showEvent(event)
        self.fit()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if hasattr(self, "image"):
            self.fit()

    def run_update_check(self):
        win = self.parent()
        self.check_update.setEnabled(False)
        self.check_update.setText("正在检查…")

        def done():
            if isValid(self.check_update):
                self.check_update.setEnabled(True)
                self.check_update.setText("检查更新")

        win.check_updates(manual=True, parent=self, on_done=done)

    def start_tour(self):
        win = self.parent()
        self.close()
        win.raise_()
        win.activateWindow()
        win.start_tour(force=True)

    def zoom(self):
        title = TOPICS[self.index][0] + " · 示例数据"
        area = self.screen().availableGeometry()
        d, l = dialog(
            self, title, min(1010, area.width() - 50), min(720, area.height() - 70)
        )
        image = label("")
        image.setPixmap(self.scaled(d.width() - 58))
        image.setAlignment(Qt.AlignLeft | Qt.AlignTop)
        l.addWidget(scroll(image), 1)
        l.addWidget(row(None, button("关闭", d.accept)))
        d.exec()
