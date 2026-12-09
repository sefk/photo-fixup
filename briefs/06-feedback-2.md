# Feedback 2 on the review page: phone width and null proposals

**How to work:** small edits to `src/photofix/review_page.html`; run `uv run pytest -q` after.
Don't run the server in the foreground. SAFETY as before.

I looked at the page again; the default view works now. Two things left:

1. **Phone width (420 px) overflows sideways**: the filter row (group input),
   the bulk bar ("Reject all 6 shown") and each card's current/proposed table
   run past the right edge. At narrow widths: let the filter and bulk bars wrap
   (`flex-wrap: wrap`), make inputs `max-width: 100%`, give the card table
   `width: 100%; table-layout: fixed; word-break: break-word`, and cap the
   thumbnail at `max-width: 100%` (it is currently 240 px wide and pushes the text).
   Add `html, body { overflow-x: hidden }` only as a last resort; fix the causes first.
2. **Null proposal on unrelated fields**: for a `date_*` finding with
   `proposed: null`, the lat and lon rows also say "unknown — needs manual fix".
   Show that text only on the fields of the finding's own category
   (date -> the date row; location -> lat and lon rows); other rows say "unchanged".

## Done when

`uv run pytest -q` passes. Report the change.
