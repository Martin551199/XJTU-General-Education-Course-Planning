"""Design tokens for the native Fluent 2 / Windows 11 desktop UI."""

from __future__ import annotations

from dataclasses import dataclass

FONT_FAMILY_CSS = (
    '"Segoe UI Variable Text", "Segoe UI", "Microsoft YaHei UI", "Microsoft YaHei"'
)
FONT_UI = "Microsoft YaHei UI"
FONT_NUM = "Segoe UI Variable Display"


@dataclass(frozen=True)
class Spacing:
    xs: int = 4
    sm: int = 8
    md: int = 12
    lg: int = 16
    xl: int = 20
    xxl: int = 24
    xxxl: int = 32


@dataclass(frozen=True)
class Radii:
    sm: int = 4
    control: int = 6
    card: int = 8
    panel: int = 10
    dialog: int = 12


@dataclass(frozen=True)
class MotionTokens:
    press_ms: int = 90
    hover_ms: int = 120
    indicator_ms: int = 180
    tab_ms: int = 170
    page_enter_ms: int = 200
    page_leave_ms: int = 130
    overlay_ms: int = 170
    expand_ms: int = 210
    dialog_enter_ms: int = 190
    progress_ms: int = 380
    spotlight_ms: int = 240
    grid_feedback_ms: int = 110
    page_offset_px: int = 8


@dataclass(frozen=True)
class SchedulePalette:
    header_text: str
    weekend_header: str
    period_band_bg: str
    period_band_text: str
    empty_weekday: str
    empty_weekend: str
    empty_border: str
    hover_ring: str
    busy_bg: str
    busy_fg: str
    busy_stripe: str
    conflict_bg: str
    conflict_fg: str
    preview_bg: str
    preview_fg: str
    # (bg, fg, accent_bar)
    general: tuple[str, str, str]
    required: tuple[str, str, str]
    other: tuple[str, str, str]
    # (bg, fg, accent_bar, fine_stripe)
    partial_general: tuple[str, str, str, str]
    partial_required: tuple[str, str, str, str]
    partial_other: tuple[str, str, str, str]


@dataclass(frozen=True)
class Palette:
    name: str
    is_dark: bool
    # Brand accent (XJTU Red)
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_subtle: str
    accent_subtle_hover: str
    accent_border: str
    accent_text_on: str
    # Surfaces
    background: str
    rail: str
    surface: str
    surface_secondary: str
    surface_card: str
    surface_hover: str
    surface_pressed: str
    surface_selected: str
    # Text
    text_primary: str
    text_secondary: str
    text_tertiary: str
    text_disabled: str
    # Borders & dividers
    border: str
    border_subtle: str
    border_strong: str
    divider: str
    rule: str
    # Interactive controls
    control_bg: str
    control_hover: str
    control_pressed: str
    control_border: str
    control_disabled_bg: str
    strong_bg: str
    strong_hover: str
    strong_pressed: str
    strong_fg: str
    # Semantic statuses
    success: str
    success_bg: str
    success_border: str
    warning: str
    warning_bg: str
    warning_border: str
    error: str
    error_bg: str
    error_border: str
    info: str
    info_bg: str
    info_border: str
    # Table / Progress / Tooltip / Scrollbar
    table_alt: str
    table_header_bg: str
    table_header_fg: str
    table_selected_bg: str
    progress_track: str
    tooltip_bg: str
    tooltip_fg: str
    tooltip_border: str
    scrollbar: str
    scrollbar_hover: str
    # Spotlight tour
    tour_mask_alpha: int
    tour_bg: str
    tour_border: str
    tour_title: str
    tour_desc: str
    tour_count: str
    tour_ring: str
    # Schedule grid
    schedule: SchedulePalette


