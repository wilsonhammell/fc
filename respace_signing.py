#!/usr/bin/env python3
"""Spread the signing rows of a form the business cleaned itself.

    python respace_signing.py <named form.pdf> [-o out.pdf]

The business's own forms are taken as is - nothing printed moves - with one
exception (client, 2026-11-27): their signing blocks may be spread out. On
their Assignment of Life Insurance Policy the rows stood 32pt apart with
fields 18pt tall, and each row's boxes reached up over the captions of the
row above ("Signature fields too close together - needs more separation").

A form is named before it gets here, so its signing rows are known by their
fields: MemberN Name / Signature / SignDate, and the staff row after them.
Each row - its fields, the boxes and rules drawn round them, the captions
under them - moves down as one piece, just far enough to leave clear air
between the captions above and the boxes below. The room comes from the
paper the block already has: some of the space above its first row, and the
space under its last one, never past the next thing printed. Where that is
not enough for the whole of the air wanted, each gap gets its share of what
there is; a block is left tight only where there is no room at all.

The rows are drawn again as they were - the same lines and boxes, the same
words in the same size and weight - only lower. Fields keep their names and
sizes; a signature field keeps its appearance.
"""
import argparse
import os
import re
import sys

import pymupdf as fitz

import restyle_pdf as R

MEMBER = re.compile(r"^Member(\d+)(Name|Signature|SignDate)$")
STAFF = {"REQUESTUSER", "PRIMARY_SIGN_DATE", "StaffSignature", "REQUESTUSER_POSITION"}
AIR = 8.0          # wanted between a row's captions and the next row's boxes
ABOVE = 20.0       # kept clear under whatever is printed above the block
BELOW = 12.0       # and over whatever is printed under it


def signing_blocks(page):
    """The page's signing blocks: lists of rows, each row a list of widgets,
    top down. A block is member rows (and a staff row after them) set less
    than 60pt apart."""
    ws = [w for w in page.widgets()
          if MEMBER.match(w.field_name or "") or (w.field_name or "") in STAFF]
    # (by their feet: a row's fields stand on one line, but their tops vary -
    #  Guarantee's third Name field starts 8pt under its Signature field, and
    #  grouped by tops it was taken for a row of its own)
    ws.sort(key=lambda w: w.rect.y1)
    rows = []
    for w in ws:
        if rows and abs(w.rect.y1 - rows[-1][0].rect.y1) <= 5:
            rows[-1].append(w)
        else:
            rows.append([w])
    blocks = []
    for row in rows:
        if blocks and row[0].rect.y1 - blocks[-1][-1][0].rect.y1 < 60:
            blocks[-1].append(row)
        else:
            blocks.append([row])
    # a block is rows that are members' (one staff row may close it)
    return [b for b in blocks if len(b) >= 2
            and any(MEMBER.match(w.field_name) for r in b for w in r)]


def respace_page(page, fonts, said):
    moved = 0
    for block in reversed(signing_blocks(page)):
        moved += respace_block(page, block, fonts, said)
    return moved


