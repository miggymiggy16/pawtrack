"""PawTrack - ID scanning with Tesseract OCR.

Extracts personal fields from an uploaded government ID and detects the face
on the ID so it can be matched with a live capture by id_face.match_faces.
"""
import io
import os
import re
import threading
from datetime import date, datetime

import numpy as np
from PIL import Image

from ..config import ID_TYPES
from .id_face import detect_face_on_id

_ocr_engine = None          # Tesseract (fallback)
_ocr_error = None
_rapid_engine = None        # RapidOCR / PP-OCRv6 (primary)
_rapid_error = None
_ocr_lock = threading.Lock()


def _silence_fd(func, *args, **kwargs):
    """Run func while suppressing OS-level stdout/stderr (C-level prints)."""
    import os
    devnull = open(os.devnull, "w")
    old_out = os.dup(1)
    old_err = os.dup(2)
    os.dup2(devnull.fileno(), 1)
    os.dup2(devnull.fileno(), 2)
    try:
        return func(*args, **kwargs)
    finally:
        os.dup2(old_out, 1)
        os.dup2(old_err, 2)
        os.close(old_out)
        os.close(old_err)
        devnull.close()

def _load_rapid():
    """Load RapidOCR (ONNXRuntime, PP-OCRv6). Fully local; no ID data leaves the PC."""
    global _rapid_engine, _rapid_error
    if _rapid_engine is not None:
        return _rapid_engine
    with _ocr_lock:
        if _rapid_engine is None:
            try:
                from rapidocr import RapidOCR
                try:
                    from loguru import logger
                    logger.disable("rapidocr")        # keep the app console quiet
                except Exception:
                    pass
                _rapid_engine = RapidOCR()
            except Exception as exc:
                _rapid_error = str(exc)
        return _rapid_engine


def _load_ocr():
    """Configure and return pytesseract (fallback when RapidOCR is unavailable)."""
    global _ocr_engine, _ocr_error
    if _ocr_engine is not None:
        return _ocr_engine
    with _ocr_lock:
        if _ocr_engine is not None:
            return _ocr_engine
        try:
            import pytesseract
            # Tesseract is installed on Windows but may not be on PATH.
            candidates = [
                os.getenv("TESSERACT_CMD", ""),
                r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            ]
            for exe in candidates:
                if exe and os.path.exists(exe):
                    pytesseract.pytesseract.tesseract_cmd = exe
                    break
            # Verify Tesseract actually runs.
            pytesseract.get_tesseract_version()
        except Exception as exc:
            _ocr_error = str(exc)
            raise RuntimeError("Tesseract OCR is not installed. Install Tesseract from "
                               "https://github.com/tesseract-ocr/tesseract") from exc
        _ocr_engine = pytesseract
        return _ocr_engine


def ocr_status():
    if _rapid_engine is not None:
        return "ready (rapidocr)"
    if _ocr_engine is not None:
        return "ready (tesseract)"
    return "error" if (_rapid_error or _ocr_error) else "idle"


def _decode_image(image_bytes):
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    # Keep memory/CPU reasonable: cap the longest side.
    max_side = 1280
    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)))
    return img


def _high_confidence_text(boxes, min_conf=0.55):
    """Rebuild clean lines from Tesseract words it is sure about.

    Low-confidence words are where the stray symbols and phantom letters come
    from. Putting these lines first lets the field parser prefer clean values,
    while the original text stays in the result as a fallback for faint print.
    """
    words = []
    for box, text, conf in boxes:
        if conf < min_conf or not re.search(r"[A-Za-z0-9]", text):
            continue
        words.append((box[0][1], box[0][0], text))
    words.sort()
    lines, current, top_ref = [], [], None
    for top, left, text in words:
        if top_ref is None or abs(top - top_ref) <= 12:
            current.append((left, text))
            if top_ref is None:
                top_ref = top
        else:
            lines.append(" ".join(t for _, t in sorted(current)))
            current, top_ref = [(left, text)], top
    if current:
        lines.append(" ".join(t for _, t in sorted(current)))
    return "\n".join(lines)


