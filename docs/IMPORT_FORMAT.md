# Instagram Export Format & Chronology Findings (`samefacedaily`)

This document captures the empirical structure observed directly from the November 22, 2026 Instagram Accounts Center HTML export.

## 1. Archive Directory Layout

Inside the export ZIP (`meta-YYYY-Mon-DD-HH-MM-SS-...zip`), files live under an account folder:

```text
meta-<timestamp>/
  instagram-<username>-<date>-<suffix>/
    start_here.html
    files/
      Instagram-Logo.png
    media/
      posts/
        <media_id>.jpg
        YYYYMM/
          <media_id>.jpg
      stories/
        YYYYMM/
          <media_id>.mp4
    your_instagram_activity/
      media/
        posts.html
        posts_1.html
        profile_photos.html
        other_content.html
        recently_deleted_content.html
        stories.html
      edits/no-data.txt
      other_activity/no-data.txt
```

Important notes for future monthly exports:
- Folder prefixes (`meta-...` and `instagram-samefacedaily-...`) change per export; importers must auto-detect the account root dynamically by locating `your_instagram_activity/media/posts_1.html` or `posts.html`.
- Post images are split across `media/posts/<id>.jpg` and `media/posts/YYYYMM/<id>.jpg`.
- Not every `.jpg` inside `media/posts/` is an active feed post:
  - Profile photos appear in `profile_photos.html` and `other_content.html`.
  - Recently deleted items appear in `recently_deleted_content.html` (including `Publish mode: reel` entries backed by a `.jpg`).
  - Story videos appear under `media/stories/` via `stories.html`.

## 2. HTML DOM Structure & Deduplication

- **`posts_1.html`**: Concise feed post cards (`div.pam._3-95._2ph-._a6-g.uiBoxWhite.noborder`).
  - Caption is inside `<h2 class="_3-95 _2pim _a6-h _a6-i">`.
  - Media appears in both `<a href="media/posts/...">` and `<img src="media/posts/...">`.
  - Publication timestamp footer appears in `<div class="_3-94 _a6-o">` (e.g., `Nov 21, 2026 11:22 am`).
  - Camera metadata (when available) appears in nested `<table>` rows (`ISO speed`, `Focal length`, `Lens model`, `Software`, `Camera position`, `Source type`, `Date taken`, `Aperture`, `Shutter speed`, `Metering mode`).
- **`posts.html`**: Rich metadata view covering the same posts, including `Creation time`, `Update time`, `Caption`, `Publish mode`, `Draft`, `Published`, `Latitude`, `Longitude`, and camera tables.
- **Deduplication rule**: Both HTML files repeat each post's `media/posts/...` reference in `<a>` and `<img>`, and both files list the same 326 posts. Deduplication must key on the normalized media path / `instagram_media_id` and merge fields cleanly without discarding duplicate-day conflicts.

## 3. Timestamp Semantics

Three separate timestamps exist and must never be conflated:
1. **`day_number`**: Sequential project day parsed from the caption (`1`, `2`, ..., `326`, continuing across years `366+`).
2. **`capture_date`**: Project calendar date stated in the caption (`PROJECT_START_DATE = 2026-01-01`).
3. **`published_at`**: Instagram export HTML timestamp (`Nov 21, 2026 11:22 am`).

Observed provenance in the November 22, 2026 export:
- Binary JPEG files have `0` `APP1 Exif` headers (Instagram strips binary EXIF from exported `.jpg` files).
- `18` posts preserve camera `Date taken` values in the HTML metadata table (in local project time, e.g., `2026:01:01 12:28:25` for Day 01), while the corresponding HTML footer timestamp (`Dec 31, 2025 10:29 pm`) is shifted `-14h` (US Pacific export rendering vs `Asia/Dhaka` `+06:00`).
- Therefore, Instagram publication timestamps must **never** be used as the primary source for `day_number` or `capture_date`.

## 4. Caption Formats Observed in November 2026 Export

All 326 feed posts parsed cleanly (`0` unrecognized captions):
- **Format A (Day-first — 319 posts)**: `Day 01, Jan 01.`, `Day 326, November 22.`, `Day 10, Jan 10, Today is my birthday 😂`
- **Format B (Date-first — 7 posts)**: `Jan 02, Day 02.`, `Jan 12, Day 12`, `Feb 26, Day 57.`, `March 1, Day 60.`, `March 11, Day 70.`, `March 12, Day 71.`, `March 13, Day 72.`

## 5. Verified Milestone 1 Chronology Findings

- **326 unique feed posts** across **328 total JPGs** (+1 profile photo, +1 recently deleted photo, +1 story `.mp4`), `0` truly unreferenced files.
- **Day 288 duplicate / conflict**:
  - One post is labeled `"Day 288, October 15."` (matches expected `2026-10-15`).
  - A second post is labeled `"Day 288, October 25."` (published Oct 24 PST / Oct 25 local; `2026-10-25` maps to **Day 298**, which is the single missing day in `1..326`).
  - Both photographs are preserved and flagged as `conflict` for owner resolution in the admin interface.
- **Day 276 date mismatch**:
  - Post labeled `"Day 276, September 03."` (published Oct 02 PST / Oct 03 local); expected date for Day 276 is **`2026-10-03`** (`October 03`), creating a date conflict warning and a `2026-09-03` date collision with Day 246 until manually overridden by the owner.
