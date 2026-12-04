#!/usr/bin/env python3
"""Name a form's fields, and place the ones it lacks, from its mapping.

    python apply_fields.py "field naming/RRSP Application" [...]

The second half of field naming. field_context.py numbered every field and
every blank on the form; mapping.json, written from that by hand, says what
each one is:

    {"items": {"F3": {"name": "PRIMARY_MEMBER_NUMBER", "kind": "db",
                      "label": "Member Number", "desc": "the member's number"},
               "B30": {"name": "POS_TRACER_NUMBER", "kind": "entry", ...}},
     "drop": ["F11"],
     "skip": {"B1": "the spouse account box, moved here as F18"},
     "add": [{"page": 0, "rect": [186, 328, 237, 339], "name": "LOAN_BALANCE",
              "kind": "candidate", "label": "...", "desc": "...", "type": "text"}],
     "notes": ["what a person has to settle that no field can"]}

"add" places a field where nothing was found to put one - a value the form
prints as sample text, a box the layout never drew. "maxlen" on an item is
the most characters the field takes (12 for a Libro account number).
"erase" lists printed text that is no part of the form (an author's notes);
"erase_under_fields": true takes off sample values printed where fields sit;
"move_text" and "drop_pages" put a run-on caption back and drop the page.

Every form then gets the same finish: a text field on a printed line is
stretched along it, Tab follows reading order, the form opens at 100%, and
default fonts no field uses are dropped. Every text and dropdown field - on
a form taken as is too - is made at least 0.22in tall where the printing
leaves room; one that cannot be is a NOTE in fields.csv.

kind is one of
    db         a name in dbFields.json - the filler loads it
    special    the designer's signer and joint fields (Member1Name, JointMembers)
    candidate  a value the DB probably holds that dbFields.json does not list yet
    entry      typed by the member or staff; nothing loads it

A field already on the form is renamed (and rebuilt where its type has to
change - a signer name is a dropdown); a blank gets a new field of the type
asked for, Arial (Helvetica) 10 like the designer's default. Writes, beside
the mapping:

    <form>.pdf       the form with its fields named
    fields.csv       one row per field: page, name, kind, the label beside it,
                     what goes there
    named pN.png     each page with each field's name over it

and refuses nothing silently: an item the mapping leaves out, a "db" name not
in the list, a plain name that IS in the list, are all said, and in fields.csv.
"""
import argparse
import csv
import json
import os
import re
import sys

import fitz

import name_lines
import respace_signing
import restyle_pdf

HERE = os.path.dirname(os.path.abspath(__file__))
DB = {d["identifier"] for d in json.load(open(os.path.join(HERE, "dbFields.json"), encoding="utf-8"))}
FORMS = os.path.join(HERE, "final selection at 10pt")

SPECIAL = re.compile(r"^(Member[1-6](Name|Signature|SignDate)|JointMember[1-5](Name|Number)|JointMembers)$")
KINDS = ("db", "special", "candidate", "entry")
# what a field name may be made of: the filler matches it exactly, and the
# designer's export values allow no more
# one dot at most: Group.Option, a box of a tick-any group
NAME_OK = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)?$")

TYPES = {"text": fitz.PDF_WIDGET_TYPE_TEXT, "checkbox": fitz.PDF_WIDGET_TYPE_CHECKBOX,
         "dropdown": fitz.PDF_WIDGET_TYPE_COMBOBOX}
HAS = {fitz.PDF_WIDGET_TYPE_TEXT: "text", fitz.PDF_WIDGET_TYPE_CHECKBOX: "checkbox",
       fitz.PDF_WIDGET_TYPE_COMBOBOX: "dropdown", fitz.PDF_WIDGET_TYPE_RADIOBUTTON: "radio",
       fitz.PDF_WIDGET_TYPE_SIGNATURE: "signature", fitz.PDF_WIDGET_TYPE_LISTBOX: "listbox",
       fitz.PDF_WIDGET_TYPE_BUTTON: "button"}

COLOURS = {"db": (0.1, 0.55, 0.2), "special": (0.0, 0.5, 0.55),
           "candidate": (0.9, 0.45, 0.0), "entry": (0.35, 0.35, 0.35)}


def type_for(name, asked):
    """What a field has to be: the designer fixes the type of its own names
    (a signer's name is a dropdown it fills at run time, the rest text)."""
    if re.match(r"^Member\d+Name$", name):
        return "dropdown"
    if SPECIAL.match(name):
        return "text"
    return asked


def problems(item_id, m):
    out = []
    name, kind = m.get("name", ""), m.get("kind")
    if kind not in KINDS:
        out.append(f"{item_id}: kind {kind!r} is not one of {', '.join(KINDS)}")
    if not NAME_OK.match(name or ""):
        out.append(f"{item_id}: name {name!r} has characters the filler can't match")
    if kind == "db" and name not in DB:
        out.append(f"{item_id}: {name} is marked db but is not in dbFields.json")
    if kind == "special" and not SPECIAL.match(name):
        out.append(f"{item_id}: {name} is marked special but is no signer or joint name")
    if kind in ("candidate", "entry") and name in DB:
        out.append(f"{item_id}: {name} is marked {kind} but IS in dbFields.json")
    if "maxlen" in m and not (isinstance(m["maxlen"], int) and m["maxlen"] > 0):
        out.append(f"{item_id}: maxlen {m['maxlen']!r} is not a number of characters")
    return out


SCRIPTS = ("script", "script_calc", "script_format", "script_change", "script_stroke",
           "script_blur", "script_focus")


def scripts_of(w):
    """A widget's scripts - its calculation, format and keystroke code - so a
    field rebuilt in place keeps them. GIC Authorization's maturity fields fill
    one another from a calculation script, and a rebuilt field without it is a
    form that quietly stops working."""
    return {k: getattr(w, k) for k in SCRIPTS if getattr(w, k, None)}


def fix_export_values(doc):
    """A check box's export value has to be letters, digits, dot, dash and
    underscore, or a value filled into it can never match (the designer
    reports it as an error). LIF Locking-in Agreement - ON's box exported
    "did not differentiated", spaces and all. Each such value becomes the
    same words joined by "_"; returns [(field, was, now)]."""
    out = []
    for page in doc:
        for w in page.widgets():
            if w.field_type != fitz.PDF_WIDGET_TYPE_CHECKBOX:
                continue
            for key in ("AP/N", "AP/D"):
                kind, val = doc.xref_get_key(w.xref, key)
                if kind != "dict":
                    continue
                names = [n for n in re.findall(r"/([^\s/<>\[\]()]+)", val) if n != "Off"]
                for raw in names:
                    text = re.sub(r"#([0-9A-Fa-f]{2})", lambda m: chr(int(m.group(1), 16)), raw)
                    if re.fullmatch(r"[A-Za-z0-9_.-]+", text):
                        continue
                    new = re.sub(r"[^A-Za-z0-9_.-]+", "_", text).strip("_") or "Yes"
                    doc.xref_set_key(w.xref, key, val.replace(f"/{raw}", f"/{new}"))
                    if doc.xref_get_key(w.xref, "AS")[1] == f"/{raw}":
                        doc.xref_set_key(w.xref, "AS", f"/{new}")
                    if key == "AP/N":
                        out.append((w.field_name, text, new))
    return out


def nest_dotted(doc):
    """Dotted names made the PDF's own way: TraceReason.NoFunds is a parent
    field TraceReason over a field NoFunds. A period inside one field's name
    is not allowed (PDF 32000-1, 12.7.3.2), and the designer reads the parent
    and the part after the dot as a check box group - any number ticked,
    Save Validation meaning at least one. Returns how many groups."""
    members = {}
    for page in doc:
        for w in page.widgets():
            # the dictionary carrying the dotted name: the box itself, or the
            # field it hangs from when one name has several boxes
            x = w.xref
            for _ in range(16):
                t = doc.xref_get_key(x, "T")
                if t[0] == "string":
                    break
                par = doc.xref_get_key(x, "Parent")
                if par[0] != "xref":
                    break
                x = int(par[1].split()[0])
            if t[0] != "string" or "." not in t[1] or doc.xref_get_key(x, "Parent")[0] == "xref":
                continue
            prefix, _, part = t[1].rpartition(".")
            members.setdefault(prefix, {})[x] = part
    if not members:
        return 0
    listed, write = restyle_pdf.field_list(doc)
    gone, parents = set(), []
    for prefix, kids in members.items():
        px = doc.get_new_xref()
        doc.update_object(px, "<</T %s /Kids [%s]>>" % (
            fitz.get_pdf_str(prefix), " ".join(f"{x} 0 R" for x in kids)))
        for x, part in kids.items():
            doc.xref_set_key(x, "T", fitz.get_pdf_str(part))
            doc.xref_set_key(x, "Parent", f"{px} 0 R")
            gone.add(x)
        parents.append(px)
    if write is not None:
        write([x for x in listed if x not in gone] + parents)
    return len(members)


