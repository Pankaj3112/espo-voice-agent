# Ava vs Cedric's own EspoCRM demo: gap list

Tried on Tue 8 Dec 2026, 23:48 IST, at supercedric.com/d/espocrm. The session was 5 min 30 s in "Start without a microphone" mode, because the preview browser has no mic. All data was made up (Mara/Marta Lindqvist, Orbit Renewal). Screenshots are in `docs/gap/`.

## What their demo does, step by step

| Stage | What happened | Timing (measured in the page) |
|---|---|---|
| Lobby | A centred card with the product name, **Start the demo**, **Start without a microphone** and a language pill (EN). One line of fine print: "Cedric is an AI agent… saved as text". | – |
| Start | Product area on the left and a 300 px panel on the right: avatar, name, state ("Type to reply", "Speaking", "Paused"), language pill, call timer counting **up**, full-screen button. The control bar is centred under the product: "Type to reply" box, Send, keyboard toggle, **Pause**, the avatar, mic, **End**. | – |
| Loading | A "Signing in to the sample account" card with a 3-step progress bar shows while the sandbox logs in. | – |
| Greeting | "Hi, I'm Cedric, EspoCRM's onboarding agent. I can show you around, add a contact or a deal, or look anything up." He starts talking **while the sandbox is still signing in**. Four starter chips: *Add a contact · Add a deal · Look someone up · Show the pipeline*. | First words **~3 s** after Start. The product appeared at ~7 s. |
| Chip "Add a contact" | The chip text goes into the transcript as "You: Add a contact". He says "Yes, let's add a contact", opens Contacts › create, and asks for a name. | First line ~1 s. The form is on screen ~6 s later. |
| Typed details (name, company, email) | "Let's put her details in." Then an **orange arrow cursor labelled "Cedric"** glides to each field and types visibly. He narrates each step in short lines ("I'll enter her email too"). He checks the company in Accounts, says it wasn't found, and **asks before saving**. | First line **2.8 s** after sending. Fields filled ~12 s later. |
| Changed my mind mid-task (Mara → Marta) | Fixed the field, then **asked again** ("Save it as shown?"), even though I had said "save". | First line 6.3 s; done in ~10 s. |
| "Yes" | Saved. Then he suggests a next step ("schedule a follow-up?"). | ~9 s |
| Pricing + "what else can you do" | "EspoCRM is open source… pricing on the EspoCRM website. I can show you deals, follow-ups or reports." **New chips appear for each turn** (*Sales pipeline · Calendar · Reports*), before he starts speaking. | Chips at 2.4 s, text at 5.2 s |
| Add a deal, then change the amount mid-task | Opened Opportunities › create and asked for the year of the close date. He took the new amount. **The deal never saved**: switching the currency to USD cleared the amount, and after three tries he said so and left the form open. | ~3 s per reply |
| Lookup (Felix Hirsch) | Typed the name into the **global search** on screen and read out the result ("a lead marked Converted"). | 6 s |
| "Delete Marta, then log out" | Refused at once: "I can't delete … or log out from this demo." | 1.3 s |
| Pause | Status "Paused"; "The screen stays here until you press play or type." The button becomes "Carry on". | – |
| End | "Thanks for your time / That is the end of the demo", **1–5 star rating**, "Start again". **No summary or email request.** | – |

How it works underneath:
- The product view is a **stream of screenshots** (blob images), not an iframe. It updates about 10 times a second while he acts and once every 6 s when idle.
- The cursor is drawn in their page on top of the image, and the image follows its moves.
- The calls behind the session are `/api/public/session`, `/session/starters`, `/session/timing` and `/session/end`.

Small faults I saw in their demo:
- An email address in the transcript was turned into a link (`mara.lindqvist` became a URL).
- The deal save failed on the currency field.
- He asks "Save it as shown?" even after an explicit "save it".

## Gaps, ranked by how visible they are to Jacopo

Visibility: **H** means he'd notice it in the first minute, **M** means within a normal session, **L** means he'd only notice if he looked for it.

