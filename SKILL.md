# Subtitle sync and cleanup for a show on a home server

Use when the user wants foreign-language subtitles synced to their own video files, cleaned up for reading, and uploaded to their home server for Jellyfin, especially when the downloaded subtitles are out of sync.

Test one episode end-to-end first. Do not batch the rest until the user accepts that episode.

## No spoilers in reports

- Never describe plot, scenes, characters, or dialogue content when reporting progress, timings, or problems.
- Refer to cues only by number and timestamp (e.g. "cue 1 at 00:00:12", "cue 37", "the large gap after cue 36").
- Do not quote subtitle text in chat, logs, or this skill file, even as an example.
- The same rule applies to file names in reports: episode numbers and timestamps are fine, plot descriptions are not.

## 1. Pick the subtitle source first

- Downloaded subtitle files for a show may be timed for a different cut than the user's video files. A constant shift, or a single stretch, often does not fix them.
- Start with the most obvious source for that show, check it against section 2, and work through it with the user as a guided example for that show. Do not assume a fix that worked for one show applies to the next.
- If the first source does not check out, try another source / pack for the same show (for example a "resynced" / "re-timed" pack on the same site). A pack is a good candidate if its first cue lands within about a second of the embedded subtitle timing for that episode (see section 2), its cue count matches the unsynced file, and its text matches cue-for-cue in order.
- Do not trust a resynced pack blindly, even when its first cue is right. One pack was found to be systematically early by different amounts per chunk (about 0.8s in the first chunk, about 3s in the middle chunk, about 1-1.4s in the last chunk), which only showed up as a cue appearing during a long silence near a chunk boundary. Always check anchors in every chunk, especially the first cue after a long silence, and correct with section 4 if any chunk is off by more than about 1 second.
- One file in a pack may be in a different format (e.g. .ass instead of .srt). Convert it, do not drop it. See section 5.
- Keep the original files as a reference, but use the source that checks out as the working source.

## 2. Verify the video is complete, using its embedded subtitles

- Do not assume the video is missing its opening, or that it is bad, from the subtitle timing alone.
- Extract the embedded subtitle stream(s) with ffprobe / ffmpeg and read their timings:
  - `ffprobe` the file to list streams: video, audio tracks (note language and order), subtitle tracks.
  - Extract the main embedded subtitle track (usually the first full .ass track) to a local file.
- Ground truth for an episode is: first embedded cue time, last dialogue cue time, total duration, and total cue count.
- If the embedded first cue is near the start of the file and the last cue is near the end, the video is complete. The downloaded subtitles are the problem, not the video.

## 3. ffsubsync, local install

- Use a local ffsubsync install (same engine as the web front-end, with more options), not the web version for batch work. Example: a venv with `ffsubsync` 0.5.1 and system ffmpeg/ffprobe.
- Useful options:
  - `--reference-stream a:0` = first audio track, `a:1` = second audio track. Audio-track numbering is audio-relative, not absolute stream index. The default is the first audio track.
  - `--max-offset-seconds N` — default is 60. Raise it when the offset is larger (offsets of 100-400 seconds have been seen).
  - `--no-fix-framerate` — use when no framerate stretch is expected; a wrong scale makes things worse.
  - `--split-penalty` — alass-style piecewise alignment. Do not trust it blindly: with the default cost it can over-split (20+ segments on one episode, worse score, cues piled up within seconds of each other). Always validate its output against section 2 ground truth.
  - A subtitle file can also be used as the reference instead of audio/video: `ffsubsync reference.srt -i unsynced.srt -o out.srt`.
- A single global ffsubsync run (audio or subtitle reference) can fail when the source timing has inserted gaps that the video does not have. That is a sign to use section 4, not to keep re-running the same command with different tracks.

## 4. Systematic alignment when a single offset does not work

A single ffsubsync offset can hide a mid-episode edit difference: if
the source's cut has a commercial break of a different length than the
video's, everything after the break is off by the difference, while
everything before it fits. For example, a source break of ~8s against
a video break of ~18s leaves the whole second half ~10s early, and a
single offset looks right. It was
invisible to checks that only looked at reference cues that exist,
because the misplaced cues sat in a long silence with nothing to check
against — and the alignment step then hid it further by snapping
coincidental cue pairs together. Detect it BEFORE aligning: run
`check_offsets.py` (next to this skill file) on the ffsubsync output
against the embedded reference. It finds the best offset per 60s
window; a file timed for the same cut has the same offset in every
window, and a flip between windows means a mid-episode edit
difference. If it flags, split and fit each segment separately:

