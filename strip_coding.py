#!/usr/bin/env python3
"""Take the designer's coding back off a form, leaving the form itself.

    python strip_coding.py <in.pdf or folder> -o <out folder>

Forms sometimes come back for cleaning already coded (the 2026-11-27 batch:
47 of 83). Cleaned as they are, the rebuild lays the designer's own parts out
as page content - "1of1", the eSign button faces, "L_RRSPDB" - and drops the
scripts anyway. The user's word (2026-11-30): strip the coding, the cleaned
forms go back through the requirements app after review.

What goes: every hidden field (the system band along the top, the hidden
copies of DB values), every push button (Phone Auth / Branch eSig / Remote
eSig), the designer's own fields by name (DNA_REQ, FORM_MESSAGE, eSign label
and code...), the document's scripts (OpenAction, named JavaScript, the
embedded form.fields.json) and the scripts on the fields that stay. What
stays: the form's visible fields, under the names they had.
"""
import argparse
import os
import sys

import pymupdf as fitz

from apply_fields import DESIGNERS_OWN

HIDDEN = 2          # annotation flag bit: Hidden


def strip(doc):
    """Strip one open document in place. Returns (fields removed, scripts removed)."""
    gone = scripts = 0
    for page in doc:
        for w in list(page.widgets()):
            flags = doc.xref_get_key(w.xref, "F")
            hidden = flags[0] == "int" and int(flags[1]) & HIDDEN
            if (hidden or w.field_type == fitz.PDF_WIDGET_TYPE_BUTTON
                    or (w.field_name or "") in DESIGNERS_OWN):
                page.delete_widget(w)
                gone += 1
        for w in page.widgets():
            for key in ("AA", "A"):
                if doc.xref_get_key(w.xref, key)[0] != "null":
                    doc.xref_set_key(w.xref, key, "null")
                    scripts += 1
            par = doc.xref_get_key(w.xref, "Parent")
            if par[0] == "xref":
                px = int(par[1].split()[0])
                if doc.xref_get_key(px, "AA")[0] != "null":
                    doc.xref_set_key(px, "AA", "null")
                    scripts += 1
    cat = doc.pdf_catalog()
    # (and /AF: the designer attaches form.fields.json there too, and the
    #  designer reads that over the fields themselves - the 2026-12-01 run
    #  took eight forms' old names from it)
    for key in ("OpenAction", "Names", "AA", "AF", "PdfRequirementDesigner"):
        if doc.xref_get_key(cat, key)[0] != "null":
            doc.xref_set_key(cat, key, "null")
            scripts += 1
    form = doc.xref_get_key(cat, "AcroForm")
    if form[0] == "xref":
        fx = int(form[1].split()[0])
        # the calculation order names fields that are gone
        if doc.xref_get_key(fx, "CO")[0] != "null":
            doc.xref_set_key(fx, "CO", "null")
    return gone, scripts


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("input")
    ap.add_argument("-o", "--output", required=True)
    args = ap.parse_args()
    files = ([os.path.join(args.input, f) for f in sorted(os.listdir(args.input))
              if f.lower().endswith(".pdf")] if os.path.isdir(args.input) else [args.input])
    os.makedirs(args.output, exist_ok=True)
    for f in files:
        doc = fitz.open(f)
        if not any(w.field_name == "DNA_REQ" for pg in doc for w in pg.widgets()):
            continue                        # not coded: nothing to take off
        gone, scripts = strip(doc)
        doc.save(os.path.join(args.output, os.path.basename(f)), garbage=3, deflate=True)
        print(f"   {os.path.basename(f)[:60]}: {gone} field(s), {scripts} script(s) off")
    return 0


if __name__ == "__main__":
    sys.exit(main())
