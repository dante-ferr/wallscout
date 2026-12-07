# wallscout

Let a coding agent find wallpapers for you. You approve or reject each one in a small window, and the approved ones land in your collection, tagged for [walltag](https://github.com/dante-ferr/walltag).

## Use it

```bash
git clone https://github.com/dante-ferr/wallscout.git
cd wallscout
claude   # or another coding agent that reads AGENTS.md
```

Then say: "follow the instructions".

## Requirements

Linux, Python 3.9+, ImageMagick, GTK 4, PyGObject. On Arch: `sudo pacman -S imagemagick gtk4 python-gobject`.

## Commands

| Command | Does |
|---|---|
| `bin/wallscout like "misty forest"` | remember a like |
| `bin/wallscout dislike neon` | remember a dislike |
| `bin/wallscout forget neon` | remove it |
| `bin/wallscout prefs` | show preferences |
| `bin/wallscout tone --max-luma 0.42 --max-contrast 0.22` | only darker, softer images |
| `bin/wallscout review` | review, then install the approved ones |

In Claude Code: `/like`, `/dislike`, `/fetch-wallpapers`, `/review-wallpapers`.

To run it from anywhere:

```bash
ln -s "$PWD/bin/wallscout" ~/.local/bin/wallscout
```

## Your data

Preferences and rejections are stored in `<your collection>/.wallscout/`, never in this repository. The collection is `$WALLSCOUT_ROOT`, else walltag's `wallpaper_root`, else `~/Pictures/Wallpapers`.

Images come from [Wallhaven](https://wallhaven.cc) (safe-for-work search only). They belong to their authors.

## License

MIT
