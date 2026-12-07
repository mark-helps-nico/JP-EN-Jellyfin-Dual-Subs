#!/usr/bin/env python3
"""Align two subtitle tracks so paired cues start together.

Usage:
    python3 align_pair.py <ja.srt> <en.srt> <out-ja.srt> <out-en.srt> [--threshold 0.5]

Method:
- Match cues across the two files by start time, greedily by smallest
  absolute difference, each cue used at most once.
- For each matched pair whose starts are within `threshold` seconds
  (default 0.5), set both starts to the earlier of the two.
- If moving a start earlier would overlap the previous cue in the same
  file, trim that previous cue's end to the new start instead of
  skipping the pair — unless the trim would leave the previous cue
  shorter than 1.0s, in which case the pair is skipped entirely.
  1.0s is a readability floor, not just a non-zero guard: a lower
  floor lets the trim cut a long overlapping line down to a
  fraction of a second (JJK S1E09: a 5.5s line was cut to 0.38s
  and became invisible), so the pair is skipped and the starts
  stay up to 0.5s apart instead.
- Pairs further apart than the threshold are left alone. The guiding
  rule throughout is to only ever extend a cue, never shrink one:
  starts move to the earlier time, ends to the later time.
- Ends are aligned the same way, mirrored: match cues by end time,
  greedily by smallest difference within the threshold, each cue once,
  and set both ends to the LATER end, so neither line is cut short and
  both vanish together. If the later end would run past the next cue
  in the same file, clamp the extension to that next cue's start
  instead (extend as far as possible without overlapping).
- Top-end trim (--trim-b-ends): a bottom-track cue that starts with a
  different line count than the previous bottom cue changes the height
  of the whole subtitle block, so the top line jumps — and if that
  happens just before the top cue ends, the jump is followed almost
  immediately by the top line vanishing, a double movement. For a top
  cue whose end falls within the threshold after such a bottom cue
  start, cut the top cue's end back to that bottom cue's start, so the
  old pair vanishes together and the new bottom cue starts alone.
  Only ever applied when the top cue still keeps at least 1.0s of
  display time (in one test run the top cues were 1.7–3.3s long, the
  cuts 0.04–0.25s). This deliberately shortens a cue — the one
  exception to the extend-only rule — because a line that has been up
  for seconds loses nothing readable in its last fraction of a second,
  while delaying the bottom cue's start instead would make a line
  appear late, and starts matter more than ends. In one test run: 4 top ends
  trimmed. The mirror case (bottom cue starting just after the top
  cue ends) needs no fix: the bottom line does not move when the top
  one disappears.
- Optional bridging (--bridge-a): after alignment, close small gaps in
  file A (the bottom track) when a cue in file B spans the gap. In a
  dual-subtitle display the bottom line disappearing briefly makes the
  top line drop down and bounce back up; bridging the gap (extend the
  previous cue's end to the next cue's start) keeps the bottom line
  present so the top line stays steady. Only gaps up to the threshold
  (default 0.5s) are bridged, and only when file B has a cue active
  across the whole gap — gaps with nothing above them are left alone,
  and the top track is never bridged (its gaps cannot move the bottom
  line). In one test run: 137 gaps bridged, median gap
  0.125s.
- Silence close (--close-silent SECONDS): for start-matched pairs whose
  ends still differ by more than the threshold (end alignment left them
  alone), close them together when both tracks are quiet for at least
  SECONDS after the later end — no cue starts in either file in that
  window. The quiet ahead means there is nothing nearby to mismatch
  with, so the pair is the last thing before a pause. Extend the
  earlier end to the later end, clamped to that cue's next cue start
  as in end alignment. No gap cap: a large gap usually means the early
  track already moved on to its next line, and the clamp stops the
  extension there, so the rule is self-limiting. In one test run on a
  real episode: 37 pairs passed the quiet test, 8 actually extended,
  max 0.79s. (Experimental — added Dec 3, 2026; earlier episodes were
  aligned without it and are not backfilled until the rule settles.)
- Validates the outputs (ordered, start < end) and reports counts.

Both files are written as UTF-8 with a BOM.
"""
import re
import sys
import argparse


def parse_srt(path):
    txt = open(path, encoding='utf-8-sig', errors='replace').read()
    cues = []
    for block in txt.strip().split('\n\n'):
        lines = block.strip().splitlines()
        if len(lines) < 2:
            continue
        m = re.match(r'(\d\d):(\d\d):(\d\d),(\d\d\d) --> '
                     r'(\d\d):(\d\d):(\d\d),(\d\d\d)', lines[1])
        if not m:
            continue
        s = (int(m.group(1)) * 3600 + int(m.group(2)) * 60
             + int(m.group(3)) + int(m.group(4)) / 1000)
        e = (int(m.group(5)) * 3600 + int(m.group(6)) * 60
             + int(m.group(7)) + int(m.group(8)) / 1000)
        cues.append([s, e, '\n'.join(lines[2:])])
    return cues


