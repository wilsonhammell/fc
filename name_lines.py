#!/usr/bin/env python3
"""Give the first of several name lines the full width.

    python name_lines.py <named form.pdf> [-o out.pdf]

Forms that ask for several names set them two to a line -

    Name: ____________ and ____________
     and  ____________ and ____________

- and a business's name ("Millennium Construction & Design Inc.") does not
fit in half a line. The client (2026-11-27) wants the first name on one line
across the whole width, the rest two to a line as before:

    Name: ______________________________
     and  ____________ and ____________

So the first line's second slot goes - its "and", its line and its field -
and the first field runs on to where that slot ended. One name fewer is
asked for; the names after the first move up one (the second line's left
field takes the name the removed one had, and so on), so they stay numbered
from 1 with no gap.

A form is named before it gets here: the name fields are found by their
names (PRIMARY / SIGNERn _FULL_LEGAL_NAME, JointMemberNName). Only the grid
of two lines of two is touched, and only where nothing but the slot's "and"
and its line stands between the first field and the slot's end.
"""
import argparse
import re
import sys

import pymupdf as fitz

NAME = re.compile(r"^(PRIMARY_FULL_LEGAL_NAME|SIGNER\d+_FULL_LEGAL_NAME|JointMember\d+Name)$")


def grids(page):
    """[(first, second, third, fourth)] - name fields two lines of two."""
    ws = sorted((w for w in page.widgets() if NAME.match(w.field_name or "")),
                key=lambda w: (round(w.rect.y0), w.rect.x0))
    rows = []
    for w in ws:
        if rows and abs(w.rect.y0 - rows[-1][0].rect.y0) <= 5:
            rows[-1].append(w)
        else:
            rows.append([w])
    # (each line left to right: fields made taller start a point apart, and
    #  sorted by their tops the right-hand one came first)
    rows = [sorted(r, key=lambda w: w.rect.x0) for r in rows]
    out = []
    for a, b in zip(rows, rows[1:]):
        if (len(a) == 2 and len(b) == 2 and 0 < b[0].rect.y0 - a[0].rect.y0 <= 30
                and abs(a[1].rect.x0 - b[1].rect.x0) <= 12):
            out.append((a[0], a[1], b[0], b[1]))
    return out


def rename(w, name):
    """Give a widget's field a new name. A widget that is the one kid of a
    field (Acrobat keeps the field and its widget apart - the 2026-12-04
    Security Agreements) is renamed on the field: setting the widget's own
    name there makes 'OLD.NEW'."""
    doc = w.parent.parent
    par = doc.xref_get_key(w.xref, "Parent")
    if par[0] == "xref":
        px = int(par[1].split()[0])
        kids = doc.xref_get_key(px, "Kids")
        if kids[0] == "array" and len(kids[1].strip("[]").split()) == 3:
            doc.xref_set_key(px, "T", fitz.get_pdf_str(name))
            if doc.xref_get_key(w.xref, "T")[0] != "null":
                doc.xref_set_key(w.xref, "T", "null")
            return
    w.field_name = name
    w.update()


def drop_field(page, w):
    """Delete a widget, and the field over it when it was that field's only
    widget: PyMuPDF leaves the emptied field in the form's list, still
    holding the name, and the designer then finds the name taken."""
    doc = page.parent
    par = doc.xref_get_key(w.xref, "Parent")
    px = int(par[1].split()[0]) if par[0] == "xref" else None
    if px is not None:
        kids = doc.xref_get_key(px, "Kids")
        if not (kids[0] == "array" and len(kids[1].strip("[]").split()) == 3):
            px = None
    page.delete_widget(w)
    if px is None:
        return
    cat = doc.pdf_catalog()
    acro = doc.xref_get_key(cat, "AcroForm")
    owner = int(acro[1].split()[0]) if acro[0] == "xref" else cat
    key = "Fields" if acro[0] == "xref" else "AcroForm/Fields"
    fl = doc.xref_get_key(owner, key)
    held = doc.xref_object(int(fl[1].split()[0])) if fl[0] == "xref" else fl[1]
    refs = [r for r in re.findall(r"(\d+) 0 R", held) if int(r) != px]
    doc.xref_set_key(owner, key, "[" + " ".join(f"{r} 0 R" for r in refs) + "]")