1. Split the source subtitle file at its own large silent gaps. A gap is "large" when it is far above the file's normal gaps (e.g. 140-150 seconds when all other gaps are under 20 seconds). The number of segments comes from the file, not from a guess. For a break-length difference, the split point is the large gap at the break: cues before it keep the global offset, cues after it get the segment offset (for example, +10s, fitted by ffsubsync against the embedded reference with scale 1.000).
2. Align each segment separately, single offset, no stretch, against the embedded-subtitle reference for that time window.
3. Validate each segment: its first cue should land within about a second of the embedded reference, its offset should be constant across the segment, no cue should go negative or out of order. Re-run `check_offsets.py` on the reassembled file — it must report a consistent offset across all windows.
4. Only then reassemble the segments in order and validate the whole file (section 6).
5. Repeat per episode. Do not assume one episode's gap positions or offsets apply to another episode, even in the same show. (Another episode from the same source had no flip at all, so check every episode.)

The asymmetry that makes the check work: the reference language can
legitimately have cues with no counterpart in the synced language (it
translates on-screen text, which the other language needs no subtitles
for), and the synced language can have short interjections with no
counterpart either — a single unmatched cue is fine. But a whole window
whose best offset moved is not, and synced cues running ahead of the
reference during a long silence are never right: check those first.

## 5. Converting embedded subtitles to .srt for Jellyfin dual subtitles

