---
feature: compare-layout
phase: done
parts_total: 2
parts_done: 2
checks: unit=pass deploy-syntax=pass preview=pass review=pass design=pass integration=pass
needs_you:
finish: pr
outcome: merged (#10)
---

# Two places at once: the "Jämför" layout

Roadmap item 12. The owner picked variant (b) of Ingrid's mock-ups on
2026-12-21: two bands, top and bottom, one per place.

## What the household sees

- Header line 1: the date (no place name, no clock). Line 2: "Uppdaterad
  HH:MM" on the left and, in set-times mode, "Kan ändras kl …" on the right,
  as in the other layouts.
- Two equal bands. Each band: the place name, the now temperature (64 px)
  with its icon, today's max over min, then five day columns (tomorrow on)
  with a 52 px icon and max over min at 28 px. The day columns line up
  between the two bands.
- No hourly strip; five days instead of seven. Today's wind and rain are in the
  left section, added at the owner's request 2026-12-21, in Ingrid's
  arrangement: the today icon is now 52 px (owner approved 2026-12-21), the
  high and low sit on the line of the day columns' highs, and wind and rain
  share one row on the line of their lows.
- Night theme works as in the other layouts (theme roles only).

## Which places

- The active place on top and the next place in the list below, wrapping
  round. No new setting.
- With only one place saved, "Jämför" draws the overview instead. The
  dashboard says why ("Lägg till en plats till för att jämföra").

## Buttons

Unchanged in meaning:
- **A / B** (next / previous place) move the pair along the list: A,B becomes
  B,C. With two places A or B swaps which one is on top.
- **C** (next layout) cycles overview → week → Jämför.
- **D** refreshes; hold D for the info screen.

## Old or failed data

- Both forecasts are fetched in the same cycle. The header's "Uppdaterad"
  time is the older of the two.
- If either is stale, line 2 uses the offline wording, and the stale band's
  place name is drawn in the warning colour.
- If one place can't be fetched at all and has no cached forecast, its band
  says "Ingen prognos" with the cloud icon; the other band still draws.

## How it fits the change rule (set-times mode) and the interval skip

- The screen summary gets the second place's day cells too, so a change in
  either place's forecast redraws, and nothing else does.
- The pair (both places, in order) is part of the screen's identity, so a
  reorder or a different second place redraws.
- Partial refresh is off for this layout (two forecasts change at
  different times; a full redraw is simpler and safer).
- The interval-mode skip works unchanged: it compares pictures.

## Parts

1. **Ulf: the layout and the station.** `layout_compare` in
   `station/render.py`; `render()` takes an optional second (forecast,
   location); `_header` gets a no-name mode; `compose()` fetches the second
   forecast; `schedule.summarize`/`identity` include the second place;
   `partial_regions` returns None for this layout; `config.LAYOUTS` gains
   "compare"; i18n strings (sv "Jämför", en "Compare"); the dashboard's layout
   choice and the one-place hint; `tools/preview.py` and new
   `docs/preview-compare-day.png` / `-night.png`; tests (render smoke test
   with one and two places, stale band, summary and identity, buttons with
   two and three places).
2. **Arne: docs.** README layouts section and screenshot, CHANGELOG
   ("Added"), ROADMAP item 12, HANDOFF decision table.

## Checks

- unit, deploy-syntax, preview (team file).
- Gunvor: review. Ingrid: the panel and the dashboard. Ingvar: the
  `config.json` schema (a new `layout` value; an old station reading a
  config with "compare" after a downgrade) and the extra request per check
  to MET/SMHI.
- CI can't check the real panel: the owner looks at it on the Pi.

## Branch

Built on `feat/low-flash` (PR #7), since it uses the new header. The PR is
rebased onto `main` once #7 merges, and goes to the owner after that.