def srt_t(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(cues, path):
    out = []
    for i, (s, e, t) in enumerate(cues, 1):
        out.append(f"{i}\n{srt_t(s)} --> {srt_t(e)}\n{t}\n")
    open(path, 'w', encoding='utf-8-sig').write('\n'.join(out))


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('file_a')
    ap.add_argument('file_b')
    ap.add_argument('out_a')
    ap.add_argument('out_b')
    ap.add_argument('--threshold', type=float, default=0.5,
                    help='max start-time gap to align (seconds)')
    ap.add_argument('--bridge-a', action='store_true',
                    help='bridge small gaps in file A when a cue in '
                         'file B spans the gap (see module docstring)')
    ap.add_argument('--trim-b-ends', action='store_true',
                    help='cut file B ends back to a file A cue start '
                         'when that A cue starts within the threshold '
                         'before the B end with a different line count '
                         'than the previous A cue (see module docstring)')
    ap.add_argument('--bridge-threshold', type=float, default=None,
                    help='max gap to bridge (seconds); defaults to '
                         '--threshold')
    ap.add_argument('--close-silent', type=float, default=None,
                    metavar='SECONDS',
                    help='close start-matched pairs whose ends differ '
                         'by more than --threshold when both tracks are '
                         'quiet for at least SECONDS after the later end '
                         '(see module docstring)')
    args = ap.parse_args()

    a = parse_srt(args.file_a)
    b = parse_srt(args.file_b)

    # Greedy matching by smallest |start difference|, each cue once.
    import bisect
    b_starts = [x[0] for x in b]
    pairs = []
    for i, (s, e, t) in enumerate(a):
        j = bisect.bisect_left(b_starts, s)
        for k in (j - 1, j):
            if 0 <= k < len(b):
                d = abs(s - b[k][0])
                if d <= args.threshold:
                    pairs.append((d, i, k))
    pairs.sort()
    used_a, used_b, chosen = set(), set(), []
    for d, i, k in pairs:
        if i in used_a or k in used_b:
            continue
        used_a.add(i)
        used_b.add(k)
        chosen.append((i, k))

    # Apply: both starts to the earlier; trim the previous cue's end
    # in the same file if the earlier start would overlap it.
    # Never gut a cue: if trimming would leave the previous cue
    # shorter than MIN_DUR, skip the pair entirely instead. MIN_DUR
    # is a readability floor (1.0s), not just a non-zero guard: a
    # 0.1s floor still lets the trim cut a long overlapping line
    # down to a fraction of a second (JJK S1E09: the "button" line
    # was cut from 5.5s to 0.38s and became invisible), so the
    # pair is skipped and the starts stay up to 0.5s apart instead.
    MIN_DUR = 1.0
    a2 = [list(c) for c in a]
    b2 = [list(c) for c in b]
    trims = []
    skipped = 0
    for i, k in chosen:
        ns = min(a[i][0], b[k][0])
        ok = True
        for arr, idx in ((a2, i), (b2, k)):
            if (idx > 0 and ns < arr[idx - 1][1]
                    and ns - arr[idx - 1][0] < MIN_DUR):
                ok = False
        if not ok:
            skipped += 1
            continue
        for arr, idx in ((a2, i), (b2, k)):
            if idx > 0 and ns < arr[idx - 1][1]:
                trims.append(arr[idx - 1][1] - ns)
                arr[idx - 1][1] = ns
        a2[i][0] = ns
        b2[k][0] = ns
    if skipped:
        print(f'skipped {skipped} pairs (trim would destroy a cue)')

    # Align ENDS the same way, mirrored: paired cues whose ends are
    # within the threshold both close at the LATER end, so neither
    # line is cut short. Only ever extend: if the later end would run
    # past the next cue in the same file, clamp the extension to that
    # next cue's start.
    b_ends = [x[1] for x in b2]
    end_pairs = []
    for i, (s, e, t) in enumerate(a2):
        j = bisect.bisect_left(b_ends, e)
        for k in (j - 1, j):
            if 0 <= k < len(b2):
                d = abs(e - b2[k][1])
                if d <= args.threshold:
                    end_pairs.append((d, i, k))
    end_pairs.sort()
    used_a, used_b, chosen_ends = set(), set(), []
    for d, i, k in end_pairs:
        if i in used_a or k in used_b:
            continue
        used_a.add(i)
        used_b.add(k)
        chosen_ends.append((i, k))
    end_full = end_part = 0
    for i, k in chosen_ends:
        ne = max(a2[i][1], b2[k][1])
        for arr, idx in ((a2, i), (b2, k)):
            if arr[idx][1] < ne:
                nxt = arr[idx + 1][0] if idx + 1 < len(arr) else None
                new_end = ne if nxt is None else min(ne, nxt)
                if new_end > arr[idx][1]:
                    arr[idx][1] = new_end
        if (abs(a2[i][1] - ne) < 0.001
                and abs(b2[k][1] - ne) < 0.001):
            end_full += 1
        else:
            end_part += 1
    print(f'end pairs within {args.threshold}s: {len(chosen_ends)}, '
          f'fully aligned: {end_full}, clamped to next cue: {end_part}')

    # Optional silence close: for start-matched pairs whose ends still
    # differ by more than the threshold (end alignment left them
    # alone), close them together when both tracks are quiet for at
    # least `close_silent` seconds after the later end — no cue starts
    # in either file in that window. The quiet ahead means there is
    # nothing nearby to mismatch with, so the pair is the last thing
    # before a pause. Extend the earlier end to the later end, clamped
    # to that cue's next cue start as in end alignment. No gap cap: a
    # large gap usually means the early track already moved on, and the
    # clamp stops the extension at its next cue.
    if args.close_silent is not None:
        all_starts = sorted([c[0] for c in a2] + [c[0] for c in b2])
        closed = []
        for i, k in chosen:
            if abs(a2[i][1] - b2[k][1]) <= args.threshold:
                continue
            late = max(a2[i][1], b2[k][1])
            j = bisect.bisect_right(all_starts, late)
            quiet = (all_starts[j] - late if j < len(all_starts)
                     else float('inf'))
            if quiet < args.close_silent:
                continue
            for arr, idx in ((a2, i), (b2, k)):
                if arr[idx][1] < late:
                    nxt = arr[idx + 1][0] if idx + 1 < len(arr) else None
                    new_end = late if nxt is None else min(late, nxt)
                    if new_end > arr[idx][1]:
                        closed.append(new_end - arr[idx][1])
                        arr[idx][1] = new_end
        if closed:
            closed.sort()
            print(f'closed {len(closed)} pairs with >= '
                  f'{args.close_silent}s quiet ahead, max '
                  f'{closed[-1]:.3f}s')
        else:
            print('closed 0 pairs with quiet ahead')

    # Optional top-end trim: a file A cue that starts with a different
    # line count than the previous A cue changes the block height, so
    # the file B line jumps; if that happens just before a B cue ends,
    # the jump is followed almost immediately by the B line vanishing.
    # Cut the B cue's end back to that A cue's start so the old pair
    # vanishes together. Only when the B cue still keeps at least
    # MIN_B_DUR of display time — this is the one deliberate exception
    # to the extend-only rule (see module docstring).
    if args.trim_b_ends:
        MIN_B_DUR = 1.0
        trimmed = []
        for k, (s, e, t) in enumerate(b2):
            target = None
            for n in range(1, len(a2)):
                astart = a2[n][0]
                if astart >= e:
                    break
                if (astart > e - args.threshold
                        and a2[n][2].count('\n')
                        != a2[n - 1][2].count('\n')):
                    target = astart
                    break
            if target is not None and target - s >= MIN_B_DUR:
                trimmed.append(e - target)
                b2[k][1] = target
        if trimmed:
            trimmed.sort()
            print(f'trimmed {len(trimmed)} file B ends to the next '
                  f'file A start, max {trimmed[-1]:.3f}s')
        else:
            print('trimmed 0 file B ends')

    # Optional bridging: close small gaps in file A (bottom track)
    # when a cue in file B spans the gap. Runs before validation so
    # the final files are what gets checked.
    if args.bridge_a:
        bth = (args.bridge_threshold if args.bridge_threshold is not None
               else args.threshold)
        bridged = []
        for n in range(1, len(a2)):
            gs = a2[n - 1][1]
            ge = a2[n][0]
            gap = ge - gs
            if 0 < gap <= bth and any(s <= gs and e >= ge for s, e, _ in b2):
                a2[n - 1][1] = ge
                bridged.append(gap)
        if bridged:
            bridged.sort()
            print(f'bridged {len(bridged)} gaps in {args.out_a}, '
                  f'median {bridged[len(bridged) // 2]:.3f}s, '
                  f'max {bridged[-1]:.3f}s')
        else:
            print(f'bridged 0 gaps in {args.out_a}')

    # Validate.
    problems = 0
    for name, cues in ((args.out_a, a2), (args.out_b, b2)):
        for n, (s, e, t) in enumerate(cues):
            if s >= e:
                print(f'{name}: cue {n + 1} start >= end')
                problems += 1
            if n > 0 and s < cues[n - 1][1] - 0.001:
                print(f'{name}: cue {n + 1} overlaps previous '
                      f'({s:.3f} < {cues[n - 1][1]:.3f})')
                problems += 1

    write_srt(a2, args.out_a)
    write_srt(b2, args.out_b)
    print(f'pairs within {args.threshold}s: {len(chosen)} '
          f'of {len(a)} / {len(b)} cues')
    print(f'previous ends trimmed: {len(trims)}'
          + (f', max {max(trims):.3f}s, '
             f'median {sorted(trims)[len(trims) // 2]:.3f}s'
             if trims else ''))
    print(f'validation problems: {problems}')
    print(f'wrote {args.out_a} ({len(a2)} cues), '
          f'{args.out_b} ({len(b2)} cues)')


if __name__ == '__main__':
    main()
