# How Cedric's agent cursor works, measured at a high frame rate

Recorded 2026-12-09 from https://supercedric.com/d/espocrm. I used Playwright with headless Chromium at 1440x900 and took the no-microphone path. All data was fictional ("Mira Holt / Fernvale Studio", "Theo Lindqvist / Quillmere Labs"). I ran two sessions and ended both. I left no feedback.

## Capture and frame rates
- I captured with CDP `Page.startScreencast` (`everyNthFrame: 1`). Session 1 averaged **27.8 fps**: about 30 fps steady through the clicks, with a median gap of 33.3 ms. Session 2 added the `--disable-gpu-vsync --disable-frame-rate-limit` flags and an rAF logger in the page, and dropped to 22.7 fps. In a synthetic test, headless screencast topped out at about 46 fps. **I did not reach 60 fps of video.**
- To get display-rate data anyway, I instrumented the page. A MutationObserver watched `#cursor` and `#overlay`, a `requestAnimationFrame` sampler read the cursor position and the ripple and arrow transforms on every frame, and a WebSocket hook logged every product frame and event. That trace is in `cursor-trace.json` (session 2, one entry per pointer event, ms offsets).
- **The product view is about 10 fps.** The server pushes JPEG frames over a WebSocket, latest frame wins, and each frame is decoded into the same `<img>` by swapping its `src`. There is no crossfade. Frames arrive every 90–110 ms while the product acts, every 500 ms when idle (EspoCRM's caret blinking), and not at all when nothing changes.
- **The cursor is not in that stream.** It is a DOM element drawn by the client over the `<img>`, at about 60 Hz. The JS steps every `setTimeout(14)` and writes `left`/`top` in percent each time. That separation is the thing the earlier ~15 fps analysis could not see.

## Protocol
The server sends `{"ev":"pointer","how":"click"|"point","box":[x,y,w,h] (0–1 of the view),"kind":"link|field|button","label":"..."}`. The client queues `moveTo(box)` and then `click()`, or `ring()` when `how` is `point`. The real Playwright action on the server lands after the client's ripple.

## Timeline of one click ("Contacts" link, session 2, ms after the pointer event)
| ms | what happens |
|---|---|
| 0 | `pointer` received. `#cursor` gets `.on` (it was hidden), and opacity transitions 0→1 over 200 ms |
| 0–120 | waits 120 ms (`await J(120)`) before moving |
| ~150 | glide starts. Duration = clamp(260 + d·780, 300, 900) ms, where d = hypot of the normalized dx,dy. Here d=.559, so 696 ms |
| 150–850 | quadratic Bézier arc, easeInOutCubic, about 60 samples. Slow start, fastest around 450 ms (about 2 px/ms), then a long soft settle: the last 80 ms covers under 5 px |
| 859 | `.down` is added: the arrow scales to .82 around its tip (`transform-origin: 3px 2px`, `transition: transform .1s`). A `.ripple` is added at the tip |
| 859–1414 | ripple: a 10 px dot, scaled 1→5.5 while opacity goes 1→0, over 550 ms ease-out |
| 987 | `.down` is removed (held for 120 ms), so the arrow springs back over 100 ms, then waits another 110 ms |
| 1460 | ripple node removed (600 ms timer) |
| ~1480 | first product frame showing the page reacting. **The product lags the ripple by 300–600 ms**, so the cursor leads the action |

Session 1 matches: pointer at 19.721 s, down and ripple at 20.539 s, up at 20.660 s, first changed frame at 20.811 s. Stills `01`–`08` and `first-click-quarter-speed.mp4` show this click.

## Timeline of one typing sequence (session 1, First Name to Last Name to Accounts)
| t (s) | event |
|---|---|
| 29.653 | pointer on First Name (kind=field). The aim point is near the field's left edge: x = left + w·min(.5, .06/max(w,.06)+.12) |
| 30.454 | press and ripple on the field |
| 30.825 | product frame: field focused, empty, with EspoCRM's own caret |
| 30.893 | "Mir" |
| 30.991 | "Mira". The cursor stays parked on the field while typing |
| 31.227 → 31.562 | pointer on Last Name, then a 319 ms glide, then a press |
| 32.090 → 32.537 | "Hol" then "Holt" |
| 32.332 → 32.726 | pointer on Accounts, then a 370 ms glide, then a press |
| 33.384 / 33.489 / 33.963 | "Fer" / "Fernvale " / "Fernvale Studio" |

In live mode the typing is **real keystrokes in the product**, shown through the ~10 fps frames. Text appears 2–4 characters per frame, at roughly 25–40 ms per character, and fills a 15-character value in about 0.6 s. The client draws no typing overlay. See stills `09`–`11` and `12-typing-strip-per-product-frame.png`. The pre-recorded "map" mode has a client `.typed` overlay instead: per-character delay clamp(1100/len, 16, 58) ms × random(0.7–1.3), plus a 1.5 px caret that blinks with `steps(1)` every 0.9 s.

## Exact CSS and JS (from `session.js` and computed styles)
- `#cursor`: `position:absolute; z-index:3; pointer-events:none; opacity:0; transition:opacity .2s; filter:drop-shadow(0 2px 4px rgba(0,0,0,.2))`. `.on` sets opacity to 1. `.flip` moves the label to the left side (`right:16px`) when x > .9.
- Arrow: a 22×22 SVG, orange fill with a 1.4 px dark stroke, `stroke-linejoin:round`. `.down svg { transform: scale(.82) }`, `transition: transform .1s`, `transform-origin: 3px 2px` (the tip).
- Label pill: `position:absolute; left:16px; top:18px; padding:3px 8px; border-radius:999px; font:600 11px; color:#fff; background:<brand orange>`.
- Motion:
  `ctrl = mid + perp·min(.08, d·.18)·sign(dx)`
  `e = t<.5 ? 4t³ : 1-(-2t+2)³/2`
  `pos = (1-e)²·from + 2(1-e)e·ctrl + e²·to`
  It steps every 14 ms with `setTimeout`, not CSS transitions.
- Aim point jitter: for non-fields, both x and y fall at 0.5 ± 0.1 of the box (random). For fields, y gets the same jitter.
- `.ripple`: `width/height:10px; margin:-5px 0 0 -5px; border-radius:50%; background:rgba(234,134,63,.45); box-shadow:0 0 0 2px rgba(234,134,63,.7); animation:ripple .55s ease-out forwards`, with `@keyframes ripple { 100% { transform:scale(5.5); opacity:0 } }`.
- `.ring` (only for `how:"point"`): `outline:3px solid orange; outline-offset:4px; border-radius:8px; box-shadow:0 0 0 200vmax rgba(23,23,23,.26)`. That shadow is the spotlight that dims everything else. `@keyframes ringin { 0% {opacity:0; outline-offset:14px} }` over .28s ease-out. It fades out over .35s after 5.2 s. Any later `moveTo` removes it.
- None in live mode: no zoom, no pan, no camera, no trail, no dim during clicks. The only screen transitions are in map mode: a `.18s` crossfade between shots, and on scroll actions `translateY(±16%)` at `.42s cubic-bezier(.3,.7,.2,1)`. The stage enters once with `arrive`: translateY(18px) and scale(.955)→none over .55s `cubic-bezier(.2,.9,.25,1)`.

## Why it feels immersive
1. **The cursor runs at display rate and is separate from the video.** Even though the product moves at about 10 fps, the eye follows a perfectly smooth 60 Hz cursor.
2. **The path is an organic arc.** It curves slightly off the straight line, uses easeInOutCubic, and its duration scales with distance (300–900 ms). It never jumps.
3. **The cursor anticipates.** It arrives, presses, and ripples 300–600 ms *before* the product reacts. That reads as cause and effect: the "hand" clicks and the app responds.
4. **The click is physical.** The arrow squishes to 82% around its tip for 120 ms while a soft ripple expands 5.5× over 550 ms.
5. **It stays calm.** The cursor rests where it last clicked, stays parked during typing, and is never redrawn or flickers. The view has no other motion.

## Recipe for Ava (violet), replacing the in-stream cursor
1. **Move the cursor out of the video.** Today `cursor.py` injects `#ava-cursor` into the CRM page, so it is captured by the CDP screencast and is only as smooth as the stream. Send a data message instead (LiveKit data channel or RPC) before each action: `{ev:"pointer", how:"click"|"type"|"point", box:[x,y,w,h] normalized to the viewport, kind, label}`. Draw the cursor in our frontend in an absolutely positioned overlay over the `<video>`. Keep `#ava-cursor` out of the stream, or there will be two cursors.
2. **Glide** with rAF, not a CSS transition: `ms = clamp(260 + d*780, 300, 900)`, using the same Bézier, easeInOutCubic, and perpendicular offset `min(.08, d*.18)`. Show the cursor with a 200 ms opacity fade the first time.
3. **Aim:** buttons at center ±10%. Fields at `left + w*min(.5, .06/max(w,.06)+.12)`, so the cursor lands where the text will start.
4. **Press:** `scale(.82)` around the arrow tip for 120 ms with a 100 ms transition, then a 10 px violet ripple (`rgba(124,58,237,.45)` fill, `0 0 0 2px rgba(124,58,237,.7)` ring) scaling to 5.5 and fading over 550 ms ease-out.
5. **Server timing:** after sending `pointer`, wait `120 + glideMs + ~50` ms, then do the real Playwright click or fill, so the ripple leads the product's reaction by about 200–400 ms. While typing, leave the cursor parked and type real keystrokes (`page.type`, delay about 30 ms/char). Do not use `fill`, which shows the whole value at once.
6. **Label:** an "Ava" pill at (16, 18) px, 11 px/600, padding 3×8, background `#6d28d9`, drop-shadow `0 2px 4px rgba(0,0,0,.2)`. Flip it to the left when x > .9.
7. **Optional "point" spotlight:** a `.ring` with a violet 3 px outline, `box-shadow: 0 0 0 200vmax rgba(23,23,23,.26)`, and outline-offset animating 14→4 px over 280 ms. Remove it on the next move.

## Files
- `click-and-type-realtime.mp4`: session 1, 19.5–34.5 s, at the real capture timing (about 30 fps). It covers the Contacts click, the Create Contact click, and typing three fields.
- `first-click-quarter-speed.mp4`: the Contacts click at 0.25× speed.
- `01`–`11*.png`: key stills, cropped to the product view.
- `cursor-trace.json`: rAF-rate cursor and ripple samples plus product-frame arrivals for each pointer event (session 2).
