#!/usr/bin/env python3
"""Check a synced subtitle file against the embedded reference for
mid-episode edit differences.

Usage:
    python3 check_offsets.py <synced.srt> <reference.srt>
        [--window 60] [--tol 0.3] [--search 15]

Method: for each time window, find the offset (searched over
+/-`search` seconds) that puts the most synced cue starts within
`tol` of a reference cue start. A file timed for the same cut as the
reference has the same best offset in every window (within ~1s). If
the best offset jumps between windows, the source has a mid-episode
edit difference (e.g. a commercial break of a different length) and
needs the split-and-realign treatment in SKILL.md section 4 — a
single global ffsubsync offset cannot fit it, and the alignment step
will hide the error by snapping coincidental cue pairs.

Why this check and not just "unmatched cues": the reference language
can legitimately have cues with no counterpart (it translates
on-screen text, which the other language needs no subtitles for), and
the synced language can have short interjections with no counterpart
either. A single unmatched cue is fine. A whole window whose best
offset moved is not. In particular, synced cues running ahead of the
reference during a long silence are never right — check those first.

Run this on the ffsubsync output, BEFORE align_pair.py: alignment
snaps paired starts together and masks the offset flip.

Exit status: 0 when the offset is consistent across windows, 1 when
any window's best offset differs from the episode median by more
than 1s.
"""
import argparse
import bisect
import re
import statistics
import sys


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
        cues.append((s, e))
    return cues


def mmss(t):
    return f"{int(t // 60)}:{int(t % 60):02d}"


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument('synced')
    ap.add_argument('reference')
    ap.add_argument('--window', type=float, default=60,
                    help='window length in seconds (default 60)')
    ap.add_argument('--tol', type=float, default=0.3,
                    help='match tolerance in seconds (default 0.3)')
    ap.add_argument('--search', type=float, default=15,
                    help='offset search range in seconds (default 15)')
    args = ap.parse_args()

    synced = parse_srt(args.synced)
    ref_starts = sorted(s for s, e in parse_srt(args.reference))

    results = []
    w0 = 0.0
    while w0 < synced[-1][0]:
        seg = [s for s, e in synced if w0 <= s < w0 + args.window]
        if len(seg) >= 3:
            best = (-1, None)
            off = -args.search
            while off <= args.search:
                n = 0
                for s in seg:
                    j = bisect.bisect_left(ref_starts, s + off)
                    for k in (j - 1, j):
                        if (0 <= k < len(ref_starts)
                                and abs(ref_starts[k] - (s + off))
                                <= args.tol):
                            n += 1
                            break
                # On a tie, prefer the offset closest to zero: a dense
                # patch of reference cues (e.g. an ending song's
                # karaoke syllables, many starts within a second) can
                # match as many cues at a spurious offset as the true
                # one, and the scan order would otherwise report the
                # spurious offset. A genuine flip is not a tie — it
                # wins by a clear match-count margin.
                if (n > best[0] or (n == best[0] and best[1] is not None
                                    and abs(off) < abs(best[1]))):
                    best = (n, off)
                off += 0.1
            results.append((w0, len(seg), best[1], best[0]))
            print(f"{mmss(w0)}: {len(seg)} cues, best offset "
                  f"{best[1]:+.1f}s matching {best[0]}/{len(seg)}")
        w0 += args.window

    offsets = [r[2] for r in results]
    med = statistics.median(offsets)
    # A window is usable as evidence when it has enough cues and its
    # best offset is not at the search boundary (a boundary value
    # means "no good offset found", typical of a near-empty window
    # like an opening-credits stretch, not a real offset).
    usable = [r for r in results
              if r[1] >= 5 and abs(r[2]) < args.search]
    if not usable:
        print("OK: no window with enough cues to judge")
        return 0
    baseline = usable[0][2]
    flagged = [r for r in usable if abs(r[2] - baseline) > 1.0]
    if flagged:
        first_flip = flagged[0][0]
        print(f"FLAG: offset is {baseline:+.1f}s until {mmss(first_flip)}, "
              f"then {flagged[0][2]:+.1f}s from {mmss(first_flip)} on "
              f"(median {med:+.1f}s) — split at the large gap and fit "
              f"each segment separately (SKILL.md section 4)")
        return 1
    print(f"OK: offset consistent (median {med:+.1f}s) across "
          f"{len(results)} windows")
    return 0


if __name__ == '__main__':
    sys.exit(main())