def _run_rapid_ocr(engine, image_bytes):
    """RapidOCR pass -> (text, boxes) in the same shape as the Tesseract pass."""
    img = _decode_image(image_bytes)
    result = engine(np.array(img))
    texts_raw = getattr(result, "txts", None)
    boxes_raw = getattr(result, "boxes", None)
    scores_raw = getattr(result, "scores", None)
    texts = list(texts_raw) if texts_raw is not None else []
    raw_boxes = list(boxes_raw) if boxes_raw is not None else []
    scores = list(scores_raw) if scores_raw is not None else []
    boxes = []
    for i, text in enumerate(texts):
        box = raw_boxes[i] if i < len(raw_boxes) else None
        if hasattr(box, "tolist"):
            box = box.tolist()
        try:
            points = [(int(p[0]), int(p[1])) for p in (box or [])]
        except (TypeError, IndexError, ValueError):
            points = []
        if len(points) < 4:
            points = points + [(0, 0)] * (4 - len(points))
        conf = float(scores[i]) if i < len(scores) else 0.0
        boxes.append((points[:4], str(text), conf))
    return "\n".join(str(t).strip() for t in texts if str(t).strip()), boxes


def run_ocr(image_bytes):
    """Return (full_text, boxes). RapidOCR first, Tesseract only if it fails."""
    global _rapid_error
    try:
        engine = _load_rapid()
        if engine is not None:
            return _run_rapid_ocr(engine, image_bytes)
    except Exception as exc:
        _rapid_error = f"{type(exc).__name__}: {exc}"
    return _run_tesseract_ocr(image_bytes)


def _run_tesseract_ocr(image_bytes):
    """Tesseract fallback with the original multi-pass cleanup."""
    engine = _load_ocr()
    img = _decode_image(image_bytes)
    # Preprocess: grayscale + autocontrast + upscale helps Tesseract read
    # low-contrast text (e.g. red numbers on a busy ID background).
    from PIL import ImageOps
    proc = ImageOps.autocontrast(ImageOps.grayscale(img), cutoff=1)
    proc = proc.resize((proc.width * 2, proc.height * 2))
    try:
        data = engine.image_to_data(proc, lang="eng", config="--psm 6",
                                    output_type=engine.Output.DICT)
    except Exception as exc:
        raise RuntimeError("OCR failed: " + str(exc))
    lines = []
    boxes = []
    n = len(data.get("text", []))
    for i in range(n):
        text = str(data["text"][i]).strip()
        if not text:
            continue
        try:
            conf = float(data["conf"][i])
        except Exception:
            conf = -1.0
        left, top, w, h = (int(data["left"][i]), int(data["top"][i]),
                           int(data["width"][i]), int(data["height"][i]))
        box = [(left, top), (left + w, top), (left + w, top + h), (left, top + h)]
        lines.append(text)
        boxes.append((box, text, conf / 100.0 if conf >= 0 else 0.0))
    # Prefer line-based text from Tesseract so date/label parsing works.
    # Fall back to joining words if image_to_string is unavailable.
    try:
        clean = engine.image_to_string(img, lang="eng")
    except Exception:
        clean = "\n".join(lines)
    if not clean or not clean.strip():
        clean = "\n".join(lines)
    try:
        enhanced = engine.image_to_string(proc, lang="eng", config="--psm 6")
    except Exception:
        enhanced = ""
    # A photographed ID is rarely perfectly straight. Try small rotations and
    # sparse text, then put the pass with the most recognisable fields first.
    def _score(text):
        points = 0
        if MONTH_DATE_RE.search(text) or ISO_DATE_RE.search(text) or DATE_RE.search(text):
            points += 3
        if (PHILSYS_NUMBER_RE.search(text) or PHILID_CARD_RE.search(text)
                or ID_NUMBER_RE.search(text)):
            points += 2
        if re.search(r"(?im)^[A-Z][A-Z .,'\-]{4,}$", text):
            points += 1
        return points

    variants = []
    for angle in (-4, 4):
        try:
            turned = proc.rotate(angle, expand=True, fillcolor=255)
            variants.append(engine.image_to_string(turned, lang="eng", config="--psm 6"))
        except Exception:
            pass
    for config in ("--psm 11", "--psm 4", "--psm 3"):
        try:
            variants.append(engine.image_to_string(proc, lang="eng", config=config))
        except Exception:
            pass
    best = max(variants, key=_score) if variants else ""

    # Merge passes: high-confidence words first (fewest stray characters), then
    # the best rotated/sparse pass, then readable and enhanced text as fallback.
    confident = _high_confidence_text(boxes)
    full = (((confident + "\n") if confident else "") + (best + "\n" if best else "")
            + (clean or "") + "\n" + (enhanced or ""))
    return full, boxes


