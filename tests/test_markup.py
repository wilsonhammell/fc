"""Markup the business drew on a form taken as is keeps printing after the
designer's export, which strips every markup annotation as a comment.

    python tests/test_markup.py apply_fields.py

  - a rule drawn on as a Line annotation is made part of the page: it still
    prints once every annotation is gone
  - a sticky note comes off, and what it says is returned to be confirmed
  - the form's fields are left as they were
  - sabotage: stripped without baking, the rule is gone - so the print check
    above is one that can fail
"""
import importlib.util
import os
import sys

import pymupdf as fitz

sys.path.insert(0, os.path.dirname(os.path.abspath(sys.argv[1])))
spec = importlib.util.spec_from_file_location("A", sys.argv[1])
A = importlib.util.module_from_spec(spec)
spec.loader.exec_module(A)
ok = True


def check(what, cond):
    global ok
    print(("  ok   " if cond else "  FAIL ") + what)
    ok = ok and cond


def form():
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((72, 120), "Name", fontsize=10)
    w = fitz.Widget()
    w.field_name, w.field_type, w.rect = "Member1Name", fitz.PDF_WIDGET_TYPE_TEXT, fitz.Rect(110, 105, 300, 121)
    page.add_widget(w)
    line = page.add_line_annot((110, 160), (300, 160))
    line.set_colors(stroke=(0, 0, 0))
    line.set_border(width=1)
    line.update()
    note = page.add_text_annot((400, 100), "Either import member name(s), or business name")
    note.set_info(title="Reviewer")
    note.update()
    return doc


def inked_at(doc, y):
    """Dark pixels along the row the rule sits on, with no annotation drawn."""
    pix = doc[0].get_pixmap(dpi=72, annots=False, clip=fitz.Rect(110, y - 2, 300, y + 2))
    return sum(1 for i in range(0, len(pix.samples), pix.n) if pix.samples[i] < 128)


def strip_markup(doc):
    for page in doc:
        for x in [a.xref for a in page.annots()]:
            a = page.load_annot(x)
            if a:
                page.delete_annot(a)


doc = form()
baked, notes = A.bake_drawn_markup(doc)
check("one drawn rule made part of the page", baked == 1)
check("the note's text is returned, with who left it",
      notes == ["comment by Reviewer, page 1: Either import member name(s), or business name"])
check("no markup annotations left on the page", not list(doc[0].annots()))
strip_markup(doc)
check("the rule still prints once markup is stripped", inked_at(doc, 160) > 100)
ws = list(doc[0].widgets())
check("the field is left as it was",
      [(w.field_name, tuple(round(v) for v in w.rect)) for w in ws] == [("Member1Name", (110, 105, 300, 121))])

doc = form()
check("before: the rule is a Line annotation, not page ink", inked_at(doc, 160) == 0)
strip_markup(doc)
check("sabotage: stripped without baking, the rule is gone", inked_at(doc, 160) == 0)

print("drawn markup survives" if ok else "MARKUP CHECKS FAILED")
sys.exit(0 if ok else 1)