| # | What Cedric has that Ava lacks | Vis. | Build time | Plan |
|---|---|---|---|---|
| 1 | **A labelled cursor that glides to each control and types on screen while the agent talks.** Ava's browser agent clicks invisibly; only a purple outline shows the field. | H | 2–3 h | A cursor overlay drawn *inside* the CRM page (an init script), moved by the same helpers that already pick the element (`_focus`, `_highlight`). It glides with a ~350 ms ease, then clicks or types. It's part of the page, so it shows in the existing screen stream. Raise the screen rate from 6 to 12 fps so the glide looks smooth. |
| 2 | **Their layout**: the product as the main area, a slim right panel (avatar, state, timer, transcript), and a centred control bar. A lobby card and an end card. | H | 3 h | Rebuild the call view in our own style and colours ("Ava", our own avatar). Remove the landing-page clutter during a call. |
| 3 | **Tap-able chips**: 4 starters with the greeting, then next-step chips after every reply. | H | 2 h | Starters come from the product config. Next steps come from a small fast Gemini call after each Ava turn, with fixed chips as a fallback. A tap sends the chip as the caller's message. |
| 4 | **Typed input and "Start without a microphone"**. Today Ava needs a mic; on Sat 28 Nov the Swiss visitor's mic didn't reach us, and they left after 4 silent minutes. | H | 1 h | LiveKit's built-in text input (`lk.chat`), plus a no-mic start path. Ava still answers out loud. |
| 5 | **Narrates each step while acting** ("I'll enter her email too"). Ava says one line, then goes quiet until the result, apart from a heartbeat. | M | 1–2 h | The browser agent already sends progress events. Turn the main steps (opening the form, filling fields, saving) into short spoken lines, rate-limited so she doesn't talk over herself. |
| 6 | **Pause / carry on** | M | 45 min | Mute the mic, stop Ava mid-sentence, ignore the mic until resume; typing resumes too. |
| 7 | **End card with a star rating** | M | 30 min | `POST /api/feedback`, kept in the call log. |
| 8 | **A per-product JSON config** (url, places, greeting, starters, never, confirm, neverType, hide, mail). | M (to Jacopo it's architecture; he'll read the repo) | 1.5 h | `products/espocrm.json`, loaded by the agent. `never` and `confirm` are enforced in the browser agent's code policy (which already blocks delete and mass actions); `hide` is injected CSS; `places` feeds go_to. |
| 9 | **Call length**: up to 20 min vs Ava's 4 min hard stop. | M | 5 min | 10 min on the staging URL; Pankaj decides for live. |
| 10 | **Languages** (32 languages, language pill). Ava is English only (Deepgram Flux is English). | L–M | 0.5 day+ | Not now. Show the pill as EN only, or skip it. |
| 11 | Global search for lookups (one search instead of per-entity lists) | L | 30 min | Optional. Our lookups are already fast (~7 s found, ~9 s not found). |

## What Ava has that Cedric's demo doesn't

- **The writes actually work.** Their deal save failed three times. Ava's browser-task eval is 15/16 (the one miss is an existing intermittent close-date format bug), and her scripted live calls pass 10/10 and 6/6.
- **She checks the saved record** before saying it's done, and shows a "created and verified" result card with a link.
- **Fast replies.** Ava's model starts its first token in about 0.70 s (p50; 84/84 dialogues). Cedric took 2.8–6.3 s to the first line in typed mode. That's typed, not voice, so not a like-for-like comparison.
- **An activity log** of what the browser agent did.
- **Never invents CRM facts.** Since the 30 Nov fix she always looks things up before describing a record.
- **Public evals and technical notes** (conversation, browser tasks, live scripted calls).

## What I'm building now, on branch `cedric-style`, staged at a separate URL

Items 1–7 and 9, plus a first version of 8, in that order. The live demo at ava.beniwalpankaj.com stays on `main` until Pankaj approves.