DATE_RE = re.compile(r"(?<!\d)(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{2,4})(?!\d)")
ISO_DATE_RE = re.compile(r"(?<!\d)(\d{4})[\/\-.](\d{1,2})[\/\-.](\d{1,2})(?!\d)")
MONTH_DATE_RE = re.compile(
    r"(?<!\d)(?:(?P<d1>\d{1,2})\s*[\-./,]?\s*(?P<m1>[A-Za-z0-9]+)\s*[\-./,]?\s*(?P<y1>\d{2,4})"
    r"|(?P<m2>[A-Za-z0-9]+)\s+[\-./,]?\s*(?P<d2>\d{1,2})\s*[\-./,]?\s*(?P<y2>\d{2,4})"
    r"|(?P<y3>\d{4})\s*[\-./]?\s*(?P<m3>[A-Za-z0-9]+)\s+[\-./,]?\s*(?P<d3>\d{1,2}))(?!\d)", re.I)
ID_NUMBER_RE = re.compile(r"\b([A-Z0-9][A-Z0-9\-]{4,}[A-Z0-9])\b")
PHILSYS_NUMBER_RE = re.compile(r"\b\d{4}[- ]?\d{4}[- ]?\d{4}[- ]?\d{4}\b")
PHILID_CARD_RE = re.compile(r"\b\d{4}[- ]?\d{4}[- ]?\d{4}\b")


MONTHS = {"january":1,"february":2,"march":3,"april":4,"may":5,"june":6,
          "july":7,"august":8,"september":9,"october":10,"november":11,"december":12,
          "jan":1,"feb":2,"mar":3,"apr":4,"jun":6,"jul":7,"aug":8,"sep":9,"oct":10,"nov":11,"dec":12}


def _fix_digits(value):
    """Correct the letter-for-digit substitutions Tesseract often makes."""
    return (str(value).replace("O", "0").replace("o", "0")
            .replace("l", "1").replace("I", "1")
            .replace("Z", "2").replace("z", "2")
            .replace("S", "5").replace("s", "5")
            .replace("B", "8").replace("b", "8"))


def _fix_month(value):
    """Reverse digit-for-letter OCR errors in month names (AU6U5T -> AUGUST)."""
    return (str(value).replace("0", "O").replace("1", "I")
            .replace("2", "Z").replace("3", "E").replace("4", "A")
            .replace("5", "S").replace("6", "G").replace("7", "T")
            .replace("8", "B").replace("9", "G"))


def _month_number(token):
    """Look up a month, tolerating a remaining OCR typo (AU6U5T -> AUGUST)."""
    import difflib
    key = _fix_month(token).lower().strip(".")
    if key in MONTHS:
        return MONTHS[key]
    close = difflib.get_close_matches(key, MONTHS.keys(), n=1, cutoff=0.6)
    return MONTHS[close[0]] if close else None


def _year4(value):
    year = int(value)
    if year < 100:                       # 2-digit year -> nearest century
        return 2000 + year if year < 50 else 1900 + year
    return year


def _make_date(year, month, day):
    try:
        return datetime(_year4(year), int(month), int(day)).date().isoformat()
    except (ValueError, TypeError):
        return ""