def widen(page, said):
    done = 0
    for first, second, third, fourth in grids(page):
        f, s = fitz.Rect(first.rect), fitz.Rect(second.rect)
        # (a line's height up from the fields' foot: a field already made
        #  taller reaches up beside whatever is printed over the line)
        band = fitz.Rect(f.x1 + 0.5, max(f.y1, s.y1) - 13, s.x1 + 1, max(f.y1, s.y1) + 2)
        # what is printed between the first field and the slot's end: its
        # "and" and its line, nothing else
        words = [w for w in page.get_text("words")
                 if band.y0 <= (w[1] + w[3]) / 2 <= band.y1 and w[2] > band.x0 and w[0] < band.x1]
        if any(w[4].strip("_") and w[4].lower() != "and" for w in words):
            said.append(f"page {page.number + 1}: {first.field_name}'s line has more than an "
                        f"'and' beside it - left as it is")
            continue
        # (the printing only: a field's own border is listed with it)
        bare = fitz.open("pdf", page.parent.tobytes())
        bare.xref_set_key(bare[page.number].xref, "Annots", "null")
        rules = [d for d in bare[page.number].get_drawings() if d["rect"].height <= 2.5
                 and abs(d["rect"].y1 - f.y1) <= 4 and d["rect"].x1 > f.x0 and d["rect"].x0 < s.x1]
        mine = [d for d in rules if d["rect"].x0 < f.x1 - 2]
        if not mine:
            said.append(f"page {page.number + 1}: no line under {first.field_name} - left as it is")
            continue
        rule = mine[0]
        # take the slot off the page - its words, its line - and the first
        # name's own line, which is drawn again whole (left under the new
        # one, the two met with a step where they joined)
        page.add_redact_annot(band, fill=False)
        page.add_redact_annot(fitz.Rect(rule["rect"].x0 - 0.5, rule["rect"].y0 - 1,
                                        f.x1 + 1, rule["rect"].y1 + 1), fill=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                              graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                              text=fitz.PDF_REDACT_TEXT_REMOVE)
        # and run the first name's line, and its field, on to the slot's end
        end = max([d["rect"].x1 for d in rules] + [s.x1])
        sh = page.new_shape()
        y = (rule["rect"].y0 + rule["rect"].y1) / 2
        if rule.get("fill") is not None and rule["type"] == "f":
            sh.draw_rect(fitz.Rect(rule["rect"].x0, rule["rect"].y0, end, rule["rect"].y1))
            sh.finish(fill=rule["fill"], color=None, width=0)
        else:
            sh.draw_line(fitz.Point(rule["rect"].x0, y), fitz.Point(end, y))
            sh.finish(color=rule.get("color") or (0, 0, 0), width=rule.get("width") or 0.5)
        sh.commit()
        names = [w.field_name for w in (second, third, fourth)]
        first.rect = fitz.Rect(f.x0, f.y0, end, f.y1)
        first.update()
        drop_field(page, second)
        # the names after the first move up one, so they stay 1, 2, ...
        for w, n in ((third, names[0]), (fourth, names[1])):
            rename(w, n)
        said.append(f"page {page.number + 1}: {first.field_name} now runs the full line; "
                    f"{names[2]} (one name slot) dropped, {names[0]} and {names[1]} on the line below")
        done += 1
    return done


def widen_doc(doc, skip=()):
    """Every page but those in skip (an issuer's own pages)."""
    said = []
    for page in doc:
        if page.number not in skip:
            widen(page, said)
    return said


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("form")
    ap.add_argument("-o", "--output")
    args = ap.parse_args()
    doc = fitz.open(args.form)
    for line in widen_doc(doc):
        print("  ", line)
    doc.save(args.output or args.form + ".wide.pdf", garbage=1, deflate=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
