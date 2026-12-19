---
name: lead-magnet-build
description: Build a self-contained lead-magnet page (checklist, scorecard, calculator or guide) as one static HTML file with inline CSS and JS and an unwired capture form. Use when a job asks for a landing page, lead magnet, gated resource or interactive tool for prospects.
---
# Lead-magnet build

## Shape of the deliverable
- `out/index.html`: one file, inline `<style>` and `<script>`, no external fonts, scripts or trackers.
- A viewport meta tag, one `<h1>`, a clear promise in the first screen, then the resource itself.
- A capture form with `action="#"` and a visible note that the human connects it.
- `out/manifest.json`: `{"title": "...", "sections": ["..."], "sources": ["..."]}`.

## Copy rules
- Write for the buyer named in the task, in their words.
- Every claim either comes from a source in `in/` or the task, or is marked `[CONFIRM]`.
- No invented numbers, testimonials or client names: use `[NUMBER NEEDED]`.
- Short paragraphs, plain verbs, no hype words.

## Build checks before replying
1. Page works with JavaScript off (the content is readable, only the tool part needs JS).
2. Mobile width of 375 px does not scroll sideways.
3. Run the charter's gate and quote its last line.

## Hand off
The page is a draft. Publishing is a human decision, so the reply ends with the file path and
the line "Ready for review; not published."
