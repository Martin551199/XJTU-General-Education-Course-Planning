# 桌面端 UI 设计系统与交互动效维护指南

本文档记录 `desktop/design/` 与 `desktop/ui.py` 的设计架构、令牌规范、动效约束与生命周期规则，供后续桌面端迭代维护参考。

## 1. 技术选型与许可说明

- **实现方案** 使用项目现有的 `PySide6-Essentials` 和 Qt Widgets 实现 Fluent 2 风格界面与交互动效，无需额外的 UI 框架。打包配置保留 Fusion 样式所用的光栅绘制路径、PNG 和 SVG 支持。引入 Qt Quick、OpenGL 或新图片格式前，请核对 `desktop/build.py` 的插件清单。
- **图标资源**：所有界面图标均位于 `desktop/design/icons.py`（自绘极简几何 SVG 路径字符串）与 `desktop/*.svg`（`drop.svg`、`up.svg`、`drop-dark.svg`、`up-dark.svg`、`check.svg`、`logo.svg`），无外部字体或第三方图标库依赖，随 PyInstaller `desktop/*.svg` 规则自动打包。

## 2. 模块结构

| 模块 | 职责 |
|---|---|
| `desktop/design/tokens.py` | 集中定义 `Palette`、`SchedulePalette`、`LIGHT_PALETTE`、`DARK_PALETTE`、`SPACING`、`RADII`、`MOTION` 及主题/动效模式枚举 |
| `desktop/design/icons.py` | DPR 感知缓存的几何 SVG 图标与侧栏步骤徽章绘制（`icon`、`svg`、`step_badge_icon`、`clear_icon_cache`） |
| `desktop/design/theme.py` | `ThemeManager`（`THEME`）、带缓存的动态 Fluent 2 QSS 生成器 `build_stylesheet(p)`、系统深浅色/减弱动效探测及安全降级的 Windows 11 DWM 圆角与标题栏暗色适配（`apply_window_dwm`） |
| `desktop/design/motion.py` | `MotionController`（`MOTION_CTRL`），支持 `standard` / `reduced` / `off` 三档动效、代数防抖取消、`shiboken6.isValid()` 守卫与 `destroyed` 自动清理 |
| `desktop/design/components.py` | `AnimatedProgressBar`、`ProgressRing`、`NavIndicator`、`ToastItem`、`ToastHost` |
| `desktop/design/transitions.py` | `TransitionHost`：立即挂载真实新页面，仅对跨页切换的旧页快照做轻量不拦截鼠标的淡出/微移 |
| `desktop/ui.py` | 对业务页稳定的工厂门面，提供 `palette()` 与 `retheme_tree(root)` 实现不丢失输入草稿的原地双主题切换 |

## 3. 设计令牌与主题规范

- **品牌色** 使用交大红 `#D52318`，暗色模式为 `#E8453C`。主要用于主操作按钮、激活态指示条、重要学分缺口与警示。
- **语义角色**：通过 `ui.label(text, size, color)` 传入 `INK` / `MUTE` / `ACCENT` 或 `LIGHT_PALETTE` / `DARK_PALETTE` 语义色时，控件会自动记录 `_ui_role` 属性，调用 `retheme_tree(root)` 时自动映射至目标主题对应颜色，无需重建页面即可保留表单草稿与滚动位置。
- **持久化**：用户偏好以向后兼容的方式写入 `%LOCALAPPDATA%\XJTUCoursePlanner\profile.json` 的 `theme`（`"light" | "dark" | "system"`）和 `motion`（`"standard" | "reduced" | "off"`）字段；旧版档案缺失字段或非法值时安全回落为 `"light"` 与 `"standard"`。

## 4. 动效与页面生命周期规则

1. **非阻塞与可中断**：所有过渡均不得阻塞按钮点击或表单输入；连续触发同类动画时由 `MotionController` 立即停止旧动画并从当前视觉值平滑重定向。
2. **跨页与同页分离**　`TransitionHost.set_page(..., animate=...)` 仅在真实跨页切换时播放退出快照过渡（`page_leave_ms = 130 ms`，偏移 `8 px`），同页刷新或后台任务回填一律 `animate=False`。
3. **逻辑值即时生效**：`AnimatedProgressBar.value()` 与 `ProgressRing` 底层目标值在调用时立即更新，仅视觉绘制值做平滑插值，确保业务判断、导出与自动化测试不受动画延迟影响。
4. **防悬空对象异常**：凡在异步回调、主题切换或定时器中访问可能因切页销毁的控件（如 `Window.grid`、`Window.manual`），必须先校验 `shiboken6.isValid(widget)`。
5. **零空闲开销**：所有不确定进度条（`range=(0, 0)`）在控件隐藏或恢复确定区间时立即停止内部定时器；动画结束后 `MOTION_CTRL.active_count()` 归零。