def _normalize_date(s):
    """Parse the common date formats found on IDs, or return ''."""
    if not s:
        return ""
    text = _fix_digits(str(s))                         # fix l/O/Z/S/B substitutions first
    m = ISO_DATE_RE.search(text)                       # 1995-01-15
    if m:
        result = _make_date(m.group(1), m.group(2), m.group(3))
        if result:
            return result
    m = MONTH_DATE_RE.search(text)                     # 15 JAN 1995 / JAN 15, 1995
    if m:
        if m.group("m1"):
            month = _month_number(m.group("m1"))
            day, year = m.group("d1"), m.group("y1")
        elif m.group("m2"):
            month = _month_number(m.group("m2"))
            day, year = m.group("d2"), m.group("y2")
        else:
            month = _month_number(m.group("m3"))
            day, year = m.group("d3"), m.group("y3")
        if month:
            result = _make_date(_fix_digits(year), month, _fix_digits(day))
            if result:
                return result
    m = DATE_RE.search(text)                           # 01/15/1995 / 15-01-95
    if not m:
        return ""
    a, b, y = (_fix_digits(m.group(1)), _fix_digits(m.group(2)),
               _fix_digits(m.group(3)))
    for month, day in ((a, b), (b, a)):                # MM/DD then DD/MM
        result = _make_date(y, month, day)
        if result:
            return result
    return ""


def _age_from_dob(dob_iso):
    if not dob_iso:
        return ""
    try:
        d = datetime.fromisoformat(dob_iso).date()
    except ValueError:
        return ""
    today = date.today()
    age = today.year - d.year - ((today.month, today.day) < (d.month, d.day))
    return str(age) if age >= 0 else ""


def _basic_clean(raw):
    """Drop replacement characters/control bytes and collapse whitespace."""
    if raw is None:
        return ""
    text = str(raw).replace("\ufffd", " ")
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def _clean_name(raw):
    """Keep letters and normal name punctuation; drop OCR junk and stray digits."""
    text = _basic_clean(raw)
    text = re.sub(r"\d+", " ", text)
    text = re.sub(r"[^\w\s'.\-]", " ", text, flags=re.UNICODE)
    words = [w for w in text.split() if re.search(r"[A-Za-zÀ-ÿ]", w)]
    while words and len(words[0]) <= 3 and not words[0].endswith("."):
        words.pop(0)
    while words and len(words[-1]) <= 3 and not words[-1].endswith(".") \
            and not words[-1].isupper():
        words.pop()
    return " ".join(words).strip(" .,-'")


PLACE_WORDS = [
    "LIPA", "MARAUOY", "BATANGAS", "MANILA", "METRO", "PASIG", "CAVITE",
    "LAGUNA", "CEBU", "DAVAO", "QUEZON", "MAKATI", "TAGUIG", "MUNTINLUPA",
    "PASAY", "CALOOCAN", "ANTIPOLO", "BRGY", "BARANGAY", "CITY", "PROVINCE",
    "VILLA", "SUBDIVISION", "PHL", "ST", "STREET", "RD", "ROAD", "AVE",
    "AVENUE", "BLK", "BLOCK", "LOT", "PHASE", "APT", "RM", "NO", "PO", "OF",
]


def _normalize_ocr_place(text):
    """Repair a place name split/truncated by OCR (T ARAUOY/TARAUOY -> MARAUOY)."""
    import difflib
    tokens, out, i = text.split(), [], 0
    while i < len(tokens):
        tok = tokens[i]
        if len(tok) == 1 and tok.isalpha() and i + 1 < len(tokens):
            combined = (tok + tokens[i + 1]).upper().strip(".,")
            close = difflib.get_close_matches(combined, PLACE_WORDS, n=1, cutoff=0.75)
            if close:
                out.append(close[0]); i += 2; continue
        upper = tok.upper().strip(".,")
        if upper not in PLACE_WORDS and re.fullmatch(r"[A-Za-z]{4,9}", upper):
            close = difflib.get_close_matches(upper, PLACE_WORDS, n=1, cutoff=0.75)
            if close:
                out.append(close[0]); i += 1; continue
        out.append(tok); i += 1
    return " ".join(out)


