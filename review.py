#!/usr/bin/env python3
"""Approve or reject downloaded wallpapers, one at a time.

Approving marks the file in manifest.json. Rejecting moves it to <review>/rejected,
so nothing is deleted, and records it so it is never fetched again. Progress is saved
after every choice. When the window closes, approved wallpapers are installed.
"""
import argparse
import json
import sys
import warnings
from functools import lru_cache
from pathlib import Path

import gi

warnings.filterwarnings("ignore", category=DeprecationWarning)

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, GdkPixbuf, Gtk  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))  # python -I leaves it out
import wallscout  # noqa: E402


class Review:
    """The decisions, independent of the window."""

    def __init__(self, folder):
        self.folder = folder
        self.manifest_path = folder / "manifest.json"
        self.manifest = json.loads(self.manifest_path.read_text())
        wallscout.sync_rejected(folder)
        self.queue = [n for n, c in self.manifest.items()
                      if "status" not in c and self.path(n).exists()]
        self.index = 0
        self.history = []

    def path(self, name):
        c = self.manifest[name]
        base = self.folder / "rejected" if c.get("status") == "rejected" else self.folder
        return base / c["orientation"] / name

    @property
    def current(self):
        return self.queue[self.index] if self.index < len(self.queue) else None

    def _set(self, name, status):
        source = self.path(name)
        if status:
            self.manifest[name]["status"] = status
        else:
            self.manifest[name].pop("status", None)
        target = self.path(name)
        if source != target:
            target.parent.mkdir(parents=True, exist_ok=True)
            source.rename(target)
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.manifest, indent=2))
        tmp.replace(self.manifest_path)
        wallscout.set_rejected([wallscout.wall_id(name)], status == "rejected")

    def decide(self, status):
        """status is "approved", "rejected", or None to skip for now."""
        name = self.current
        if name is None:
            return
        if status:
            self._set(name, status)
        self.history.append(self.index)
        self.index += 1

    def undo(self):
        if self.history:
            self.index = self.history.pop()
            self._set(self.current, None)

    def count(self, status):
        return sum(c.get("status") == status for c in self.manifest.values())


@lru_cache(maxsize=8)
def load(path):
    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, 2200, 2200, True)
    return Gdk.Texture.new_for_pixbuf(pixbuf)


class Window(Gtk.ApplicationWindow):
    def __init__(self, app, review):
        super().__init__(application=app, title="Wallpaper review")
        self.review = review
        self.set_default_size(1000, 800)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        for side in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{side}")(12)
        self.info = Gtk.Label(wrap=True)
        self.picture = Gtk.Picture(vexpand=True, hexpand=True, can_shrink=True,
                                   content_fit=Gtk.ContentFit.CONTAIN)
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER)
        self.choices = []
        for label, action, style in (
            ("Reject  (← / R)", lambda: review.decide("rejected"), "destructive-action"),
            ("Undo  (U)", review.undo, None),
            ("Skip  (S)", lambda: review.decide(None), None),
            ("Approve  (→ / A)", lambda: review.decide("approved"), "suggested-action"),
        ):
            button = Gtk.Button(label=label, focusable=False)
            if style:
                button.add_css_class(style)
            button.connect("clicked", lambda _b, a=action: self.run(a))
            buttons.append(button)
            self.choices.append(button)
        for widget in (self.info, self.picture, buttons):
            box.append(widget)
        self.set_child(box)

        keys = Gtk.EventControllerKey()
        keys.connect("key-pressed", self.on_key)
        self.add_controller(keys)
        self.refresh()

    def on_key(self, _controller, keyval, _code, state):
        if state & (Gdk.ModifierType.CONTROL_MASK | Gdk.ModifierType.ALT_MASK | Gdk.ModifierType.SUPER_MASK):
            return False
        key = Gdk.keyval_name(Gdk.keyval_to_lower(keyval))
        if key in ("q", "Escape"):
            self.close()
            return True
        for index, names in enumerate((("Left", "r"), ("u", "BackSpace"), ("s", "space"), ("Right", "a"))):
            if key in names:
                self.choices[index].emit("clicked")
                return True
        return False

    def run(self, action):
        action()
        self.refresh()

    def refresh(self):
        r = self.review
        name = r.current
        totals = f"{r.count('approved')} approved, {r.count('rejected')} rejected"
        if name is None:
            self.picture.set_paintable(None)
            left = sum("status" not in c and r.path(n).exists() for n, c in r.manifest.items())
            self.info.set_text(f"Done: {totals}, {left} skipped. Press U to undo, Q to close.")
        else:
            c = r.manifest[name]
            self.info.set_text(
                f"{r.index + 1} / {len(r.queue)}   {c['theme']}   {c['orientation']} "
                f"{c['width']}x{c['height']}   tags: {', '.join(c['tags'])}\n{totals}")
            try:
                self.picture.set_paintable(load(str(r.path(name))))
            except Exception as error:  # a damaged file must not end the session
                self.picture.set_paintable(None)
                self.info.set_text(f"Cannot show {name}: {error}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--review", default=wallscout.REVIEW)
    parser.add_argument("--no-install", action="store_true", help="only record decisions")
    args = parser.parse_args()
    folder = Path(args.review).expanduser()
    review = Review(folder) if (folder / "manifest.json").exists() else None
    if review is not None and review.queue:
        app = Gtk.Application(application_id="local.wallpaper.review")
        app.connect("activate", lambda a: Window(a, review).present())
        app.run([])
        print(f"{review.count('approved')} approved, {review.count('rejected')} rejected")
    else:
        print(f"Nothing to review in {folder}")
    if not args.no_install:
        wallscout.install_approved(folder)  # also picks up approvals left by an earlier run


if __name__ == "__main__":
    main()