LIGHT_PALETTE = Palette(
    name="light",
    is_dark=False,
    accent="#D52318",
    accent_hover="#BC1E15",
    accent_pressed="#A11710",
    accent_subtle="#FDF1F0",
    accent_subtle_hover="#FAE2E0",
    accent_border="#F0C2BE",
    accent_text_on="#FFFFFF",
    background="#F5F6F8",
    rail="#F2F3F6",
    surface="#FFFFFF",
    surface_secondary="#F8F9FB",
    surface_card="#FFFFFF",
    surface_hover="#EFF1F5",
    surface_pressed="#E4E7EE",
    surface_selected="#EAECEF",
    text_primary="#1F2329",
    text_secondary="#575F6B",
    text_tertiary="#6D7582",
    text_disabled="#98A0AC",
    border="#DFE3E9",
    border_subtle="#EAEDF2",
    border_strong="#C7CDD6",
    divider="#E4E7EC",
    rule="#2A2F38",
    control_bg="#FFFFFF",
    control_hover="#F3F5F8",
    control_pressed="#E8EBF0",
    control_border="#D5DAE2",
    control_disabled_bg="#F2F4F7",
    strong_bg="#1F2329",
    strong_hover="#323842",
    strong_pressed="#14171C",
    strong_fg="#FFFFFF",
    success="#1E7E54",
    success_bg="#EBF7F1",
    success_border="#B7DFCC",
    warning="#9A5B13",
    warning_bg="#FDF5E6",
    warning_border="#ECD2A3",
    error="#C42B1C",
    error_bg="#FDECEC",
    error_border="#F1C0BC",
    info="#1565A8",
    info_bg="#EBF4FC",
    info_border="#BBD7F0",
    table_alt="#FAFBFD",
    table_header_bg="#F3F5F8",
    table_header_fg="#3C434E",
    table_selected_bg="#FCECEB",
    progress_track="#E6E9EF",
    tooltip_bg="#1F2329",
    tooltip_fg="#FFFFFF",
    tooltip_border="#343A45",
    scrollbar="#C4CAD4",
    scrollbar_hover="#9BA3B0",
    tour_mask_alpha=136,
    tour_bg="#1E2128",
    tour_border="#363C47",
    tour_title="#FFFFFF",
    tour_desc="#D6DBE3",
    tour_count="#9AA3B2",
    tour_ring="#FFFFFF",
    schedule=SchedulePalette(
        header_text="#1F2329",
        weekend_header="#6D7582",
        period_band_bg="#ECEFF4",
        period_band_text="#3A414C",
        empty_weekday="#F5F6F9",
        empty_weekend="#ECEEF2",
        empty_border="#E5E8EE",
        hover_ring="#D52318",
        busy_bg="#FCE4E2",
        busy_fg="#AE1B12",
        busy_stripe="#F1BDBA",
        conflict_bg="#B81D13",
        conflict_fg="#FFFFFF",
        preview_bg="#1F2329",
        preview_fg="#FFFFFF",
        general=("#D3E6F8", "#0C3B66", "#1565A8"),
        required=("#DCE0E6", "#1C2026", "#464E59"),
        other=("#E8EBF0", "#3D4450", "#8D96A5"),
        partial_general=("#E9F3FC", "#144875", "#5693C9", "#BDD8F1"),
        partial_required=("#EBEEF2", "#2C323B", "#737C8A", "#C4CAD4"),
        partial_other=("#F1F3F6", "#4A525F", "#A6AEBC", "#D4D9E1"),
    ),
)

DARK_PALETTE = Palette(
    name="dark",
    is_dark=True,
    accent="#E8453C",
    accent_hover="#F25B52",
    accent_pressed="#CF3229",
    accent_subtle="#362022",
    accent_subtle_hover="#44272A",
    accent_border="#6E3538",
    accent_text_on="#FFFFFF",
    background="#17191E",
    rail="#1D2026",
    surface="#22252D",
    surface_secondary="#292D36",
    surface_card="#252932",
    surface_hover="#313643",
    surface_pressed="#3B4150",
    surface_selected="#303542",
    text_primary="#F2F4F8",
    text_secondary="#ABB3C2",
    text_tertiary="#8A93A4",
    text_disabled="#626A79",
    border="#343A47",
    border_subtle="#2C313C",
    border_strong="#4A5263",
    divider="#303642",
    rule="#4E5668",
    control_bg="#2A2E38",
    control_hover="#343A47",
    control_pressed="#3E4555",
    control_border="#3E4554",
    control_disabled_bg="#22262E",
    strong_bg="#F0F3F8",
    strong_hover="#DCE2EC",
    strong_pressed="#C5CEDB",
    strong_fg="#17191E",
    success="#42BA85",
    success_bg="#1B3028",
    success_border="#2B5645",
    warning="#E6A647",
    warning_bg="#33291B",
    warning_border="#5E492A",
    error="#F06860",
    error_bg="#392021",
    error_border="#6C3437",
    info="#5EA8EC",
    info_bg="#1C2C3E",
    info_border="#2E4E70",
    table_alt="#262A33",
    table_header_bg="#2A2F3A",
    table_header_fg="#C6CDD9",
    table_selected_bg="#3C2528",
    progress_track="#323845",
    tooltip_bg="#2B303B",
    tooltip_fg="#F2F4F8",
    tooltip_border="#495163",
    scrollbar="#4C5466",
    scrollbar_hover="#667085",
    tour_mask_alpha=172,
    tour_bg="#242832",
    tour_border="#42495A",
    tour_title="#FFFFFF",
    tour_desc="#D0D6E2",
    tour_count="#949EAE",
    tour_ring="#F2F4F8",
    schedule=SchedulePalette(
        header_text="#F2F4F8",
        weekend_header="#8A93A4",
        period_band_bg="#242831",
        period_band_text="#C4CBD8",
        empty_weekday="#20242C",
        empty_weekend="#1B1E25",
        empty_border="#2A2F3A",
        hover_ring="#F05850",
        busy_bg="#422224",
        busy_fg="#FF9E98",
        busy_stripe="#663236",
        conflict_bg="#C92A22",
        conflict_fg="#FFFFFF",
        preview_bg="#F2F4F8",
        preview_fg="#17191E",
        general=("#1F3750", "#CBE4FC", "#4FA0E8"),
        required=("#333946", "#EEF1F6", "#8B95A8"),
        other=("#2A2F3A", "#C4CBD8", "#616A7B"),
        partial_general=("#1B2D40", "#9FC8F0", "#3B78B0", "#2A4A6B"),
        partial_required=("#282D38", "#CED4DF", "#687182", "#3D4454"),
        partial_other=("#242832", "#A5AEBE", "#525A6A", "#353B48"),
    ),
)

SPACING = Spacing()
RADII = Radii()
MOTION = MotionTokens()

THEME_MODES = ("light", "dark", "system")
THEME_LABELS = {"light": "浅色", "dark": "深色", "system": "跟随系统"}
MOTION_MODES = ("standard", "reduced", "off")
MOTION_LABELS = {"standard": "标准", "reduced": "精简", "off": "关闭"}