- Jellyfin dual subtitles need both subtitle files in .srt.
- Yes, embedded .srt tracks are possible: an MKV can contain a subtitle track with codec `subrip` / `srt`. If the embedded track is already .srt, just extract it with `ffmpeg -map 0:<stream> -c copy out.srt` — no conversion is needed.
- If the embedded track is .ass, extract it with ffmpeg, then convert by parsing the .ass Dialogue lines directly — do not use a naive ffmpeg .ass-to-.srt conversion for a full track, it can add formatting tags. `convert_ass.py` next to this skill file implements this section (`python3 convert_ass.py <in.ass> <out.srt>`): it keeps the dialogue/song styles, drops drawing and dot-sweep cues, joins letter stacks and clusters, dedupes, merges, cleans up, and writes UTF-8 with a BOM.
- If the embedded track is image-based (PGS / `hdmv_pgs_subtitle`, or VobSub), there is no text to extract — converting it would need OCR, which is a different job. Check the codec with ffprobe first, then stop and work through it with the user before attempting anything. Do not guess at an OCR route on your own.
- Keep only real dialogue/song styles (main dialogue, overlap, opening/ending song). Exclude typesetting/sign styles: a full .ass track can contain thousands of sign-drawing lines that .srt cannot represent, and they will pollute the output. `convert_ass.py` has a `--keep-signs` flag to keep the Signs style if you want sign translations — off by default, and note the sign lines are repeated per frame as the sign moves, so they arrive as many tiny cues (they collapse a lot after dedupe/merge, but they are still extra lines with no on-screen position in .srt; in .ass they render at the sign's position, which is the right format for them).
- Strip .ass formatting from the kept text: `{...}` override tags, `\N` to a newline, and any leftover HTML/font tags.
- Drop karaoke-effect cues, even when they are in a kept style: an opening/ending song style can contain vector-drawing cues (`\p1` with drawing coordinates) and dot-sweep cues (a long run of dots used as a karaoke wipe). Check the RAW Dialogue line for a `\p` drawing-mode tag BEFORE stripping the `{...}` override tags — stripping first deletes the `\p1` marker and leaves bare coordinates as plain text, which is exactly how a batch of them can slip through (dozens of drawing cues in one episode's opening, showing as pages of numbers). After stripping, those have no readable words — only drawing commands or only dots/punctuation — and they show up in Jellyfin as garbage. Some episodes have just a couple of such cues in the opening. Scan every converted .srt for cues whose text is only dots/punctuation, starts with a drawing move (`m` followed by a number), or is mostly numeric tokens (coordinate soup), and remove them before uploading.
- Merge overlapping same-text cues: song styles often repeat one line as several overlapping cues (karaoke syllable timing), which re-displays the identical line many times. Merge consecutive cues with identical text whose next start is at or before the previous end into one cue spanning earliest start to latest end.
- Same-time letter stacks: a stylized line (for example a mumbled line) can be typeset in the source as one Dialogue line per character, all at identical times and positioned across the screen. Stripping the positioning leaves many one-character cues at the same time, which a player shows one at a time instead of the whole line — and dedupe can eat repeated letters, so the line comes out with letters missing. When several cues share the exact same start and end, join them into one cue with their texts concatenated in screen order (by horizontal position, or file order when positions increase left to right), and do it BEFORE deduping. (Found Dec 3, 2026: a 29-character line arrived as 17 one-character cues, the rest lost to dedupe.)
- Sort cues by start time, renumber from 1, write UTF-8 .srt with a UTF-8 BOM at the start. The BOM matters: without it, a player can misdetect the encoding of a mostly-ASCII English file and garble its few accented characters, while Japanese files are detected fine because they are almost all non-ASCII.
- The same direct-parse conversion works for a standalone .ass file from a subtitle pack.

## 5b. Do not sync one language's subtitles to the other's timings

- For dual subtitles, each language should be synced to the video/audio independently, not to each other.
- English and Japanese cues will naturally appear/disappear at slightly different times, because the two languages split lines differently, have different word counts, and are timed to speech in their own language. Cue counts usually do not match (for example, ~300 cues in one language and ~350 in the other), and there is no reliable 1:1 mapping between them.
- Syncing English cue timings to Japanese cue timings (for example with ffsubsync using the Japanese file as reference) would at best find a near-zero global offset, since both are already synced to the video. Forcing a per-cue snap would distort English durations: some cues would become too short to read, others would linger too long, and cues that cover two cues in the other language have no clean match.
- Leave both files as they are if both check out against the video. Only consider snapping if the user explicitly wants the two tracks to appear/disappear together for reading practice, and warn them about the readability trade-off first.
- A tested middle ground: align STARTS only, for cue pairs whose starts are within 0.5s of each other — set both starts to the earlier of the two. Match greedily by smallest start difference, each cue used at most once; pairs further apart are left alone. If moving a start earlier would overlap the previous cue in the same file, trim that previous cue's end to the new start instead of skipping the pair — unless the trim would leave the previous cue shorter than 1.0s, in which case skip the pair entirely. 1.0s is a readability floor, not just a non-zero guard: a 0.1s floor lets the trim cut a long overlapping line down to a fraction of a second (JJK S1E09: a 5.5s line was cut to 0.38s and became invisible at 0:29), so the pair is skipped and the starts stay up to 0.5s apart instead. The guiding rule throughout is to only ever extend a cue, never shrink one: starts move to the earlier time, ends to the later time.
- Ends: align ENDS the same way, mirrored — match cues by end time, greedily by smallest difference within 0.5s, each cue once, and set both ends to the LATER end so neither line is cut short and both vanish together. If the later end would run past the next cue in the same file, clamp the extension to that next cue's start instead (extend as far as possible without overlapping). In one test run: 198 end pairs, 183 fully aligned, 15 clamped. Both alignment steps are in `align_pair.py` next to this skill file: `python3 align_pair.py <a.srt> <b.srt> <out-a.srt> <out-b.srt> [--threshold 0.5]`. It reports pair count, trims, and validation problems (note: a few overlaps can pre-exist in the source files — check whether the script introduced them or they were already there before blaming the alignment).
- Bounce fix, same episode: in a dual-subtitle display the bottom track disappearing briefly makes the top line drop down and bounce back up. After aligning, bridge small gaps in the BOTTOM track only: where two consecutive bottom cues have a gap of 0.5s or less and a top-track cue spans the whole gap, extend the earlier cue's end to the next cue's start. Gaps with nothing above them are left alone, and the top track is never bridged (its gaps cannot move the bottom line). In the test episode this bridged 137 gaps, median 0.054s, max 0.458s. Enabled in the script with `--bridge-a` (file A is the bottom track).
- Top-end trim: a bottom cue that starts with a different line count than the previous bottom cue changes the whole block's height, so the top line jumps — and if that happens just before the top cue ends, the jump is followed almost immediately by the top line vanishing. Fix: cut the top cue's end back to that bottom cue's start, so the old pair vanishes together and the new bottom cue starts alone. Only when the top cue still keeps at least 1.0s of display time. This is the one deliberate exception to the extend-only rule: a line that has been up for seconds loses nothing readable in its last fraction of a second, while delaying the bottom cue's start instead would make a line appear late, and starts matter more than ends. In one test run: 4 top ends trimmed (cuts 0.04–0.25s, top cues 1.7–3.3s long). Enabled with `--trim-b-ends` (file B is the top track). The mirror case (bottom cue starting just after the top cue ends) needs no fix: the bottom line does not move when the top one disappears.
- Silence close (experimental — added Dec 3, 2026; first tried on JJK S1 E05): end alignment only pairs ends within 0.5s, so a pair whose ends differ by more than that keeps its staggered vanish. For start-matched pairs still apart after end alignment, close them together when both tracks are quiet for at least 1.0s after the later end — no cue starts in either file in that window. The quiet ahead means there is nothing nearby to mismatch with, so the pair is the last thing before a pause. Extend the earlier end to the later end, clamped to that cue's next cue start as in end alignment, with no gap cap: a large gap usually means the early track already moved on, and the clamp stops the extension there, so the rule is self-limiting. In the test episode: 37 pairs passed the quiet test, 8 actually extended, max 0.79s — and the piece-by-piece pattern (one long top line spanning several bottom cues) is untouched because there is only ~0.5s of quiet after it. Enabled with `--close-silent 1.0`. Earlier episodes were aligned without it and are not backfilled until the rule settles.

## 5c. Why .srt, and what it gives up

- This workflow uses .srt for both tracks, deliberately. .srt is plain text with start/end times and nothing else — no fonts, no colors, no positions. That is a limitation and a feature: every player renders it the same way, both tracks stack predictably (one above the other), and there is nothing in the file that can fight the player's layout.
- What .srt cannot do:
  - Position a line anywhere except the player's subtitle area (no `\pos`, no top-of-screen lines).
  - Distinguish two speakers talking at once except by showing both lines stacked — when two lines overlap in time, the player shows them one above the other, and which one is on top depends on the player, not the file.
  - Carry per-line styling (a second speaker in a different color, a sign translation in a different font) — all lines in a track look the same.
  - Carry sign translations at the sign's on-screen location (see the Signs note in section 5).
  - Render karaoke timing, per-character placement, or any typesetting.
- .ass can do all of that — it is a full typesetting format. But two separate .ass tracks do not compose: each track positions its lines absolutely, so the two tracks' lines land on top of each other instead of stacking. Tested Dec 6, 2026 (one episode, both tracks as .ass with original styles and positions kept): the player overlaid the lines on top of each other, which is worse than .srt.
- The only proper way to use .ass for dual subtitles would be to manually stitch both languages into a single .ass file — one track, with the two languages given distinct styles and explicit vertical positions so they never collide (for example, one language anchored above the other, each with its own color/font), and the overlapping-dialogue and sign lines laid out by hand. That has real potential, and it could lead to more compatibility, not less: a single stitched track does not need the player to support two simultaneous subtitle tracks at all — it works anywhere .ass styling renders. But it is a different project from this one: it needs a combined renderer/builder, a layout decision per scene type, and its own testing. It is out of scope for this skill — this skill stays with .srt, where the alignment rules in section 5b are the lever for readability.

## 6. Text cleanup preferences

- Trailing `➡` (continuation marker, "this sentence continues into the next cue"): strip it. It is in the source, it is not a Jellyfin bug, and removing it loses no words.
- `＜` `＞` (single angle brackets, used for narration/monologue): replace with `《` `》` (double angle brackets). Single `＜` looks like the kana `く`, so the double brackets read more clearly for narration.
- Keep `《` `》` as-is.
- Apply the same cleanup to every episode in a show, so the set is consistent. Keep the uncleaned source files locally as reference.

## 7. Naming and uploading

- Output names: `<episode filename minus .mkv>.ja.srt` for Japanese, `.en.srt` for English.
- Upload the finished files to your home server, next to the episode files, and verify by fetching them back and checking the first cue and the content matches.
- The exact upload steps depend on your server — adapt this section to however your server takes files (web UI, API, SFTP, or a mounted share).

## 8. Validation checklist before telling the user an episode is done

- Run `check_offsets.py` on the ffsubsync output against the embedded reference BEFORE aligning: the offset must be consistent across all windows. A flip means a mid-episode edit difference — fix it with section 4, do not align first.
- Cue count matches the source file.
- First cue within about a second of the embedded reference; last cue in a sane range for the episode duration.
- No negative start times, no cues out of order, no overlapping pile-up of many cues within a few seconds.
- The file fetched back from the server matches the local file's first cue and content.
- Report only cue numbers and timestamps, never plot or dialogue content.

## 9. Cleanup

- Delete downloaded .mkv files after uploads are verified.
- Delete token files in /tmp (login/token files) at the end of the job. Never copy passwords or tokens into memory, notes, or this skill file.
- Keep the synced .srt files locally only until uploads are verified.