def top_field(doc, xref):
    """The field a widget belongs to: itself, or the parent it hangs from."""
    for _ in range(16):
        par = doc.xref_get_key(xref, "Parent")
        if par[0] != "xref":
            break
        xref = int(par[1].split()[0])
    return xref


def pick_one(doc, xref):
    """Is this check box one box of a pick-one field - a parent carrying the
    name and type over two or more boxes, as restyle_pdf's
    build_choice_groups makes them?"""
    par = doc.xref_get_key(xref, "Parent")
    if par[0] != "xref":
        return False
    px = int(par[1].split()[0])
    if doc.xref_get_key(px, "FT")[1] != "/Btn":
        return False
    kids = doc.xref_get_key(px, "Kids")
    return kids[0] == "array" and len(re.findall(r"\d+ 0 R", kids[1])) > 1


def add_field(page, rect, name, kind_of, choices=(), scripts=None):
    if kind_of not in TYPES:
        kind_of = "text"
    w = fitz.Widget()
    w.field_type = TYPES[kind_of]
    w.rect = fitz.Rect(rect)
    w.field_name = name
    if kind_of != "checkbox":
        w.text_font, w.text_fontsize = "Helv", 10
    if kind_of == "dropdown":
        # a signer's is filled from DNA when the form opens and the designer
        # gives it no options; any other keeps the ones the form had
        w.choice_values = [c for c in choices if c] or [" "]
    for k, v in (scripts or {}).items():
        setattr(w, k, v)
    if kind_of == "checkbox":
        # a check box's border is often the tick box itself
        w.border_color, w.border_width = (0.6, 0.6, 0.6), 0.5
    else:
        # text and dropdown fields show no border (client, 2026-11-27); the
        # designer keeps a width for Acrobat's red required outline
        w.border_color, w.border_width = None, 0
    page.add_widget(w)


# a field named in a script: getField("Name"), or one of AFSimple_Calculate's
# quoted names; and a name built in code, getField("Rate" + i)
NAMED = re.compile(r"""getField\(\s*(["'])(.+?)\1\s*\)|(["'])([^"'\n]{1,80})\3""")
BUILT = re.compile(r"""getField\(\s*(["'])([^"']+)\1\s*\+""")


def follow_renames(doc, renamed, original_names):
    """Point every script at the fields' new names, and say what it cannot.

    A script names the fields it reads by their exact quoted names, so a
    rename is followed by rewriting those quotes - only for old names no field
    still carries. A name a script builds in code ("Rate" + i) cannot be
    followed: the fields it means keep their names or the script breaks, and
    a mapping that renamed them is reported."""
    said = []
    now = {w.field_name for p in doc for w in p.widgets()}
    gone = {o: n for o, n in renamed.items() if o not in now and o != n}
    for page in doc:
        for w in page.widgets():
            changed = False
            for k in SCRIPTS:
                s = getattr(w, k, None)
                if not s:
                    continue
                new = s
                for old, nn in gone.items():
                    new = re.sub(r"""(["'])""" + re.escape(old) + r"""\1""",
                                 lambda m: m.group(1) + nn + m.group(1), new)
                if new != s:
                    setattr(w, k, new)
                    changed = True
                for m in BUILT.finditer(new):
                    pre = m.group(2)
                    lost = sorted(o for o in original_names if re.fullmatch(re.escape(pre) + r"\d+", o)
                                  and o not in now)
                    if lost:
                        said.append(f"{w.field_name}: a script builds names from {pre!r} + a number, "
                                    f"and {', '.join(lost[:4])} were renamed - the script breaks")
                for m in NAMED.finditer(new):
                    ref = m.group(2) or m.group(4)
                    if ref in original_names and ref not in now and ref not in gone:
                        said.append(f"{w.field_name}: a script still names {ref!r}, which is no longer on the form")
            if changed:
                w.update()
    return sorted(set(said))


def prune_fields(doc):
    """Take off the form's field list every entry with no widget left under
    it. A widget renamed by being rebuilt leaves the field it hung from - the
    original's "[primary_applicant" over "fullname1" over "label2" - with no
    kids, and a field list naming it shows the designer a field that is not
    on any page. Returns how many went."""
    refs, write = restyle_pdf.field_list(doc)   # either kind of AcroForm
    if write is None:
        return 0
    live = {w.xref for p in doc for w in p.widgets()}

    def has_live(x, depth=0):
        if x in live:
            return True
        if depth > 16:
            return False
        k, v = doc.xref_get_key(x, "Kids")
        if k == "xref":
            v = doc.xref_object(int(v.split()[0]))
        return any(has_live(int(c), depth + 1) for c in re.findall(r"(\d+) 0 R", v if k in ("array", "xref") else ""))

    keep = [x for x in refs if has_live(x)]
    if len(keep) != len(refs):
        write(keep)
    return len(refs) - len(keep)


def merge_repeats(path):
    """A name placed more than once becomes ONE field with a widget per
    placement, the shape Acrobat and the designer both use: one value, filled
    once, shown everywhere. Written as placed, each copy was a field of its
    own that merely shared the name, which the PDF rules don't allow. The
    parent carries the name, type and font; each widget keeps its own place."""
    doc = fitz.open(path)
    cat = doc.pdf_catalog()
    groups = {}
    for page in doc:
        for w in page.widgets():
            groups.setdefault(w.field_name, []).append(w.xref)
    # (a radio group is already one field over its options: its widgets
    # have their parent, and wrapping them in another broke the group)
    repeated = {n: xs for n, xs in groups.items() if len(xs) > 1
                and not any(doc.xref_get_key(x, "Parent")[0] == "xref" for x in xs)}
    # a name the form already holds as a field over its widget(s), placed
    # again by a mapping's "add": the new widget joins that field. Left a
    # field of its own, the designer's export refused it ("a field already
    # exists with the specified name") and the copy was lost (2026-12-04:
    # TFSA Designation's staff date, RRIF Payment's member number)
    adopt = {}
    for n, xs in groups.items():
        par = [x for x in xs if doc.xref_get_key(x, "Parent")[0] == "xref"]
        bare = [x for x in xs if x not in par]
        if par and bare:
            px = int(doc.xref_get_key(par[0], "Parent")[1].split()[0])
            if doc.xref_get_key(px, "T")[0] == "string" and doc.xref_get_key(px, "Parent")[0] == "null":
                adopt[px] = bare
    if not repeated and not adopt:
        return 0
    fields_ref = doc.xref_get_key(cat, "AcroForm/Fields")
    held = doc.xref_object(int(fields_ref[1].split()[0])) if fields_ref[0] == "xref" else fields_ref[1]
    refs = [int(x) for x in re.findall(r"(\d+) 0 R", held)]
    for px, bare in adopt.items():
        kids = re.findall(r"(\d+) 0 R", doc.xref_get_key(px, "Kids")[1])
        doc.xref_set_key(px, "Kids", "[" + " ".join(f"{k} 0 R" for k in kids + [str(x) for x in bare]) + "]")
        for x in bare:
            kept = [ln for ln in doc.xref_object(x).splitlines()
                    if not re.match(r"\s*/(T|FT|DA|Ff|V|Parent|MaxLen)\b", ln)]
            doc.update_object(x, "\n".join(kept))
            doc.xref_set_key(x, "Parent", f"{px} 0 R")
        refs = [r for r in refs if r not in bare]
    for name, xrefs in repeated.items():
        first = xrefs[0]
        parent = doc.get_new_xref()
        ft = doc.xref_get_key(first, "FT")[1]
        da = doc.xref_get_key(first, "DA")
        ff = doc.xref_get_key(first, "Ff")
        body = f"<</T({name})/FT{ft}/Kids[{' '.join(f'{x} 0 R' for x in xrefs)}]"
        if da[0] == "string":
            body += f"/DA({da[1]})"
        if ff[0] != "null":
            body += f"/Ff {ff[1]}"
        # a length limit belongs to the field: on a widget under a parent,
        # Acrobat and the designer both look for it on the parent
        maxlen = doc.xref_get_key(first, "MaxLen")
        if maxlen[0] == "int":
            body += f"/MaxLen {maxlen[1]}"
        doc.update_object(parent, body + ">>")
        for x in xrefs:
            # the field's own entries come off the widget altogether - set to
            # null they stay in it as nulls, which pypdf refuses to read
            kept = [ln for ln in doc.xref_object(x).splitlines()
                    if not re.match(r"\s*/(T|FT|DA|Ff|V|Parent|MaxLen)\b", ln)]
            doc.update_object(x, "\n".join(kept))
            doc.xref_set_key(x, "Parent", f"{parent} 0 R")
        refs = [r for r in refs if r not in xrefs] + [parent]
    # set on the AcroForm itself: through the catalog's "AcroForm/Fields" path,
    # where the AcroForm is an object of its own, PyMuPDF writes the string
    # "fitz: replace me!" in place of the array - eight forms lost their
    # field list that way and pypdf could not read them
    new_fields = "[" + " ".join(f"{r} 0 R" for r in refs) + "]"
    acro = doc.xref_get_key(cat, "AcroForm")
    if acro[0] == "xref":
        doc.xref_set_key(int(acro[1].split()[0]), "Fields", new_fields)
    else:
        doc.xref_set_key(cat, "AcroForm/Fields", new_fields)
    doc.save(path + ".tmp", garbage=3, deflate=True)
    doc.close()
    os.replace(path + ".tmp", path)
    return len(repeated) + len(adopt)


