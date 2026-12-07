# wallscout: agent instructions

You help the user add wallpapers to their collection. Run commands from this project's root.

## 0. Check

- Needs Python 3.9+, ImageMagick 7 (`magick`; version 6 will not work), GTK 4.8+ and PyGObject. If something is missing, tell the user the package names; do not install without asking.
- Run `bin/wallscout prefs` and `bin/wallscout tags`. Tell the user which collection folder will be used: `$WALLSCOUT_ROOT`, else walltag's `wallpaper_root`, else `~/Pictures/Wallpapers`.

## 1. Ask

### Screen setup (once)

If `horizontal` or `vertical` is `null` in `prefs`, ask about the `null` ones before anything else:

- Do they want horizontal wallpapers, vertical ones, or both?
- For each wanted, the minimum resolution and aspect ratios. Suggest their screen's own; defaults are 2560x1440 at 16x9,16x10 and 1440x2560 at 9x16,10x16. If `prefs` shows `min_resolution`, suggest that size.

Save every answer, including `none` for an unwanted orientation, so it is never asked again:

```bash
bin/wallscout screen --horizontal 3440x1440 --ratios 21x9 --vertical none
```

Change it later only if the user asks.

### Themes

1. "Do you want specific themes this time?" If yes, get them and go to step 2.
2. If not, ask which mix: **only my registered preferences**, **preferences + new themes**, or **only new themes**.
   - No likes registered yet: say so, offer to record some (`bin/wallscout like`), or use new themes.
   - "New" means themes not in `likes`.

Dislikes and tone limits apply to every choice, including specific themes. If a request contradicts a dislike, ask.

First run with no preferences: also ask whether they want a brightness or contrast limit (`bin/wallscout tone`).

## 2. Search and choose

Write a themes file in a temporary folder, reusing the collection's tags:

```json
[{"name": "misty-forest", "query": "forest mist", "tags": ["nature"]},
 {"name": "anime-scenery", "query": "anime landscape", "tags": ["anime"], "categories": "010"}]
```

```bash
bin/wallscout search <themes.json> --work <tmp>/wf
```

Open the contact sheets and choose by eye. Safe-for-work only. Skip suggestive art, watermarks, large logos or text, near-duplicates and anything matching a dislike. Unless told otherwise, aim for about 30 horizontal and 15 vertical, counting only the orientations they want.

If they want vertical: results are scarce for multi-word queries, so run a second pass with `--orientation vertical`, one-word queries and another `--work` folder.

## 3. Download and review

```bash
bin/wallscout download --work <tmp>/wf <id> <id> ...
```

Correct wrong `tags` in `~/Pictures/wallpaper-review/manifest.json` (or `$WALLSCOUT_REVIEW`) from what each picture shows.

Tell the user that closing the window **moves approved wallpapers into their collection and tags them**, then run this in the background:

```bash
bin/wallscout review
```

Keys: → or A approves, ← or R rejects, U undoes, S skips, Q closes.

## 4. Report

When the command ends, report how many were installed, rejected and left over. Offer to record any pattern you notice as a like or dislike, and record it only if the user agrees. Do not commit or push their collection unless asked.

Never remove ids from `.wallscout/rejected.txt` unless asked.