def respace_block(page, block, fonts, said):
    x0 = min(w.rect.x0 for r in block for w in r) - 4
    x1 = max(w.rect.x1 for r in block for w in r) + 4
    tops = [min(w.rect.y0 for w in r) for r in block]
    bots = [max(w.rect.y1 for w in r) for r in block]
    # the captions under each row: words starting just under its fields
    spans = []
    for b in page.get_text("dict")["blocks"]:
        for line in b.get("lines", []):
            for s in line["spans"]:
                if s["text"].strip():
                    spans.append(s)
    caps = []
    for k in range(len(block)):
        under = [fitz.Rect(s["bbox"]) for s in spans
                 if bots[k] - 3 <= s["bbox"][1] <= bots[k] + 14
                 and x0 <= s["bbox"][0] <= x1]
        caps.append(max([r.y1 for r in under] + [bots[k]]))
    top, bottom = tops[0] - 3, caps[-1] + 1

    def row_of(y):
        """The row a thing at height y belongs to: the last one whose top is
        at or above it (a box edge a point over its field counts)."""
        k = max([j for j in range(len(block)) if tops[j] - 4 <= y] or [-1])
        return k if 0 <= k and y <= caps[k] + 1 else None

    # what is printed in the block, by row; anything else in its band stops it
    # (read off a copy of the page without its fields: their appearances -
    #  Guarantee's grey field borders - are listed with the printing, and
    #  drawn again as printing they came back as boxes round every field)
    bare = fitz.open("pdf", page.parent.tobytes())
    bare.xref_set_key(bare[page.number].xref, "Annots", "null")
    printed = bare[page.number].get_drawings()
    draws = [d for d in printed
             if top - 2 <= fitz.Rect(d["rect"]).y0 and fitz.Rect(d["rect"]).y1 <= bottom + 2
             and fitz.Rect(d["rect"]).x1 > x0 and fitz.Rect(d["rect"]).x0 < x1]
    texts = [s for s in spans if top - 2 <= s["bbox"][1] and s["bbox"][3] <= bottom + 2
             and x0 <= s["bbox"][0] <= x1]
    own_d = [(d, row_of((d["rect"].y0 + d["rect"].y1) / 2)) for d in draws]
    own_t = [(s, row_of((s["bbox"][1] + s["bbox"][3]) / 2)) for s in texts]
    if any(k is None for _, k in own_d + own_t):
        said.append(f"page {page.number + 1}: block at y={top:.0f} has something in it that "
                    f"is no row's - left as it is")
        return 0
    # (anything else printed across the band, beside the block, stops it too)
    others = [fitz.Rect(s["bbox"]) for s in spans if s not in texts
              and top < (s["bbox"][1] + s["bbox"][3]) / 2 < bottom]
    if others:
        said.append(f"page {page.number + 1}: block at y={top:.0f} shares its band with "
                    f"other words - left as it is")
        return 0
    # and so does art reaching in from outside it: Ln Conversion's block sits
    # in a grey-shaded table, and moved with its rows the cells inside the
    # block tore away from the ones outside
    blk_ = fitz.Rect(x0, top - 2, x1, bottom + 2)
    across = [d for d in printed if d not in draws and fitz.Rect(d["rect"]).intersects(blk_)
              and fitz.Rect(d["rect"]).height > 3]
    if across:
        said.append(f"page {page.number + 1}: block at y={top:.0f} sits on shading or a box "
                    f"that runs past it - left as it is")
        return 0

    # the air each gap has, and wants
    need = [0.0] + [max(0.0, AIR - (tops[k] - caps[k - 1])) for k in range(1, len(block))]
    want = sum(need)
    if want < 0.5:
        return 0
    # the room: paper above the first row, and under the last
    blk = fitz.Rect(x0, top, x1, bottom)
    above = [fitz.Rect(s["bbox"]).y1 for s in spans if s["bbox"][3] <= top + 1]
    above += [fitz.Rect(d["rect"]).y1 for d in printed if d["rect"].y1 <= top + 1]
    above += [w.rect.y1 for w in page.widgets() if w.rect.y1 <= top + 1]
    below = [s["bbox"][1] for s in spans if s["bbox"][1] >= bottom - 1]
    below += [d["rect"].y0 for d in printed if d["rect"].y0 >= bottom - 1]
    below += [w.rect.y0 for w in page.widgets() if w.rect.y0 >= bottom - 1]
    up = max(0.0, top - max(above + [36.0]) - ABOVE)
    down = max(0.0, min(below + [page.rect.height - 36]) - bottom - BELOW)
    share = min(1.0, (up + down) / want)
    extra = [n * share for n in need]
    total = sum(extra)
    if total < 0.5:
        said.append(f"page {page.number + 1}: block at y={top:.0f} has no room to spread - "
                    f"left tight")
        return 0
    lift = min(up, total)
    shift, at = [], -lift
    for e in extra:
        at += e
        shift.append(at)

    # take the block off the page, then set it down again row by row
    # (fill=False: taken off, not painted over - painted white, the block
    #  left a white notch in Ln Conversion's grey panel)
    page.add_redact_annot(blk + (-0.5, -0.5, 0.5, 0.5), fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                          graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                          text=fitz.PDF_REDACT_TEXT_REMOVE)
    for d, k in own_d:
        dy = shift[k]
        sh = page.new_shape()
        for it in d["items"]:
            if it[0] == "l":
                sh.draw_line(it[1] + (0, dy), it[2] + (0, dy))
            elif it[0] == "re":
                sh.draw_rect(fitz.Rect(it[1]) + (0, dy, 0, dy))
            elif it[0] == "qu":
                sh.draw_quad(fitz.Quad(*(p + (0, dy) for p in it[1])))
            elif it[0] == "c":
                sh.draw_bezier(*(p + (0, dy) for p in it[1:5]))
        sh.finish(color=d.get("color"), fill=d.get("fill"), width=d.get("width") or 0,
                  closePath=d.get("closePath", False), even_odd=d.get("even_odd", False),
                  fill_opacity=d.get("fill_opacity") or 1, stroke_opacity=d.get("stroke_opacity") or 1)
        sh.commit()
    for s, k in own_t:
        bold = bool(s["flags"] & 16) or "bold" in s["font"].lower()
        italic = bool(s["flags"] & 2) or "italic" in s["font"].lower()
        face = fonts["bolditalic" if bold and italic else "bold" if bold else
                     "italic" if italic else "regular"]
        c = s["color"]
        page.insert_text(fitz.Point(s["origin"][0], s["origin"][1] + shift[k]), s["text"],
                         fontname=face[0], fontfile=face[1], fontsize=s["size"],
                         color=((c >> 16 & 255) / 255, (c >> 8 & 255) / 255, (c & 255) / 255))
    for k, row in enumerate(block):
        for w in row:
            r = fitz.Rect(w.rect) + (0, shift[k], 0, shift[k])
            if w.field_type == fitz.PDF_WIDGET_TYPE_SIGNATURE:
                w._annot.set_rect(r)     # keeps the appearance it has
            else:
                w.rect = r
                w.update()
    gaps = [tops[k] - caps[k - 1] for k in range(1, len(block))]
    said.append(f"page {page.number + 1}: {len(block)} signing rows spread - air under the "
                f"captions {min(gaps):.1f}-{max(gaps):.1f}pt -> "
                f"{min(g + e for g, e in zip(gaps, extra[1:])):.1f}pt "
                f"(block {lift:.0f}pt higher, {max(0.0, total - lift):.0f}pt lower)")
    return len(block)


def respace_doc(doc, fonts=None, skip=()):
    """Every page but those in skip (an issuer's own pages)."""
    fonts = fonts or R.resolve_fonts({})
    said = []
    for page in doc:
        if page.number not in skip:
            respace_page(page, fonts, said)
    return said


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("form")
    ap.add_argument("-o", "--output")
    args = ap.parse_args()
    doc = fitz.open(args.form)
    for line in respace_doc(doc):
        print("  ", line)
    out = args.output or args.form
    if out == args.form:
        doc.saveIncr()
    else:
        doc.save(out, garbage=1, deflate=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
