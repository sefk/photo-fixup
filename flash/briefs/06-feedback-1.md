# Feedback on brief 06 (review page): two bugs found by looking at it

**How to work:** small edits; run `uv run pytest -q` after each.

SAFETY as before: nothing under any `*.photoslibrary`; never open image files
with a file-reading tool; don't run the server in the foreground (it blocks
you — use a test with the server in a thread, or start it with `&` and kill it).

I opened the review page on an OUT dir with 6 findings. The page says
`showing 0 of 6 (no filters)` and "No findings match these filters", with
every filter at its default.

1. **Status filter hides everything.** In `src/photofix/review_page.html`,
   `matches()` has
   `if (f.status === "undecided" ? finding.decision !== null : finding.decision !== f.status) return false;`
   With status "any" (`""`), `finding.decision !== ""` is always true, so every
   finding is rejected. Only apply the status test when `f.status` is non-empty.
   While there, remove the `suspicious_categories` lookup in the category
   filter: findings have no such field (category is just `finding.category`).
2. **Summary chip shows `folder · ? assets`.** `summary.json` has `assets_scanned`;
   use it.

Add a regression test that guards the default view: since there is no browser
in the tests, extract the filter logic you can test from Python cheaply — e.g.
assert in `tests/test_review.py` that the page source no longer contains the
buggy expression and that `matches` guards the status test with `f.status &&`
(a plain string check is fine here).

## Done when

`uv run pytest -q` passes. Report the change and the test summary line.
