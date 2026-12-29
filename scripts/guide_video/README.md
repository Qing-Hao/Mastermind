# The guide video

A short video for the operations side of the team: for each part of the day, why
it helps them, how to do it, and what they get. It is made from the real new view
over made-up data. Nothing here reaches `data/`, `sprints/` or the live
templates.

The brief it was built from, and the reusable prompt for the next one, live in
the requester's Notion page "Reusable prompts", under "Make a guide video".

## Make it

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements\video.txt   # numpy + scipy, for the sound
node scripts\guide_video\capture.js                  # the screens, from a seeded server in a temp folder
node scripts\guide_video\build.js stills 3,40,100    # pictures at those seconds + out\stills\sheet.png
node scripts\guide_video\build.js                    # the whole video: out\guide.mp4, about 5 minutes
```

It also needs Playwright with its Chromium, as `scripts/ui_sweep.js` does, and
`ffmpeg` on `PATH` (or `FFMPEG=...`). Everything it makes goes in `out/`, which
git ignores: screens, stills, frames, sound and the MP4. Post the MP4; do not
commit it.

## The files

| File | What it does |
|---|---|
| `capture.js` | Starts `scripts/ui_server.py`, dresses the made-up data, then clicks through the page and saves each state with the boxes the camera and cursor aim at. Refuses a picture with a name from the real sprint template on it, as `scripts/guide_shots.js` does. |
| `engine.html` | The player. `render(t)` draws the frame at second `t`: the browser frame, camera, cursor, typing, callouts, the "why it helps" line, the step row and the "what you get" card. |
| `timeline.js` | The script: what happens when, section by section. Most changes are here. |
| `build.js` | Stills and a contact sheet to check before a full render, or the whole video: frames, sound, encode. |
| `music.py` | Original music (120 BPM) and effects (a pop per click, a whoosh per page change, a chime per "what you get"), timed to the events the player reports. |

## When the app changes

A renamed button or a moved field breaks `capture.js` at that step. Fix its
selector, capture again, then check a sheet of stills before the full build.
If the page now looks different, a box the timeline aims at may have moved:
`out/shots/shots.json` lists each shot's boxes.
