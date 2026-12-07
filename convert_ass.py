#!/usr/bin/env python3
"""Convert embedded ASS (stream 4, Full Subtitles) to SRT per subtitle-sync skill sec 5.
Usage: python3 convert_ass.py <in.ass> <out.srt> [--keep-signs]
- Keeps Default/OP1/ED1/OP2/ED2/Alt/Cursed; excludes Signs/Eyecatch.
- --keep-signs: also keep the Signs style (sign translations). Off by
  default: sign lines are repeated per frame as the sign moves across
  the screen, so keeping them floods the SRT with hundreds of tiny
  cues and they have no on-screen position in SRT. In ASS they render
  at the sign's position, which is the right format for them.
- Drops karaoke-effect cues: checks RAW Dialogue line for \\p before stripping tags.
- Drops dot-sweep / dot-only / drawing-move / numeric-soup cues.
- Joins same-time letter stacks (identical start+end) in screen order BEFORE deduping.
- Joins near-time letter clusters: some song styles typeset one Dialogue
  line per letter, each spanning the whole line with start/end jittered
  by ~0.3s and two render layers per letter. Those cluster by start time,
  dedupe layers by (pos_x, text), order by \pos x, and re-insert word
  spaces from the \pos gaps (see join_letter_clusters).
- Dedupes identical cues; merges overlapping same-text cues.
- Strips trailing arrow, replaces single angle brackets with double.
- Sorts by start, renumbers, writes UTF-8 with BOM.
"""
import re, sys, argparse

KEEP = {"Default", "OP1", "ED1", "OP2", "ED2", "ED2_full", "Insert2", "Alt", "Cursed"}
SONG = {"OP1", "OP2", "ED1", "ED2", "ED2_full", "Insert2"}

def ass_time(t):
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)

def srt_time(sec):
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

def is_garbage(text, has_pos=False):
    t = text.strip()
    if not t:
        return True
    # dot-only / punctuation-only — but a single character with a \pos is
    # a letter in a per-letter typeset song line (e.g. an apostrophe in
    # OP2), not garbage, so exempt it
    if not (has_pos and len(t) == 1) and re.fullmatch(r"[.\u2026\u00b7\u30fb\s\-~!?,;:\"'()\[\]{}]*", t):
        return True
    # dot sweep: long run of dots
    if re.search(r"\.{6,}|\u2026{2,}", t):
        return True
    # drawing move: starts with m followed by number
    if re.match(r"m\s*-?\d", t):
        return True
    # numeric soup: mostly numeric tokens
    toks = t.split()
    if toks and sum(1 for x in toks if re.fullmatch(r"-?\d+(\.\d+)?", x)) / len(toks) >= 0.8:
        return True
    return False

