from __future__ import annotations

import threading
import tkinter as tk
from typing import Callable, TypeVar

import theme

T = TypeVar("T")

SPINNER_FRAMES = ["⏳", "⌛"]
CAPTIONS = [
    "Waking up the model...",
    "Warming up the GPU...",
    "Summoning the tokens...",
    "Convincing the weights to cooperate...",
    "Loading a suspiciously large brain...",
    "Reticulating splines...",
    "Bribing the tensor cores...",
    "Un-napping the model...",
]

FRAME_MS = 400
CAPTIONS_EVERY_N_FRAMES = 5


def run_with_splash(master: tk.Misc, task: Callable[[], T], title: str = "Food Logger") -> tuple[T | None, Exception | None]:
    """Show a small animated "please wait" window while `task()` runs on a background
    thread, then close it. Returns (result, error) - exactly one of which is None.

    The splash is a Toplevel of `master` (the app's one-and-only Tk root, kept withdrawn
    by the caller until this returns) rather than its own independent Tk() instance -
    a second, separate Tk() root created and destroyed before the real one is built is
    what caused the titlebar icon to fall back to the default Tk feather afterward.
    A Toplevel with no icon of its own automatically inherits the root's, so this also
    means the splash picks up the same icon as the main window for free.

    Waits via a nested `master.mainloop()` / `master.quit()` pair rather than
    `wait_window` - Tkinter only allows a background thread's scheduled `.after()`
    callback to register itself once an actual `mainloop()` has been entered on the
    main thread; `wait_window`'s internal `tkwait` pumps events but doesn't count,
    and the worker's completion callback would raise "main thread is not in main
    loop" instead of ever closing the splash.
    """
    splash = tk.Toplevel(master)
    splash.title(title)
    splash.configure(background=theme.BACKGROUND)
    splash.resizable(False, False)

    width, height = 360, 160
    splash.update_idletasks()
    x = (splash.winfo_screenwidth() - width) // 2
    y = (splash.winfo_screenheight() - height) // 2
    splash.geometry(f"{width}x{height}+{x}+{y}")

    icon_label = tk.Label(
        splash,
        text=SPINNER_FRAMES[0],
        font=("Segoe UI", 36),
        background=theme.BACKGROUND,
        foreground=theme.TEXT_PRIMARY,
    )
    icon_label.pack(pady=(26, 8))

    caption_var = tk.StringVar(value=CAPTIONS[0])
    tk.Label(
        splash,
        textvariable=caption_var,
        font=("Segoe UI", 11),
        background=theme.BACKGROUND,
        foreground=theme.TEXT_SECONDARY,
    ).pack()

    anim_state = {"frame": 0, "caption": 0}
    outcome: dict[str, object] = {}

    def animate() -> None:
        anim_state["frame"] += 1
        icon_label.configure(text=SPINNER_FRAMES[anim_state["frame"] % len(SPINNER_FRAMES)])
        if anim_state["frame"] % CAPTIONS_EVERY_N_FRAMES == 0:
            anim_state["caption"] = (anim_state["caption"] + 1) % len(CAPTIONS)
            caption_var.set(CAPTIONS[anim_state["caption"]])
        splash.after(FRAME_MS, animate)

    def finish() -> None:
        splash.destroy()
        master.quit()  # ends the nested mainloop() below without destroying master

    def worker() -> None:
        try:
            outcome["result"] = task()
        except Exception as error:  # keeps the background thread from dying silently -
            outcome["error"] = error  # the caller handles it once mainloop() returns below
        splash.after(0, finish)

    splash.after(FRAME_MS, animate)
    threading.Thread(target=worker, daemon=True).start()
    master.mainloop()  # nested loop: returns when finish() calls master.quit(), master lives on

    return outcome.get("result"), outcome.get("error")  # type: ignore[return-value]