def hidden(doc, w):
    f = doc.xref_get_key(w.xref, "F")[1]
    return f.isdigit() and bool(int(f) & 2)


def lines_of(shown):
    """The page's printed lines, [y, x0, x1], a line drawn in pieces joined
    into one: ATM & POS Trace's Name line is two, broken where the original
    form's field began. A piece too short to be a rule of its own still
    counts as part of one it touches: Member Number's line starts with a
    9.5pt stub."""
    pieces = [r[:3] for r in restyle_pdf.flat_rules(shown)]
    for d in shown.get_drawings():
        for item in d["items"]:
            if item[0] == "l" and d["type"] in ("s", "fs"):
                p, q = item[1], item[2]
                if abs(p.y - q.y) <= 0.6 and 1 <= abs(p.x - q.x) < 12:
                    pieces.append(((p.y + q.y) / 2, min(p.x, q.x), max(p.x, q.x)))
            elif item[0] == "re":
                r = fitz.Rect(item[1])
                if 0 < r.height <= 1.5 and 1 <= r.width < 12:
                    pieces.append(((r.y0 + r.y1) / 2, r.x0, r.x1))
    out = []
    for y, x0, x1 in sorted(pieces, key=lambda r: (r[1], r[0])):
        for ln in out:
            if abs(ln[0] - y) <= 0.8 and x0 <= ln[2] + 1.5 and x1 >= ln[1] - 1.5:
                ln[1], ln[2] = min(ln[1], x0), max(ln[2], x1)
                break
        else:
            out.append([y, x0, x1])
    return [ln for ln in out if ln[2] - ln[1] >= 12]


def text_part(word):
    """A word's box without its run of typed underscores - those are a blank
    to write on, not words in the way ("Name:____" on RRSP Withdrawal)."""
    x0, y0, x1, y1, text = word[:5]
    m = re.search(r"_{3,}", text)
    if not m:
        return (x0, y0, x1, y1)
    if m.start() == 0:
        return None
    return (x0, y0, x0 + (x1 - x0) * m.start() / len(text), y1)


def fit_to_lines(doc):
    """A text field on a printed line takes the whole free stretch of it:
    from its caption, or where the line starts, to the next caption, field,
    cell wall or the line's end. Fields kept the width the original forms
    drew them at, and many stopped well short of their line - ATM & POS
    Trace's Name field began 50pt past "Name:". A field only ever grows, and
    only sideways. Returns how many grew."""
    grown = 0
    for page in doc:
        shown = restyle_pdf.printed(page)
        lines = lines_of(shown)
        walls = restyle_pdf.upright_edges(shown)
        words = [b for b in map(text_part, shown.get_text("words")) if b]
        ws = [w for w in page.widgets() if not hidden(doc, w)]
        rects = {w.xref: fitz.Rect(w.rect) for w in ws}
        for w in sorted(ws, key=lambda w: (w.rect.y0, w.rect.x0)):
            if w.field_type not in (fitz.PDF_WIDGET_TYPE_TEXT, fitz.PDF_WIDGET_TYPE_COMBOBOX):
                continue
            r = rects[w.xref]
            # a box written in sentences is no line to stretch along
            if r.height > 24:
                continue
            under = [ln for ln in lines if r.y1 - 6 <= ln[0] <= r.y1 + 5
                     and min(ln[2], r.x1) - max(ln[1], r.x0) >= 0.5 * r.width]
            if not under:
                continue
            y, lo, hi = min(under, key=lambda ln: abs(ln[0] - r.y1))
            # a section's border across the page is no blank (field_context's
            # rule too)
            if hi - lo > 0.8 * page.rect.width:
                continue
            for x0, _y0, x1, y1 in words:
                if y - 14 <= y1 <= y + 3:
                    if x1 <= r.x0 + 2:
                        lo = max(lo, x1 + 2)
                    elif x0 >= r.x1 - 2:
                        hi = min(hi, x0 - 2)
            for x, o in rects.items():
                if x != w.xref and o.y1 > y - 14 and o.y0 < y + 2:
                    if o.x1 <= r.x0 + 1:
                        lo = max(lo, o.x1 + 2)
                    elif o.x0 >= r.x1 - 1:
                        hi = min(hi, o.x0 - 2)
            for vx, vy0, vy1 in walls:
                if vy0 <= r.y0 + 4 and vy1 >= y - 2:
                    if vx <= r.x0 + 1:
                        lo = max(lo, vx + 1)
                    elif vx >= r.x1 - 1:
                        hi = min(hi, vx - 1)
            new = fitz.Rect(min(r.x0, lo), r.y0, max(r.x1, hi), r.y1)
            if new.x0 < r.x0 - 3 or new.x1 > r.x1 + 3:
                w.rect = new
                w.update()
                rects[w.xref] = new
                grown += 1
    return grown


def reading_order(rects):
    """Keys of {key: rect} as a page is read: rows top to bottom, each left
    to right. A field joins the row above when its middle is level with that
    row's first field."""
    rows = []
    for k in sorted(rects, key=lambda k: (rects[k].y0, rects[k].x0)):
        r = rects[k]
        mid = (r.y0 + r.y1) / 2
        if rows:
            top = rects[rows[-1][0]]
            if top.y0 - 1 <= mid <= top.y0 + max(12, min(top.height, 18)) + 1:
                rows[-1].append(k)
                continue
        rows.append([k])
    return [k for row in rows for k in sorted(row, key=lambda k: rects[k].x0)]


def tab_in_reading_order(doc, keep_order=()):
    """Tab moves through each page's fields as it is read. It went in the
    page's /Annots order, the order the fields were made in, so the signing
    blocks the restyle drew came before the fields above them (Hypothecation's
    pages 3 to 7, both Safe Deposit Box estate forms). The fields are put in
    reading order and the page told to tab in that order, /Tabs /W, as the
    business's own coded forms are; /S, which 65 pages carried over from
    Word, orders by a structure the fields added here are not part of.
    Fields named in keep_order (the designer's system fields) are left in
    the order they had, after the rest: the list is the drawing order too."""
    for page in doc:
        xrefs = [a[0] for a in page.annot_xrefs()]
        widgets = list(page.widgets())
        # the designer's own system fields keep the order it gave them, after
        # the form's: the list is also the drawing order, and DNA_REQ comes
        # last so it covers the rest - sorted with the others it went under
        kept = [w.xref for w in widgets if w.field_name in keep_order]
        rects = {w.xref: fitz.Rect(w.rect) for w in widgets if w.xref not in kept}
        if rects or kept:
            kept.sort(key=xrefs.index)
            order = reading_order(rects) + kept + [x for x in xrefs if x not in rects and x not in kept]
            doc.xref_set_key(page.xref, "Annots", "[" + " ".join(f"{x} 0 R" for x in order) + "]")
        # every page, so a field the designer later puts on a page that had
        # none still tabs in order
        doc.xref_set_key(page.xref, "Tabs", "/W")


def open_at_full_size(doc):
    """The form opens on its first page at 100% - "Document View: form loads
    at 100%", on every one of the business's requirement sheets. An opening
    action that is anything but a view (a script) is left alone; returns
    whether the view was set."""
    cat = doc.pdf_catalog()
    kind, val = doc.xref_get_key(cat, "OpenAction")
    if kind == "xref":
        val = doc.xref_object(int(val.split()[0]), compressed=True)
    if kind != "null" and "/JavaScript" in val:
        return False
    doc.xref_set_key(cat, "OpenAction", f"[{doc[0].xref} 0 R /XYZ null null 1]")
    return True


def holder(doc, xref, path):
    """The object a key path ends in, as (xref, key): PyMuPDF writes through
    a path only within one object (see merge_repeats), so each indirect hop
    is followed by hand. None where the path is missing."""
    *hops, last = path.split("/")
    inside = ""                       # the path so far within the object
    for hop in hops:
        kind, val = doc.xref_get_key(xref, inside + hop)
        if kind == "xref":
            xref, inside = int(val.split()[0]), ""
        elif kind == "dict":
            inside += hop + "/"
        else:
            return None
    return xref, inside + last