def join_letter_clusters(cues):
    """Join near-time single-letter song cues into whole lines.

    Some song styles typeset one Dialogue line per letter, each letter
    spanning the whole line with start/end jittered by ~0.3s and two
    render layers per letter, so the exact-time stack join cannot see
    them. Cluster single-character song cues by start time (chain gap
    <= 1.0s), dedupe layers by (pos_x, text), order by \\pos x, and
    re-insert word spaces from the \\pos gaps: a letter's advance is
    its smallest following gap anywhere in the file, and a following
    gap larger than that advance by >= half the largest such excess
    marks a word boundary. (Validated on JJK S1E14 OP2: excesses were
    exactly 0.0 within words and 13.6 at boundaries, and all 17 lines
    came out as valid words.) A comma absorbs the space into its own
    advance, so a space is added after a comma when missing.
    Returns (new_cues, n_clusters, n_letters).
    """
    from collections import defaultdict
    letters = [c for c in cues if c[5] in SONG and len(c[2]) == 1 and c[3] is not None]
    if len(letters) < 2:
        return cues, 0, 0
    rest = [c for c in cues if not (c[5] in SONG and len(c[2]) == 1 and c[3] is not None)]
    letters.sort(key=lambda c: (c[0], c[3]))
    clusters = []
    cur = [letters[0]]
    for c in letters[1:]:
        if c[0] - cur[-1][0] <= 1.0:
            cur.append(c)
        else:
            clusters.append(cur)
            cur = [c]
    clusters.append(cur)
    # per-letter base advance = smallest following gap in the file
    gaps = defaultdict(list)
    deduped_clusters = []
    for cl in clusters:
        seen = set()
        lets = []
        for c in sorted(cl, key=lambda c: c[3]):
            if (c[3], c[2]) in seen:
                continue
            seen.add((c[3], c[2]))
            lets.append(c)
        deduped_clusters.append(lets)
        for a, b in zip(lets, lets[1:]):
            gaps[a[2]].append(b[3] - a[3])
    base = {ch: min(v) for ch, v in gaps.items()}
    excess = [g - base[ch] for ch, v in gaps.items() for g in v]
    max_excess = max(excess) if excess else 0.0
    thresh = max_excess / 2.0 if max_excess >= 8.0 else float("inf")
    out = list(rest)
    n_clusters = 0
    n_letters = 0
    for cl, lets in zip(clusters, deduped_clusters):
        if len(cl) < 2 or len(lets) < 2:
            out.extend(cl)
            continue
        text = lets[0][2]
        for a, b in zip(lets, lets[1:]):
            if b[3] - a[3] - base.get(a[2], 0.0) >= thresh:
                text += " "
            text += b[2]
        text = re.sub(r",(\S)", r", \1", text)
        text = re.sub(r"\s+", " ", text).strip()
        s = min(c[0] for c in cl)
        e = max(c[1] for c in cl)
        out.append([s, e, text, None, min(c[4] for c in cl), cl[0][5]])
        n_clusters += 1
        n_letters += len(cl)
    out.sort(key=lambda c: (c[0], c[1], c[4]))
    return out, n_clusters, n_letters

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("inp")
    ap.add_argument("outp")
    ap.add_argument("--keep-signs", action="store_true",
                    help="also keep the Signs style (sign translations); off by default")
    args = ap.parse_args()
    inp, outp = args.inp, args.outp
    keep = KEEP | ({"Signs"} if args.keep_signs else set())
    cues = []  # (start, end, text, pos_x, order, style)
    dropped_p = dropped_dot = dropped_garbage = 0
    with open(inp, encoding="utf-8-sig", errors="replace") as f:
        for order, line in enumerate(f):
            line = line.rstrip("\n")
            if not line.startswith("Dialogue:"):
                continue
            # Dialogue: Layer, Start, End, Style, Name, ML, MR, MV, Effect, Text
            parts = line[len("Dialogue:"):].split(",", 9)
            if len(parts) < 10:
                continue
            start, end, style, raw_text = ass_time(parts[1].strip()), ass_time(parts[2].strip()), parts[3].strip(), parts[9]
            if style not in keep:
                continue
            # raw \p check BEFORE stripping tags
            if re.search(r"\\p\d", raw_text):
                dropped_p += 1
                continue
            # extract \pos x for letter-stack ordering
            m = re.search(r"\\pos\(([\d.]+),", raw_text)
            pos_x = float(m.group(1)) if m else None
            text = re.sub(r"\{[^}]*\}", "", raw_text)
            text = text.replace("\\N", "\n").replace("\\n", "\n")
            text = re.sub(r"<[^>]+>", "", text)
            text = text.strip()
            if is_garbage(text, has_pos=(pos_x is not None)):
                dropped_garbage += 1
                continue
            cues.append([start, end, text, pos_x, order, style])
    kept = len(cues)
    # dedupe identical (start,end,text) FIRST: the ASS has layer duplicates
    # (same line rendered twice, e.g. blur layer + border layer). Joining
    # before deduping would double them.
    seen0 = set()
    dd = []
    n_dup0 = 0
    for c in cues:
        k = (c[0], c[1], c[2])
        if k in seen0:
            n_dup0 += 1
            continue
        seen0.add(k)
        dd.append(c)
    cues = dd
    # join near-time per-letter song clusters (e.g. OP2) BEFORE the
    # exact-time stack join, which cannot see their jittered times
    cues, n_clusters, n_cluster_letters = join_letter_clusters(cues)
    # join same-time letter stacks BEFORE further deduping
    groups = {}
    for c in cues:
        groups.setdefault((c[0], c[1]), []).append(c)
    joined = []
    n_stacks = 0
    n_dup_groups = 0
    for (s, e), g in groups.items():
        if len(g) > 1:
            # identical texts at identical times = duplicate lines, keep one
            if len({c[2] for c in g}) == 1:
                n_dup_groups += 1
                joined.append(g[0])
                continue
            n_stacks += 1
            # screen order by \pos x when all have one, else file order
            if all(c[3] is not None for c in g):
                g.sort(key=lambda c: c[3])
            else:
                g.sort(key=lambda c: c[4])
            # single-character stacks join directly; word stacks join with a space
            sep = "" if all(len(c[2]) == 1 for c in g) else " "
            joined.append([s, e, sep.join(c[2] for c in g), None, g[0][4], g[0][5]])
        else:
            joined.append(g[0])
    # dedupe identical (start,end,text)
    seen = set()
    deduped = []
    n_dup = 0
    for c in joined:
        k = (c[0], c[1], c[2])
        if k in seen:
            n_dup += 1
            continue
        seen.add(k)
        deduped.append(c)
    # merge overlapping same-text cues
    deduped.sort(key=lambda c: (c[0], c[1], c[4]))
    merged = []
    n_merge = 0
    for c in deduped:
        if merged and merged[-1][2] == c[2] and c[0] <= merged[-1][1]:
            merged[-1][1] = max(merged[-1][1], c[1])
            n_merge += 1
        else:
            merged.append(list(c))
    # cleanup
    final = []
    for s, e, t, _, _, _ in merged:
        lines = [ln.rstrip("➡").rstrip() for ln in t.split("\n")]
        t = "\n".join(lines).replace("＜", "《").replace("＞", "》")
        final.append((s, e, t))
    final.sort(key=lambda c: c[0])
    with open(outp, "w", encoding="utf-8") as f:
        f.write("\ufeff")
        for i, (s, e, t) in enumerate(final, 1):
            f.write(f"{i}\n{srt_time(s)} --> {srt_time(e)}\n{t}\n\n")
    print(f"kept-style cues: {kept} (layer dupes removed pre-join: {n_dup0})")
    print(f"dropped \\p drawing: {dropped_p}")
    print(f"dropped garbage (dot/drawing/numeric): {dropped_garbage}")
    print(f"near-time letter clusters joined: {n_clusters} ({n_cluster_letters} letters)")
    print(f"same-time stacks joined: {n_stacks} (identical-text dup groups kept once: {n_dup_groups})")
    print(f"deduped: {n_dup}, merged overlapping same-text: {n_merge}")
    print(f"final cues: {len(final)}, first: {srt_time(final[0][0])}, last end: {srt_time(final[-1][1])}")

if __name__ == "__main__":
    main()
