from __future__ import annotations

import ctypes
from pathlib import Path

import ttkbootstrap as tb
from ttkbootstrap.style.theme import Theme

# Single source of truth for the app's look. Edit these hex values to experiment with a
# different palette - every widget style below derives from them, nothing else needs to change.
# Light vs. dark mode is picked automatically from BACKGROUND's luminance, so swapping a dark
# palette for a light one (or back) just works without touching anything else here.
BACKGROUND = "#DEDED1"  # page background - the lightest of the three given tones
SURFACE = "#C5C7BC"  # elevated panels/cards (chat transcript, confirm dialog)
FIELD = BACKGROUND  # editable input fields - only 3 tones given, so fields reuse the
# lightest one to read as a "cut-out" that's brighter than the surface card around it
ACCENT = "#B6AE9F"  # buttons, the active toggle, highlights - the darkest/most saturated of
# the three, used sparingly so it still stands out against the lighter surface/background

# None of the three given colors are dark enough to read as text on the tones above, so these
# two are designer-added for legibility rather than part of the given palette - tweak freely.
TEXT_PRIMARY = "#2E2E28"  # main text
TEXT_SECONDARY = "#6B6B5F"  # muted/supporting text

# Also not part of the given palette - only used to make error lines in the transcript
# visually distinct from normal messages.
ERROR_TEXT = "#A8453A"

# Drop a .ico (Windows titlebar/taskbar) or .png file here and it's picked up automatically.
ICON_PATH = Path(__file__).parent / "assets" / "icon.ico"


def _luminance(hex_color: str) -> float:
    r, g, b = (int(hex_color.lstrip("#")[i : i + 2], 16) for i in (0, 2, 4))
    return (0.299 * r + 0.587 * g + 0.114 * b) / 255


def _contrast_for(hex_color: str) -> str:
    """A safe dark/light neutral for text painted on top of `hex_color`, independent of
    whether TEXT_PRIMARY/BACKGROUND happen to be dark or light in the current palette."""
    return "#1A1A1A" if _luminance(hex_color) >= 0.5 else "#FAFAFA"


def sync_titlebar(root: tb.Window) -> None:
    """Match the native Windows titlebar to the palette's light/dark mode so it doesn't clash
    with the themed window body (e.g. a black titlebar over a light-colored app). Best-effort:
    silently does nothing on non-Windows or older Windows builds that lack this DWM attribute."""
    try:
        root.update_idletasks()
        dark = _luminance(BACKGROUND) < 0.5
        value = ctypes.c_int(1 if dark else 0)
        DWMWA_USE_IMMERSIVE_DARK_MODE = 20
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.windll.user32.GetParent(root.winfo_id()),
            DWMWA_USE_IMMERSIVE_DARK_MODE,
            ctypes.byref(value),
            ctypes.sizeof(value),
        )
    except (AttributeError, OSError):
        pass


def apply_theme(root: tb.Window) -> None:
    mode = "light" if _luminance(BACKGROUND) >= 0.5 else "dark"
    Theme(
        name="brand",
        primary=ACCENT,
        success=ACCENT,
        info=ACCENT,
        warning=ACCENT,
        danger=ERROR_TEXT,
        secondary=TEXT_SECONDARY,
        **{mode: dict(background=BACKGROUND, foreground=TEXT_PRIMARY)},
    ).register()

    style = root.style
    style.theme_use(f"brand-{mode}")

    root.configure(background=BACKGROUND)

    style.configure("TFrame", background=BACKGROUND)
    style.configure("Surface.TFrame", background=SURFACE)

    style.configure("TLabel", background=BACKGROUND, foreground=TEXT_PRIMARY)
    style.configure("Surface.TLabel", background=SURFACE, foreground=TEXT_PRIMARY)
    style.configure("Muted.TLabel", background=BACKGROUND, foreground=TEXT_SECONDARY)
    style.configure("Muted.Surface.TLabel", background=SURFACE, foreground=TEXT_SECONDARY)

    style.configure("TCheckbutton", background=BACKGROUND, foreground=TEXT_PRIMARY)

    style.configure(
        "TEntry",
        fieldbackground=FIELD,
        foreground=TEXT_PRIMARY,
        insertcolor=TEXT_PRIMARY,
        bordercolor=TEXT_SECONDARY,
    )

    style.configure(
        "TScrollbar",
        background=SURFACE,
        troughcolor=BACKGROUND,
        bordercolor=TEXT_SECONDARY,
        arrowcolor=TEXT_SECONDARY,
    )

    # ScrolledText (the transcript panel and the confirm-dialog note editor) draws its own
    # 1px border via this style, including a focus ring - flatten both away.
    style.configure("Highlight.TFrame", borderwidth=0, bordercolor=SURFACE, background=SURFACE)
    style.map(
        "Highlight.TFrame",
        bordercolor=[("focus", SURFACE)],
        lightcolor=[("focus", SURFACE)],
        darkcolor=[("focus", SURFACE)],
    )

    accent_text = _contrast_for(ACCENT)
    style.configure(
        "Accent.TButton",
        background=ACCENT,
        foreground=accent_text,
        bordercolor=ACCENT,
        focusthickness=0,
        padding=(14, 8),
        font=("Segoe UI", 10, "bold"),
    )
    style.map("Accent.TButton", background=[("active", ACCENT), ("pressed", ACCENT)])

    style.configure(
        "Outline.TButton",
        background=SURFACE,
        foreground=TEXT_PRIMARY,
        bordercolor=TEXT_SECONDARY,
        padding=(14, 8),
    )
    style.map("Outline.TButton", background=[("active", SURFACE), ("pressed", SURFACE)])