def prune_default_fonts(doc):
    """The form's default fonts (AcroForm /DR) keep only the ones a field's
    text uses. The originals listed every font their makers' machines had
    used, embedded whole - Wire Instructions carried 11 MB of Segoe Print,
    Script MT and Segoe MDL2 that no field types in. Helv and ZaDb stay
    whatever happens: they are what a field falls back on. Returns the names
    dropped."""
    got = holder(doc, doc.pdf_catalog(), "AcroForm/DR/Font")
    if not got:
        return []
    at, key = got
    kind, val = doc.xref_get_key(at, key)
    if kind == "xref":
        at, key = int(val.split()[0]), None
        val = doc.xref_object(at, compressed=True)
    elif kind != "dict":
        return []
    used = {"Helv", "ZaDb"}
    # every field's DA, and the form's own (inside the catalog where the
    # AcroForm is no object of its own)
    das = [doc.xref_get_key(doc.pdf_catalog(), "AcroForm/DA")]
    for x in range(1, doc.xref_length()):
        try:
            das.append(doc.xref_get_key(x, "DA"))
        except Exception:               # an xref entry with no object behind it
            continue
    for kind, da in das:
        if kind == "string":
            used.update(re.findall(r"/([^\s/]+)\s+[\d.]+\s+Tf", da))
    fonts = re.findall(r"/([^\s/<>\[\]()]+)\s+(\d+ 0 R)", val)
    if len(fonts) != val.count(" R"):
        return []                       # not plain name -> reference pairs: leave it
    keep = "<<" + "".join(f"/{n} {ref}" for n, ref in fonts if n in used) + ">>"
    if key is None:
        doc.update_object(at, keep)
    else:
        doc.xref_set_key(at, key, keep)
    return [n for n, _ in fonts if n not in used]


def add_default_fonts(doc):
    """Helv and ZaDb in the form's default fonts (AcroForm /DR), where they
    are missing. PyMuPDF writes "/Helv" into every field's text style but
    leaves a form with no /DR without one, and the designer's export adds only
    its own Helvetica: 51 coded forms named a font they did not list. With
    NeedAppearances off, Acrobat resolves that name against /DR whenever it
    redraws a field someone types in. Returns the names added."""
    if doc.xref_get_key(doc.pdf_catalog(), "AcroForm")[0] == "null":
        return []
    want = {"Helv": "<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
            "ZaDb": "<</Type/Font/Subtype/Type1/BaseFont/ZapfDingbats>>"}
    got = holder(doc, doc.pdf_catalog(), "AcroForm/DR/Font")
    kind, val = doc.xref_get_key(*got) if got else ("null", "")
    if kind == "xref":                  # the font list is an object of its own
        got, kind = (int(val.split()[0]), ""), "dict"
        val = doc.xref_object(got[0], compressed=True)
    have = set(re.findall(r"/([^\s/<>\[\]()]+)\s+\d+ 0 R", val)) if kind == "dict" else set()
    added = []
    for name, font in want.items():
        if name in have:
            continue
        ref = doc.get_new_xref()
        doc.update_object(ref, font)
        if kind == "dict":
            at, key = got
            doc.xref_set_key(at, f"{key}/{name}" if key else name, f"{ref} 0 R")
        elif got:                       # a /DR with no font list in it
            doc.xref_set_key(*got, f"<</{name} {ref} 0 R>>")
        else:                           # no /DR at all
            doc.xref_set_key(*holder(doc, doc.pdf_catalog(), "AcroForm/DR"),
                             f"<</Font<</{name} {ref} 0 R>>>>")
        if kind != "dict":
            got, kind = holder(doc, doc.pdf_catalog(), "AcroForm/DR/Font"), "dict"
        added.append(name)
    return added


# markup that draws part of the form: the 2026-11-01 batch had the signature,
# date and address rules a form lacked drawn on as Line annotations
DRAWN = {fitz.PDF_ANNOT_LINE, fitz.PDF_ANNOT_SQUARE, fitz.PDF_ANNOT_CIRCLE, fitz.PDF_ANNOT_POLYGON,
         fitz.PDF_ANNOT_POLY_LINE, fitz.PDF_ANNOT_INK}


def bake_drawn_markup(doc):
    """A form taken as is prints as its makers left it, markup they drew on
    it included - but the designer's export strips every markup annotation
    as a reviewer's comment, so a drawn rule would vanish from the coded form.
    Drawn shapes go into the page itself; notes (sticky notes and the like)
    come off, and what they say is returned to be confirmed, so nothing a
    reviewer wrote is lost. Returns (shapes baked, [notes])."""
    notes, gone, baked = [], [], 0
    for page in doc:
        for a in page.annots():
            if a.type[0] in DRAWN:
                baked += 1
            elif a.type[0] != fitz.PDF_ANNOT_POPUP:
                text = " ".join((a.info.get("content") or "").split())
                if text:
                    who = a.info.get("title") or "someone"
                    notes.append(f"comment by {who}, page {page.number + 1}: {text}")
                gone.append((page.number, a.xref))
    for pno, xref in gone:
        page = doc[pno]
        annot = page.load_annot(xref)
        if annot:
            page.delete_annot(annot)
    if baked:
        doc.bake(annots=True, widgets=False)
    return baked, notes


def erase_text(doc, texts):
    """Printed text that is no part of the form, taken off it: the mapping's
    "erase" list, matched span by span. Breach Letter carried its author's
    notes in red ("Auto-input date 14 days from today"), and they printed on
    every letter. Only text goes - no line, image or field near it. Returns
    what was found."""
    found = []
    for page in doc:
        hit = False
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    if span["text"].strip() in texts:
                        r = fitz.Rect(span["bbox"])
                        page.add_redact_annot(fitz.Rect(r.x0, r.y0 + 1, r.x1, r.y1 - 1))
                        found.append(span["text"].strip())
                        hit = True
        if hit:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                                  graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    return found


def move_text(doc, moves):
    """Printed text put back where it belongs, the mapping's "move_text":
    [{"text", "from_page", "to_page", "at": [x, baseline]}], pages 1-based.
    Funeral Home GIC's "Authorized Signing Officer" caption ran on to a page
    of its own under the signature line it names. Returns what was moved."""
    done = []
    for mv in moves:
        page = doc[mv["from_page"] - 1]
        spans = [s for b in page.get_text("dict")["blocks"] for ln in b.get("lines", [])
                 for s in ln["spans"] if s["text"].strip() == mv["text"]]
        if not spans:
            continue
        size = spans[0]["size"]
        for s in spans:
            page.add_redact_annot(fitz.Rect(s["bbox"]))
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE)
        doc[mv["to_page"] - 1].insert_text(fitz.Point(mv["at"]), mv["text"], fontname="helv", fontsize=size)
        done.append(mv["text"])
    return done


def drop_pages(doc, pages):
    """Pages left with nothing on them (1-based), the mapping's "drop_pages".
    Refused for a page that still has a field or any printed word."""
    keep, said = [], []
    for page in doc:
        n = page.number + 1
        if n in pages:
            if list(page.widgets()) or restyle_pdf.printed(page).get_text("words"):
                said.append(f"page {n} still has text or fields - kept")
                keep.append(page.number)
        else:
            keep.append(page.number)
    if len(keep) < doc.page_count:
        # delete_pages, not select: select drops the catalog's AcroForm, and
        # every field with it
        doc.delete_pages([i for i in range(doc.page_count) if i not in keep])
    return said


def erase_under_fields(doc):
    """Printed sample values a field sits on, taken off: the loan renewals'
    "$100,000.00", "6.00%" and "#VALUE!" printed in the very boxes the fields
    fill, so both showed. Only text mostly inside a text field, never the
    form's blank lines (underscores) - opted into per form, the mapping's
    "erase_under_fields", since a misplaced field can sit on a caption.
    Returns what went."""
    gone = []
    for page in doc:
        boxes = [fitz.Rect(w.rect) for w in page.widgets()
                 if w.field_type in (fitz.PDF_WIDGET_TYPE_TEXT, fitz.PDF_WIDGET_TYPE_COMBOBOX)]
        hit = False
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                for span in line["spans"]:
                    t = span["text"].strip()
                    r = fitz.Rect(span["bbox"])
                    if not t or re.fullmatch(r"[_\s.,:;$%#]*", t):
                        continue
                    if any((r & b).get_area() >= 0.5 * r.get_area() for b in boxes):
                        page.add_redact_annot(fitz.Rect(r.x0, r.y0 + 1, r.x1, r.y1 - 1))
                        gone.append(t)
                        hit = True
        if hit:
            page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE,
                                  graphics=fitz.PDF_REDACT_LINE_ART_NONE)
    return gone