def _clean_address(raw):
    """Keep address characters, repair glued place names and drop OCR noise."""
    text = _basic_clean(raw)
    text = re.sub(r"[^\w\s.,#/\-()&]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+([.,])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip(" .,#/-()")
    text = _normalize_ocr_place(text)
    words = text.split()

    # Leading stray letters/punctuation (e.g. "i 1080 BLK ...") are not address.
    while words:
        head = words[0]
        if not re.search(r"[A-Za-z0-9]", head):
            words.pop(0)
        elif len(head) <= 2 and not head[0].isdigit() and head.upper() not in PLACE_WORDS:
            words.pop(0)
        else:
            break

    # Split words where OCR glued a place name to junk: UP4AMARAUOY, LIPAAZMARAUOY.
    expanded = []
    for word in words:
        upper = word.upper()
        hits = [(upper.find(place), place) for place in PLACE_WORDS if place in upper and upper != place]
        if not hits:
            expanded.append(word)
            continue
        hits.sort()
        pieces, cursor = [], 0
        for index, place in hits:
            if index < cursor:
                continue
            junk = word[cursor:index]
            if junk and (len(junk) <= 3 or re.search(r"\d", junk)):
                pass                      # drop OCR garbage before the place
            elif junk:
                pieces.append(junk)
            pieces.append(word[index:index + len(place)])
            cursor = index + len(place)
        tail = word[cursor:]
        if tail:
            pieces.append(tail)
        expanded.extend(pieces)
    words = [w for w in expanded if w and not w.startswith("(")]

    # Fuzzy-repair short OCR fragments of place names (PA -> LIPA).
    import difflib
    repaired = []
    for word in words:
        if word.upper() in PLACE_WORDS or not re.fullmatch(r"[A-Za-z]{2,4}", word):
            repaired.append(word)
            continue
        close = difflib.get_close_matches(word.upper(), PLACE_WORDS, n=1, cutoff=0.6)
        repaired.append(close[0].title() if close else word)
    words = repaired

    text = " ".join(words)
    text = re.sub(r"\s+(?=(?:MARAUOY|BATANGAS|MANILA|CITY|BRGY|VILLA)\b)", ", ", text, flags=re.I)
    text = re.sub(r"\s*,\s*", ", ", text)
    text = re.sub(r"\b(OF)\s*,\s*", r"\1 ", text, flags=re.I)        # OF , -> OF
    text = re.sub(r",\s*(?=OF\b)", "", text, flags=re.I)             # CITY , OF -> CITY OF
    text = re.sub(r"\s*,\s*,+", ", ", text)
    text = re.sub(r",\s*", ", ", text)
    text = re.sub(r"\s+", " ", text).strip(" .,#/-()")

    suffixes = set(PLACE_WORDS) | {"ST", "RD", "AVE", "BLVD", "DR", "LN", "CT",
                                   "PHL", "APT", "BLK", "LOT", "PHASE", "RM", "NO", "PO"}
    words = text.split()
    while words and len(words[-1]) <= 3 and words[-1].upper() not in suffixes \
            and not words[-1][0].isdigit():
        words.pop()
    return " ".join(words).strip(" .,#/-()")


def _clean_id_number(raw):
    text = _basic_clean(raw)
    return re.sub(r"[^A-Za-z0-9\-]", "", text)


NAME_LABELS = ["name", "full name", "given name", "surname", "last name", "first name",
               "apelyido", "pangalan", "gitnang pangalan"]
ADDRESS_LABELS = ["address", "addr", "tirahan"]
ID_LABELS = ["id no", "id number", "card no", "license no", "passport no", "umid", "number",
             "philsys", "psn", "philid"]
EXPIRY_LABELS = ["expiry", "expires", "valid until", "valid thru", "expiration"]


def _find_labeled(lines, labels):
    low = [l.lower() for l in lines]
    for i, l in enumerate(low):
        for lab in labels:
            if lab in l:
                # value may be on same line after colon, or next line
                val = l
                for sep in (":", "-", "="):
                    if sep in val:
                        parts = val.split(sep, 1)
                        if len(parts) == 2 and parts[1].strip():
                            return parts[1].strip()
                if i + 1 < len(lines):
                    return lines[i + 1].strip()
    return ""


def parse_fields(text):
    lines = [_basic_clean(ln) for ln in text.splitlines() if ln.strip()]
    full_text = "\n".join(lines)

    # Name: PhilSys-style first/middle/last, or a labeled/fallback name.
    first = _clean_name(_find_labeled(lines, ["first name", "pangalan", "given name"]))
    last = _clean_name(_find_labeled(lines, ["last name", "apelyido", "surname"]))
    middle = _clean_name(_find_labeled(lines, ["middle name", "gitnang pangalan"]))
    if first or last:
        name = " ".join(x for x in (first, middle, last) if x)
    else:
        name = _clean_name(_find_labeled(lines, NAME_LABELS))
    if not name:
        for ln in lines:
            if re.match(r"^[A-Z][A-Za-z .,'-]{4,}$", ln) and " " in ln:
                name = _clean_name(ln)
                if name:
                    break

    # DOB: the label may share the line with the value, or the value can be a
    # few lines below it (PhilSys puts other text between the two).
    dob = ""
    birth_keys = ("birth", "dob", "born", "kapanganakan")
    other_labels = ("address", "tirahan", "id number", "id no", "philsys",
                    "expiry", "valid until", "apelyido", "given names")
    for i, ln in enumerate(lines):
        if any(k in ln.lower() for k in birth_keys):
            dob = _normalize_date(ln)
            if not dob:
                for j in range(i + 1, min(i + 7, len(lines))):
                    nxt = lines[j]
                    if any(k in nxt.lower() for k in other_labels) and not _normalize_date(nxt):
                        break
                    dob = _normalize_date(nxt)
                    if dob:
                        break
            if dob:
                break
    if not dob:                                   # a photographed date can wrap
        for size in (2, 3):                       # across two or three OCR lines
            for i in range(len(lines) - size + 1):
                cand = _normalize_date(" ".join(lines[i:i + size]))
                if cand and 1900 <= int(cand[:4]) <= 2010:
                    dob = cand
                    break
            if dob:
                break
    if not dob:                                   # plausible birth year first
        for ln in lines:
            cand = _normalize_date(ln)
            if cand and 1900 <= int(cand[:4]) <= 2010:
                dob = cand
                break
    if not dob:                                   # then any valid date
        for ln in lines:
            dob = _normalize_date(ln)
            if dob:
                break

    # Expiry: same line, or within two lines after the label.
    expiry = ""
    for i, ln in enumerate(lines):
        if any(k in ln.lower() for k in EXPIRY_LABELS):
            expiry = _normalize_date(ln)
            if not expiry:
                for j in range(i + 1, min(i + 3, len(lines))):
                    expiry = _normalize_date(lines[j])
                    if expiry:
                        break
            if expiry:
                break

    # Address: the value often continues onto the next two OCR lines.
    address = ""
    stop_address = ("birth", "dob", "kapanganakan", "expiry", "valid",
                    "signature", "id no", "id number", "philsys",
                    "apelyido", "last name", "given names",
                    "address", "tirahan")
    candidates = []
    seed = _find_labeled(lines, ADDRESS_LABELS)
    if seed:
        candidates.append(seed)
    for i, ln in enumerate(lines):
        if not any(lab in ln.lower() for lab in ADDRESS_LABELS):
            continue
        collected = []
        for j in range(i + 1, len(lines)):
            nxt = lines[j].strip()
            if not nxt:                         # blank OCR lines are not field breaks
                continue
            if any(k in nxt.lower() for k in stop_address):
                break
            if nxt.upper() in ("PHL", "OF"):
                continue
            collected.append(nxt)
            if len(collected) >= 2:             # second line below the label
                break
        for count in range(len(collected), 0, -1):
            candidates.append(", ".join(collected[:count]))
    if not candidates:
        for ln in lines:
            if re.search(r"\b(st|street|ave|avenue|rd|road|brgy|barangay|city|province|manila|villa)\b",
                         ln, re.I):
                candidates.append(ln)

    def _address_score(value):
        cleaned = _clean_address(value)
        score = len(cleaned)
        score += 3 * sum(1 for token in PLACE_WORDS if token in cleaned.upper())
        score += 2 * len(re.findall(r"\d+", cleaned))
        return score

    if candidates:
        address = _clean_address(max(candidates, key=_address_score))
        # A place name can be seen in one OCR pass and lost in another; recover it.
        canonical = ["BRGY", "BARANGAY", "LIPA", "MARAUOY", "BATANGAS", "MANILA",
                     "METRO", "PASIG", "CAVITE", "LAGUNA", "CEBU", "DAVAO",
                     "QUEZON", "MAKATI", "TAGUIG", "PASAY", "CALOOCAN",
                     "ANTIPOLO", "PROVINCE"]
        elsewhere = set()
        for cand in candidates:
            up = _clean_address(cand).upper()
            elsewhere.update(p for p in canonical if p in up)
        for place in canonical:
            if place not in elsewhere or place in address.upper():
                continue
            later = [p for p in canonical[canonical.index(place) + 1:] if p in address.upper()]
            if later:
                address = re.sub(rf"\b{later[0]}\b", f"{place.title()}, {later[0]}",
                                 address, count=1, flags=re.I)
            else:
                address = f"{address}, {place.title()}" if address else place.title()

    # ID number: prefer PhilSys number, then generic.
    id_number = _clean_id_number(_find_labeled(lines, ID_LABELS))
    if not id_number:
        for ln in lines:
            m = PHILSYS_NUMBER_RE.search(ln)
            if m:
                id_number = m.group(0)
                break
    if not id_number:
        for ln in lines:
            m = PHILID_CARD_RE.search(ln)
            if m:
                id_number = m.group(0)
                break
    if not id_number:
        for ln in lines:
            m = ID_NUMBER_RE.search(ln)
            if m:
                id_number = m.group(1)
                break

    age = _age_from_dob(dob)
    return {
        "full_name": name,
        "date_of_birth": dob,
        "age": age,
        "address": address,
        "id_number": id_number,
        "expiry_date": expiry,
        "raw_text": full_text,
    }



def scan_id(image_bytes, id_type, demo_mode=False):
    text, boxes = run_ocr(image_bytes)
    fields = parse_fields(text)
    fields["id_type"] = id_type
    # Always detect the face on the ID — required for face matching in the sequence.
    id_face_desc, _crop = detect_face_on_id(image_bytes)
    fields["id_face_found"] = bool(id_face_desc)
    fields["demo_mode"] = bool(demo_mode)
    # The ID face crop is needed only in memory for matching; never write it to disk.
    fields["id_face_descriptor"] = id_face_desc
    # completeness check
    required = ["full_name", "date_of_birth", "id_number"]
    missing = [r for r in required if not fields.get(r)]
    if demo_mode:
        fields["complete"] = (len(missing) == 0)
    else:
        fields["complete"] = (len(missing) == 0) and bool(id_face_desc)
    fields["missing"] = missing
    if missing:
        # Short, non-persisted hint for the error message: only birth/date-like
        # lines, never the ID number or the whole card text.
        hints = []
        for ln in text.splitlines():
            low = _fix_digits(ln.lower())
            id_like = PHILSYS_NUMBER_RE.search(ln) or PHILID_CARD_RE.search(ln)
            if (any(k in low for k in ("birth", "dob", "born", "kapanganakan"))
                    or any(m in low for m in MONTHS)
                    or (re.search(r"\b(?:19|20)\d{2}\b", low) and not id_like)):
                hint = _basic_clean(ln)
                if hint and hint not in hints:
                    hints.append(hint)
        fields["date_hint"] = " | ".join(hints[:5])
    return fields