def clip_to_cells(doc):
    """A text field that runs a little way past a table's cell wall is cut
    back to the wall: Loan Renewal's interest-rate boxes began inside the
    Term column. Only an overrun under a quarter of the field's width - a
    field mostly on the far side is another matter. Returns how many."""
    clipped = 0
    for page in doc:
        walls = restyle_pdf.upright_edges(restyle_pdf.printed(page))
        for w in page.widgets():
            if w.field_type != fitz.PDF_WIDGET_TYPE_TEXT or hidden(doc, w):
                continue
            r = fitz.Rect(w.rect)
            new = fitz.Rect(r)
            for vx, vy0, vy1 in walls:
                if vy0 > r.y0 + 2 or vy1 < r.y1 - 2 or not r.x0 + 1 < vx < r.x1 - 1:
                    continue
                if vx - r.x0 < 0.25 * r.width:
                    new.x0 = max(new.x0, vx + 1)
                elif r.x1 - vx < 0.25 * r.width:
                    new.x1 = min(new.x1, vx - 1)
            if new != r and new.width > 10:
                w.rect = new
                w.update()
                clipped += 1
    return clipped


# the client's least height for a text or dropdown field: 0.22in (2026-11-27,
# Lost Item Affidavit's WitnessDate was 9pt). A convenience, not a rule the
# designer holds: a BA may still make one smaller there.
MIN_FIELD_HEIGHT = 0.22 * 72


def designer_own_fields():
    """The names the designer places and sizes itself, which the minimum
    leaves alone: its system fields that are not also a DB value a form shows
    (PRIMARY_FULL_LEGAL_NAME is both), and the Remote eSign label and code
    box. Read from the designer's list where it sits beside this folder; the
    copy below for when it does not (field naming runs without it)."""
    names = {"VALID_ID", "PACK", "SAVE_FORM_LINE", "FORM_SAVE_FLAG", "FLOW_ID", "ERROR_CODE",
             "FORM_NAME", "FORM_ID", "PACK_TYPE", "FO_DATA_LINE", "SUBMITTED_TO_FO",
             "ERRORS_FOUND", "NAMES_MDAS", "PROD_CODE", "ENVIRONMENT", "FORM_MESSAGE", "DNA_REQ",
             "SIGNER1_ACCTROLE", "SIGNER2_ACCTROLE", "SIGNER3_ACCTROLE", "SIGNER4_ACCTROLE",
             "SIGNER5_ACCTROLE"}
    listed = os.path.join(os.path.dirname(HERE), "form_requirements", "public", "systemFields.json")
    if os.path.exists(listed):
        names |= {e["identifier"] for e in json.load(open(listed, encoding="utf-8"))
                  if e["identifier"] not in DB}
    return names | {"eSignLBL", "eSign_Code"}


DESIGNERS_OWN = designer_own_fields()


def ceilings_and_floors(shown):
    """Every horizontal edge on the printed page a field may not grow past:
    rules, the tops and bottoms of stroked boxes, and words (without their
    runs of typed underscores, which are a blank to write on)."""
    edges = [(y, x0, x1) for y, x0, x1, *_ in restyle_pdf.flat_rules(shown)]
    for d in shown.get_drawings():
        # an outline nobody sees is no edge: Testacy frames its "Of" and
        # "Late of" rows in a box stroked at opacity 0
        if d["type"] not in ("s", "fs") or not d.get("color") or min(d["color"]) > 0.95 \
                or d.get("stroke_opacity") == 0:
            continue
        for item in d["items"]:
            if item[0] == "re":
                r = fitz.Rect(item[1])
                if r.height > 1.5 and r.width >= 4:
                    edges += [(r.y0, r.x0, r.x1), (r.y1, r.x0, r.x1)]
            elif item[0] == "qu":
                r = item[1].rect
                if r.height > 1.5 and r.width >= 4:
                    edges += [(r.y0, r.x0, r.x1), (r.y1, r.x0, r.x1)]
    boxes = [fitz.Rect(b) for b in map(text_part, shown.get_text("words")) if b]
    return edges, boxes


def grow_to_min_height(doc, minimum=MIN_FIELD_HEIGHT):
    """A visible text or dropdown field shorter than the minimum grows to it.
    Its bottom stays on its line and it grows upward, as far as the nearest
    word, rule, box edge or other field above. One still short then grows
    downward into whatever room is left below - which the line under it
    usually stops at once, so a label printed under the line is never
    covered. The designer's own fields (DESIGNERS_OWN) are left as sized.
    Returns (how many grew, [(page, name, height) still short])."""
    kinds =(fitz.PDF_WIDGET_TYPE_TEXT, fitz.PDF_WIDGET_TYPE_COMBOBOX)
    grew, short = 0, []
    for page in doc:
        ws = [w for w in page.widgets() if not hidden(doc, w)]
        todo = [w for w in ws if w.field_type in kinds and w.rect.height < minimum - 0.05
                and w.field_name not in DESIGNERS_OWN]
        if not todo:
            continue
        edges, words = ceilings_and_floors(restyle_pdf.printed(page))
        rects = {w.xref: fitz.Rect(w.rect) for w in ws}

        def across(x0, x1, r):
            return min(x1, r.x1) - max(x0, r.x0) > 1

        def others(w):
            return [o for x, o in rects.items() if x != w.xref]

        for up in (True, False):
            for w in sorted(todo, key=lambda w: (w.rect.y0, w.rect.x0)):
                r = rects[w.xref]
                need = minimum - r.height
                if need <= 0.05:
                    continue
                if up:
                    # what lies above the field (a word or box it already
                    # overlaps is no ceiling: it is in it, not over it)
                    tops = [y for y, x0, x1 in edges if y <= r.y0 + 0.5 and across(x0, x1, r)]
                    tops += [b.y1 for b in words + others(w) if b.y1 <= r.y0 + 1 and across(b.x0, b.x1, r)]
                    room = r.y0 - (max(tops) + 0.75) if tops else r.y0
                    step = max(0.0, min(need, room))
                    new = fitz.Rect(r.x0, r.y0 - step, r.x1, r.y1)
                else:
                    bottoms = [y for y, x0, x1 in edges if y >= r.y1 - 0.5 and across(x0, x1, r)]
                    bottoms += [b.y0 for b in words + others(w) if b.y0 >= r.y1 - 1 and across(b.x0, b.x1, r)]
                    room = (min(bottoms) - 0.75 if bottoms else page.rect.height) - r.y1
                    step = max(0.0, min(need, room))
                    new = fitz.Rect(r.x0, r.y0, r.x1, r.y1 + step)
                if step > 0.05:
                    rects[w.xref] = new
        for w in todo:
            r = rects[w.xref]
            if r != w.rect:
                w.rect = r
                w.update()
                grew += 1
            if r.height < minimum - 0.05:
                short.append((page.number + 1, w.field_name, round(r.height, 1)))
    return grew, short


def set_lengths(doc, lengths):
    """A field's longest value, {name: characters} from the mapping's
    "maxlen" - a Libro account number is 12 digits, as on the business's
    Night Deposit and Internal Transfer forms."""
    for page in doc:
        for w in page.widgets():
            if w.field_name in lengths and w.field_type == fitz.PDF_WIDGET_TYPE_TEXT:
                doc.xref_set_key(w.xref, "MaxLen", str(int(lengths[w.field_name])))


def apply(folder):
    stem = os.path.basename(os.path.normpath(folder))
    ctx = json.load(open(os.path.join(folder, "context.json"), encoding="utf-8"))
    mapping = json.load(open(os.path.join(folder, "mapping.json"), encoding="utf-8"))
    named, drop = mapping.get("items", {}), set(mapping.get("drop", []))
    # blanks looked at and judged not to be a place for a value, with why
    skip = mapping.get("skip", {})
    extra, notes = mapping.get("add", []), mapping.get("notes", [])
    doc = fitz.open(ctx.get("source") or os.path.join(FORMS, ctx["form"]))
    said, rows = [], []
    if mapping.get("as_is"):
        # the restyle makes every radio button a check box, and a form taken
        # as is never went through it: the same, every box where it was
        restyle_pdf.radios_to_checkboxes(doc)
        baked, comments = bake_drawn_markup(doc)
        if baked:
            print(f"   ({baked} rule(s) drawn on as markup made part of the page)")
        notes = notes + comments
    erase = set(mapping.get("erase", []))
    if erase:
        missing = erase - set(erase_text(doc, erase))
        if missing:
            said.append(f"text to erase not on the form: {sorted(missing)}")
    moves = mapping.get("move_text", [])
    if moves:
        missing = {m["text"] for m in moves} - set(move_text(doc, moves))
        if missing:
            said.append(f"text to move not on the form: {sorted(missing)}")
    by_id = {i["id"]: i for i in ctx["items"]}

    for i in ctx["items"]:
        if i["id"] not in named and i["id"] not in drop and i["id"] not in skip:
            if i["existing"] is not None:
                said.append(f"{i['id']}: field {i['existing']!r} is in no mapping - left as it was")
            else:
                said.append(f"{i['id']}: {i['type']} blank at page {i['page'] + 1} "
                            f"{[round(v) for v in i['rect']]} is in no mapping - no field placed")
    for k in list(named) + list(drop) + list(skip):
        if k not in by_id:
            said.append(f"{k}: in the mapping but not on the form")
    for k, m in named.items():
        said += problems(k, m)
    for n, m in enumerate(extra, 1):
        said += problems(f"add {n}", m)

    # existing fields first, each matched to its item by name and the nearest
    # rect - two fields can share a name and overlap (Assignment's old date
    # boxes under the block's), and the first that merely touched was wrong
    def near(item, w):
        return sum(abs(a - b) for a, b in zip(item["rect"], fitz.Rect(w.rect)))

    radios, renamed = {}, {}
    # pick-one check boxes the mapping (re)builds: a box given an "option" is
    # one box of the field it names, exporting that value (LIRA's two Yes/No
    # questions, which the form grouped by column)
    pick_ones, order = {}, {}
    original_names = {w.field_name for p in doc for w in p.widgets()}
    for page in doc:
        order[page.number] = restyle_pdf.annot_order(page)
        for w in list(page.widgets()):
            cands = [i for i in ctx["items"] if i["existing"] == w.field_name
                     and i["page"] == page.number]
            if not cands:
                continue
            item = min(cands, key=lambda i: near(i, w))
            if item["id"] in drop:
                page.delete_widget(w)
                continue
            m = named.get(item["id"])
            if not m:
                continue
            # a radio group is one field whose options are its widgets: it is
            # named as a whole, below, never pulled apart
            # (unless the mapping rebuilds it as something else: LIRA Trans
            # Info's two Yes/No questions shared their groups by column)
            if m.get("option"):
                pick_ones.setdefault(m["name"], []).append({
                    "page": page.number, "rect": fitz.Rect(m.get("rect") or w.rect),
                    "on": m["option"], "tip": w.field_label, "was": w.xref,
                    "top": top_field(doc, w.xref), "readonly": (w.field_flags or 0) & 1,
                    "border": (w.border_color, w.border_width, w.fill_color)})
                page.delete_widget(w)
                continue
            # and so are the pick-one check boxes the restyle made of one:
            # one field over its boxes, renamed as a whole
            if ((w.field_type == fitz.PDF_WIDGET_TYPE_RADIOBUTTON or pick_one(doc, w.xref))
                    and not m.get("type")):
                radios.setdefault(w.field_name, []).append((w.xref, item["id"], m["name"]))
                continue
            have = HAS.get(w.field_type, "text")
            # (a mapping can ask for another type: Indemnity's tick boxes were
            # small text fields)
            want = type_for(m["name"], m.get("type") or (have if have in TYPES else "text"))
            rect = fitz.Rect(m.get("rect") or w.rect)
            # a widget that shares its field with others (one name placed
            # twice on the original) is rebuilt as a field of its own, or
            # renaming it renames its siblings too
            shared = doc.xref_get_key(w.xref, "Parent")[0] == "xref"
            renamed.setdefault(w.field_name, m["name"])
            # a field keeping its name, type and place is left exactly as it
            # is - the T4 worksheets' calculation fields keep their names on
            # purpose, and rebuilt they lose their place in the calculation order
            if m["name"] == w.field_name and have == want and not m.get("rect"):
                continue
            if have != want or m.get("rect") or shared:
                choices = list(w.choice_values or []) if want == "dropdown" else []
                kept = scripts_of(w)
                page.delete_widget(w)
                add_field(page, rect, m["name"], want, choices, kept)
            else:
                w.field_name = m["name"]
                w.update()
    for old, ws in radios.items():
        names = {n for _, _, n in ws}
        if len(names) > 1:
            said.append(f"radio group {old!r} ({', '.join(i for _, i, _ in ws)}) was given "
                        f"{len(names)} names - a group takes one; left as it was")
            continue
        new = names.pop()
        # named on the parent where the group has one; where its options are
        # fields of their own that only share a name (Bill Payment's Group1),
        # on each, and merge_repeats makes them one group after
        parent = doc.xref_get_key(ws[0][0], "Parent")
        targets = ({int(parent[1].split()[0])} if parent[0] == "xref"
                   else {x for x, _, _ in ws})
        for target in targets:
            doc.xref_set_key(target, "T", fitz.get_pdf_str(new))
        renamed[old] = new
    for k, m in named.items():
        i = by_id.get(k)
        if i is None or i["existing"] is not None:
            continue
        if m.get("option"):
            pick_ones.setdefault(m["name"], []).append({
                "page": i["page"], "rect": fitz.Rect(m.get("rect") or i["rect"]), "on": m["option"]})
            continue
        asked = m.get("type") or ("checkbox" if i["type"] == "tick" else "text")
        add_field(doc[i["page"]], m.get("rect") or i["rect"], m["name"], type_for(m["name"], asked))
    # and boxes the form never drew a place for: Bond of Indemnity's four
    # transfer options print with an empty cell beside each, no box
    for m in extra:
        if m.get("option"):
            pick_ones.setdefault(m["name"], []).append({
                "page": m["page"], "rect": fitz.Rect(m["rect"]), "on": m["option"]})
    for name, opts in pick_ones.items():
        ons = [o["on"] for o in opts]
        if len(opts) < 2 or len(set(ons)) != len(ons):
            said.append(f"pick-one {name!r}: options {ons} - a pick-one field needs two or more "
                        f"boxes, each exporting its own value")
        bad = [o for o in ons if not re.fullmatch(r"[A-Za-z0-9_.-]+", o)]
        if bad:
            said.append(f"pick-one {name!r}: export value(s) {bad} - letters, digits, dot, dash "
                        f"and underscore only")
    restyle_pdf.build_choice_groups(doc, pick_ones, order)

    for m in extra:
        if not m.get("option"):
            # ("choices": a dropdown the form drew with nothing under it -
            #  Loan Extension 2026-12-04 came back with no fields at all)
            add_field(doc[m["page"]], m["rect"], m["name"], type_for(m["name"], m.get("type", "text")),
                      m.get("choices", ()))

    # a tick-any group's boxes, named Group.Option, under their group
    nest_dotted(doc)
    said += follow_renames(doc, renamed, original_names)
    for name, was, now in fix_export_values(doc):
        print(f"   ({name}: export value {was!r} made {now!r} - letters, digits, dot, dash "
              f"and underscore only, or nothing filled into it can match)")
    pruned = prune_fields(doc)
    if pruned:
        print(f"   ({pruned} empty parent field(s) left by the renaming taken off the field list)")
    unlisted = restyle_pdf.list_all_fields(doc)
    if unlisted:
        said.append(f"{unlisted} field(s) were missing from the form's field list - put back "
                    f"(the form at 10pt had them unlisted)")
    # a form taken as is ("dont restructure") keeps every field where and as
    # big as its makers drew it: named and coded, nothing moved
    if not mapping.get("as_is"):
        clipped = clip_to_cells(doc)
        if clipped:
            print(f"   ({clipped} field(s) cut back to the cell wall they ran past)")
        grown = fit_to_lines(doc)
        if grown:
            print(f"   ({grown} field(s) stretched along their printed line)")
    # every form, one taken as is too: the client asked for it on Lost Item
    taller, short = grow_to_min_height(doc)
    if taller:
        print(f"   ({taller} field(s) made at least {MIN_FIELD_HEIGHT / 72:.2f}in tall)")
    # a field filling a table row a point short of the minimum is as tall as
    # the row lets it be: only one well short is worth a look
    for pg, name, h in short:
        if h >= MIN_FIELD_HEIGHT - 1.5:
            continue
        notes = notes + [f"{name} (page {pg}) is {h}pt tall, under the {MIN_FIELD_HEIGHT:.1f}pt "
                         f"minimum - no more room between the printing round it"]
    # Two client requests (2026-11-27) on every form but an issuer's own
    # pages: the first of several name lines runs the full width (business
    # names were cut off), and signing rows are spread apart where the paper
    # round them allows ("signature fields too close together")
    marks, issuers = restyle_pdf.house_marks(restyle_pdf.HOUSE_MARKS), restyle_pdf.load_issuers(restyle_pdf.ISSUERS)
    theirs = {pg.number for pg in doc if restyle_pdf.third_party(pg, 100.0, marks, issuers)[0]}
    reworked = name_lines.widen_doc(doc, theirs) + respace_signing.respace_doc(doc, skip=theirs)
    for line in reworked:
        print(f"   ({line})")
    # what they changed on the printed page, for final_proofs.py to show
    changed = [ln for ln in reworked if "left" not in ln]
    side = os.path.join(folder, "changed after the restyle.json")
    if changed:
        json.dump(changed, open(side, "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    elif os.path.exists(side):
        os.remove(side)
    if mapping.get("erase_under_fields"):
        gone = erase_under_fields(doc)
        if gone:
            print(f"   (printed sample values under fields erased: {', '.join(sorted(set(gone)))[:120]})")
    said += drop_pages(doc, set(mapping.get("drop_pages", [])))
    set_lengths(doc, {m["name"]: m["maxlen"] for m in list(named.values()) + extra
                      if m.get("maxlen")})
    tab_in_reading_order(doc)
    if not open_at_full_size(doc):
        said.append("the form opens with a script of its own - left as it is, so it does "
                    "not open at 100%")
    dropped = prune_default_fonts(doc)
    if dropped:
        print(f"   ({len(dropped)} default font(s) no field uses taken off: "
              f"{', '.join(dropped[:4])}{'...' if len(dropped) > 4 else ''})")
    add_default_fonts(doc)
    # A field list a designer pass attached (form.fields.json on the
    # catalog's /AF) names the fields as they were then, and the designer
    # reads it in place of the fields themselves: eight forms of the
    # 2026-12-01 batch came back with their old names. The names are the
    # fields' now, so it goes.
    # (on /AF, and under the designer's own catalog key, which it reads first)
    if any(doc.xref_get_key(doc.pdf_catalog(), k)[0] != "null" for k in ("AF", "PdfRequirementDesigner")):
        for k in ("AF", "PdfRequirementDesigner"):
            doc.xref_set_key(doc.pdf_catalog(), k, "null")
        print("   (an attached field list from an earlier designer pass taken off)")
    # and that pass's document scripts. The designer writes its own on
    # export; a business's copy of Safe Deposit Box Content List (2026-12-04)
    # kept the names (Helper_Functions, Main) with strings for the scripts,
    # and the designer's reader stopped on them
    cat = doc.pdf_catalog()
    names = doc.xref_get_key(cat, "Names")
    if doc.xref_get_key(cat, "Names/JavaScript")[0] != "null":
        if names[0] == "xref":
            doc.xref_set_key(int(names[1].split()[0]), "JavaScript", "null")
        else:
            doc.xref_set_key(cat, "Names", "null")
        print("   (document scripts from an earlier designer pass taken off)")
    out_pdf = os.path.join(folder, f"{stem}.pdf")
    doc.save(out_pdf, garbage=3, deflate=True)
    doc.close()
    shared = merge_repeats(out_pdf)

    for k, m in named.items():
        i = by_id.get(k, {})
        rows.append({"id": k, "page": i.get("page", -1) + 1, "name": m["name"], "kind": m["kind"],
                     "label on form": m.get("label", ""), "what goes there": m.get("desc", ""),
                     "was": i.get("existing") or f"(new, on a {i.get('type')})",
                     "export value": m.get("option", "")})
    for n, m in enumerate(extra, 1):
        rows.append({"id": f"A{n}", "page": m["page"] + 1, "name": m["name"], "kind": m["kind"],
                     "label on form": m.get("label", ""), "what goes there": m.get("desc", ""),
                     "was": "(new, placed by hand)"})
    for k, why in skip.items():
        i = by_id.get(k, {})
        rows.append({"id": k, "page": i.get("page", -1) + 1, "name": "", "kind": "not a field",
                     "label on form": "", "what goes there": why,
                     "was": f"(a {i.get('type')} blank)"})
    where = {f"A{n}": m["rect"] for n, m in enumerate(extra, 1)}
    rows.sort(key=lambda r: (r["page"], (by_id.get(r["id"], {}).get("rect")
                                         or where.get(r["id"]) or [0, 0])[1]))
    with open(os.path.join(folder, "fields.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        # every column any row has (the export value is on pick-one boxes only)
        # (and the NOTE and CHECK rows' columns, on a form with no rows)
        wr = csv.DictWriter(fh, fieldnames=list(dict.fromkeys(
            [k for r in rows for k in r] or ["id", "name", "what goes there"])))
        wr.writeheader()
        wr.writerows(rows)
        for n in notes:
            wr.writerow({"id": "NOTE", "what goes there": n})
        for s in said:
            wr.writerow({"id": "CHECK", "name": s})

    # the proof: each field's name over it, coloured by kind
    saved = fitz.open(out_pdf)
    kind_of = {m["name"]: m["kind"] for m in list(named.values()) + extra}
    for page in saved:
        marks = [(fitz.Rect(w.rect), w.field_name) for w in page.widgets()]
        for r, n in marks:
            colour = COLOURS.get(kind_of.get(n), (0.8, 0.0, 0.0))
            page.draw_rect(r, color=colour, width=0.9)
            # inside the box where it fits - stacked boxes 13pt apart, as in a
            # letter's address block, put every name over the box above it -
            # and over a tick box, which has no room in it
            if r.height >= 9 and r.width >= 30:
                page.insert_text(fitz.Point(r.x0 + 1.5, r.y0 + 6.5), n, fontsize=5.5, color=colour)
            else:
                page.insert_text(fitz.Point(r.x0 + 1, r.y0 - 1.5), n, fontsize=5.5, color=colour)
        page.get_pixmap(dpi=110, annots=False).save(os.path.join(folder, f"named p{page.number + 1}.png"))

    counts = {k: sum(1 for m in list(named.values()) + extra if m["kind"] == k) for k in KINDS}
    print(f"{stem}: " + ", ".join(f"{n} {k}" for k, n in counts.items()) + f", {len(drop)} dropped"
          + (f"; {shared} name(s) shown in more than one place, written as one field each"
             if shared else ""))
    for n in notes:
        print("   NOTE  " + n)
    for s in said:
        print("   CHECK " + s)
    return rows, said


# areas of the missing-from-DB list: (name pattern, area, note for the area)
GROUPS = [
    (r"PRIMARY_MAIL_(ADDR_LINE|CARE_OF)", "Member mailing address, as letter lines",
     "The forms' merge set the address as 3 lines (and a c/o line). Either the feed adds them, or the forms take PRIMARY_MAIL_FULL_LINE or PRIMARY_LEGAL_STREET/CTY/PRV/PST instead."),
    (r"PRIMARY_(DATE_OF_DEATH|DEATH_)", "Member's date of death",
     "One value to add (PRIMARY_DATE_OF_DEATH). Some forms show it whole, others as day / month / year boxes."),
    (r"SPOUSE_", "Spouse / common-law partner",
     "The DB list has only SPOUSE_FULL_NAME. Also wanted on forms as day/month/year: SPOUSE_DATE_OF_BIRTH."),
    (r"(REQUESTUSER|ACCTMGR)_", "Staff member preparing or signing", "REQUESTUSER and ACCTMGR_FULL_NAME exist; their position and email do not."),
    (r"ORG_OFFICER", "Organization signing officers", "Officer names come from the signer dropdowns (NAMES_MDAS); their titles do not."),
    (r"LOAN_PAYOUT_", "Loan payout statements", "No loan group in the DB list."),
    (r"RENEWAL_", "Loan renewal / conversion offers", "The rates and payments offered per term."),
    (r"LOAN_", "Loans", "No loan group in the DB list. If loans live in the mortgage tables, these are MORT_ fields (MORT_ACCOUNT_ORIGINALAMOUNT, MORT_ACCOUNT_PAYMENT, ...)."),
    (r"PMT_", "Loans", "Named as in the old datafeed."),
    (r"(TERM_|DISP_OF_)", "Term deposits / GICs", "Beyond the TERM_ fields already listed: sub number and maturity/interest instructions (the old datafeed's DISP_OF_PRIN_ and DISP_OF_INT_)."),
    (r"SDB_", "Safe deposit boxes", ""),
    (r"ESTATE_", "Estates", ""),
]

# The old DB's datafeed (datafeed desc.txt: name, type, length). The new DB
# aims at parity with it, so a candidate it had is the likeliest to come.
# Where a candidate is not one of its names but probably one of its values,
# what it may be:
MAYBE_OLD = {
    "PRIMARY_MAIL_ADDR_LINE1": "PRIMARY_MAIL_STREET",
    "PRIMARY_MAIL_ADDR_LINE2": "PRIMARY_MAIL_CTY_PRV_PST",
    "PRIMARY_MAIL_ADDR_LINE3": "PRIMARY_MAIL_CTY_PRV_PST or PRIMARY_MAIL_CTRYCD",
    "SPOUSE_ADDRESS": "SPOUSE_MAIL_STREET, _CTY, _PRV, _PST",
    "ESTATE_CORRESPONDENCE_ADDRESS": "EXE_MAIL_FULL_ADDR",
    "LOAN_BALANCE": "NOTE_BALANCE",
    "LOAN_PRINCIPAL_BALANCE": "NOTE_BALANCE",
    "LOAN_APPROVED_AMOUNT": "APPROVED_LIMIT or ORIGINAL_BALANCE",
    "LOAN_INTEREST_RATE": "CURRENT_INTEREST_RATE",
    "LOAN_MATURITY_DATE": "TERM_MATURITY_DATE",
    "LOAN_TERM_MONTHS": "PMT_REMAIN_TERM_MONTHS",
    "LOAN_FUND_DATE": "CONTRACT_DATE",
    "TERM_ACCOUNT_SUB": "REG_CONTRACT_NUMBER",
}
# Values the forms have typed in that the old datafeed probably filled, none
# of them in dbFields.json: (area, its old fields, pattern for our fields,
# forms where it is a value already on record). Judged form by form, not by
# name: a designation form's beneficiaries are the new ones being named, so
# typed; an estate declaration's trustees are the ones on the estate account.
# Left out as typed for the same reason: new PAD/PAC agreements, Guarantee's
# new guarantor, the estate account's own declaration, safe deposit box
# visits, the transaction being traced, transfer forms' contracts (the
# source is RSP_ACCOUNT_CONTRACT already, the destination is new).
OLD_PREFILLED = [
    ("Estate trustees on record", "EXE_FULL_LEGAL_NAME, EXE_MAIL_FULL_ADDR (one executor)",
     r"^EstateTrustee(Names|City|Province)$",
     {"Safe Deposit Box - Statutory Declaration - Estates",
      "Statutory Declaration & Indemnification Testacy - with Will"}),
    ("Existing guarantors", "GUARANTOR_FULL_LEGAL_NAME, GUARANTOR_MAIL_FULL_LINE",
     # the guarantor - a person, or the corporation by name - not the
     # officers signing for a corporation (GuarantorCorp1Name...)
     r"^Guarantor\d?Name$|^GuarantorCorpName$",
     {"Breach Letter", "Loan Extension Request - Small Business"}),
    ("The official cheque already issued", "OFFICIAL_CHEQUE_AMOUNT, OFFICIAL_CHEQUE_NUMBER, OFFICIAL_CHEQUE_PAYEE",
     r"^OfficialCheque(Number|Amount|Payee)$", {"Indemnity Agreement"}),
    ("Collateral on record", "COLL_MAKE, COLL_MODEL, COLL_MODEL_YEAR, COLL_VID, COLL_PROP_ADDR, COLL_LEGAL_DESC",
     r"^(CollateralDescription|PropertyAddress)$",
     {"Security Agreement - Specific Equip", "Loan Payout Statement - Business",
      "Loan Payout Statement - LOC - Business", "Mortgagor's Declaration as to Execution(s)"}),
    ("The deceased's plan contracts", "REG_CONTRACT_NUMBER (one contract; the forms list several)",
     r"^(RRSP|TFSA)Contracts$",
     {"Designated Beneficiary Declaration and Indemnification - Estates",
      "Renounciation of Designated Beneficiary - Estates",
      "Statutory Declaration & Indemnification Intestacy - No Will",
      "Statutory Declaration & Indemnification Testacy - with Will"}),
]


def old_datafeed():
    path = os.path.join(HERE, "datafeed desc.txt")
    if not os.path.exists(path):
        return set()
    with open(path, encoding="utf-8") as fh:
        return {ln.split("\t")[0].strip() for ln in fh if ln.strip()}


def form_dirs(root):
    """[(stem, folder)] of every named form the lists cover. Under the main
    root, the forms taken as is ("field naming as is", the "dont restructure"
    copies) stand in for the restyled copies they supersede (its
    supersedes.json), so each production form is counted once."""
    out = [(s, os.path.join(root, s)) for s in sorted(os.listdir(root))
           if os.path.isfile(os.path.join(root, s, "fields.csv"))]
    as_is = os.path.join(os.path.dirname(os.path.abspath(root)), "field naming as is")
    if os.path.abspath(root) == os.path.abspath(os.path.join(HERE, "field naming")) and os.path.isdir(as_is):
        sup = json.load(open(os.path.join(as_is, "supersedes.json"), encoding="utf-8"))             if os.path.exists(os.path.join(as_is, "supersedes.json")) else {}
        gone = {v for v in sup.values() if v}
        out = [(s, f) for s, f in out if s not in gone]
        out += [(s, os.path.join(as_is, s)) for s in sorted(os.listdir(as_is))
                if os.path.isfile(os.path.join(as_is, s, "fields.csv"))]
    return out


def gather(root):
    """One list across every form named so far, for the people who build the
    datafeed: each candidate value once, with what it is and every form and
    label it turns up under - and every DB match a person still has to
    confirm. Read back from each form's fields.csv, so it is the same list
    the forms say."""
    cands, checks, entries = {}, [], []
    for stem, folder in form_dirs(root):
        path = os.path.join(folder, "fields.csv")
        with open(path, encoding="utf-8-sig") as fh:
            for r in csv.DictReader(fh):
                if r.get("kind") == "entry":
                    entries.append((stem, r["name"]))
                if r.get("kind") == "candidate":
                    # (a box of a check box group is asked for as its group)
                    c = cands.setdefault(r["name"].split(".")[0], {"desc": r["what goes there"],
                                                     "labels": [], "forms": []})
                    if r["label on form"] and r["label on form"] not in c["labels"]:
                        c["labels"].append(r["label on form"])
                    if stem not in c["forms"]:
                        c["forms"].append(stem)
                elif r.get("kind") == "db" and "CHECK" in r.get("what goes there", ""):
                    checks.append((stem, r["name"], r["label on form"], r["what goes there"]))
                elif r.get("id") == "NOTE":
                    checks.append((stem, "", "", r["what goes there"]))
    # one list for the people who build the datafeed, by area: what the forms
    # ask the DB for that dbFields.json does not list yet
    order = []
    rows = []
    for n, c in cands.items():
        g, note = next(((g, note) for pat, g, note in GROUPS if re.match(pat, n)), ("Other", ""))
        if g not in order:
            order.append(g)
        rows.append((g, n, c, note))
    rank = {g: k for k, (_, g, _) in enumerate(GROUPS)}
    rows.sort(key=lambda r: (rank.get(r[0], 99), r[1]))
    stale = os.path.join(root, "DB candidates.csv")
    if os.path.exists(stale):
        os.remove(stale)
    old = old_datafeed()

    def in_old(n):
        if n in old:
            return "yes, same name"
        if n in MAYBE_OLD:
            return f"possibly {MAYBE_OLD[n]}"
        return "no"
    with open(os.path.join(root, "missing from DB.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        wr = csv.writer(fh)
        wr.writerow(["area", "proposed DB field", "in the old datafeed", "what it is", "forms using it",
                     "labels on the forms", "forms", "note"])
        for g, n, c, note in rows:
            wr.writerow([g, n, in_old(n), c["desc"], len(c["forms"]), " | ".join(c["labels"]),
                         " | ".join(c["forms"]), note])
    # and what the forms now have typed in that the old datafeed filled
    with open(os.path.join(root, "typed now, old datafeed filled.csv"), "w", newline="",
              encoding="utf-8-sig") as fh:
        wr = csv.writer(fh)
        wr.writerow(["area", "old datafeed fields", "fields on the forms", "our names", "forms"])
        for area, fields, pat, forms in OLD_PREFILLED:
            hits = [(s, n) for s, n in entries if s in forms and re.search(pat, n)]
            if hits:
                wr.writerow([area, fields, len({n for _, n in hits}),
                             " | ".join(sorted({n for _, n in hits})),
                             " | ".join(sorted({s for s, _ in hits}))])
    # and the names alone, one per line, for whoever just wants the list
    with open(os.path.join(root, "missing from DB.txt"), "w", encoding="utf-8") as fh:
        fh.write("\n".join(n for _, n, _, _ in rows) + "\n")
    # every field of every form in one table, and every named form in one
    # folder - the per-form folders hold the same, one form at a time
    import shutil
    named = os.path.join(root, "named forms")
    os.makedirs(named, exist_ok=True)
    every = []
    forms = form_dirs(root)
    # a named form no longer in the set (superseded by its as-is copy) goes
    for f in os.listdir(named):
        if f.endswith(".pdf") and f[:-4] not in {s for s, _ in forms}:
            os.remove(os.path.join(named, f))
    for stem, folder in forms:
        path = os.path.join(folder, "fields.csv")
        with open(path, encoding="utf-8-sig") as fh:
            every += [{"form": stem, **r} for r in csv.DictReader(fh) if r.get("id") not in ("NOTE", "CHECK")]
        pdf = os.path.join(folder, f"{stem}.pdf")
        if os.path.exists(pdf):
            shutil.copy2(pdf, named)
    with open(os.path.join(root, "all fields.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        wr = csv.DictWriter(fh, fieldnames=["form", "page", "name", "kind", "label on form",
                                            "what goes there", "id", "was"], extrasaction="ignore")
        wr.writeheader()
        wr.writerows(every)
    with open(os.path.join(root, "to confirm.csv"), "w", newline="", encoding="utf-8-sig") as fh:
        wr = csv.writer(fh)
        wr.writerow(["form", "field", "label on form", "question"])
        wr.writerows(checks)
    print(f"{len(cands)} value(s) missing from the DB list -> missing from DB.csv; "
          f"{len(checks)} thing(s) to confirm -> to confirm.csv")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("folders", nargs="+")
    args = ap.parse_args()
    bad = 0
    for f in args.folders:
        if not os.path.exists(os.path.join(f, "context.json")):
            continue                  # "named forms" and the like: not a form
        _, said = apply(f)
        bad += len(said)
    gather(os.path.dirname(os.path.normpath(args.folders[0])))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
