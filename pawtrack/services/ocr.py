import io
import os
import re
import threading
from datetime import date, datetime

import numpy as np
from PIL import Image

from ..config import ID_TYPES
from .id_face import detect_face_on_id

_ocr_engine = None
_ocr_error = None
_rapid_engine = None
_rapid_error = None
_ocr_lock = threading.Lock()


# _silence_fd
def _silence_fd(func, *args, **kwargs):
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


# _load_rapid
def _load_rapid():
    global _rapid_engine, _rapid_error
    if _rapid_engine is not None:
        return _rapid_engine
    with _ocr_lock:
        if _rapid_engine is None:
            try:
                from rapidocr import RapidOCR
                try:
                    from loguru import logger
                    logger.disable("rapidocr")
                except Exception:
                    pass
                _rapid_engine = RapidOCR()
            except Exception as exc:
                _rapid_error = str(exc)
        return _rapid_engine


# _load_ocr
def _load_ocr():
    global _ocr_engine, _ocr_error
    if _ocr_engine is not None:
        return _ocr_engine
    with _ocr_lock:
        if _ocr_engine is not None:
            return _ocr_engine
        try:
            import pytesseract
            candidates = [
                os.getenv("TESSERACT_CMD", ""),
                r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
            ]
            for exe in candidates:
                if exe and os.path.exists(exe):
                    pytesseract.pytesseract.tesseract_cmd = exe
                    break
            pytesseract.get_tesseract_version()
        except Exception as exc:
            _ocr_error = str(exc)
            raise RuntimeError("Tesseract OCR is not installed. Install Tesseract from "
                               "https://github.com/tesseract-ocr/tesseract") from exc
        _ocr_engine = pytesseract
        return _ocr_engine


# ocr_status
def ocr_status():
    if _rapid_engine is not None:
        return "ready (rapidocr)"
    if _ocr_engine is not None:
        return "ready (tesseract)"
    return "error" if (_rapid_error or _ocr_error) else "idle"


# _decode_image
def _decode_image(image_bytes):
    img = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    max_side = 1280
    w, h = img.size
    if max(w, h) > max_side:
        scale = max_side / max(w, h)
        img = img.resize((int(w * scale), int(h * scale)))
    return img


# _high_confidence_text
def _high_confidence_text(boxes, min_conf=0.55):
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


# _run_rapid_ocr
def _run_rapid_ocr(engine, image_bytes):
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


# run_ocr
def run_ocr(image_bytes):
    global _rapid_error
    try:
        engine = _load_rapid()
        if engine is not None:
            return _run_rapid_ocr(engine, image_bytes)
    except Exception as exc:
        _rapid_error = f"{type(exc).__name__}: {exc}"
    return _run_tesseract_ocr(image_bytes)


# _run_tesseract_ocr
def _run_tesseract_ocr(image_bytes):
    engine = _load_ocr()
    img = _decode_image(image_bytes)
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

# _score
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


# _fix_digits
def _fix_digits(value):
    return (str(value).replace("O", "0").replace("o", "0")
            .replace("l", "1").replace("I", "1")
            .replace("Z", "2").replace("z", "2")
            .replace("S", "5").replace("s", "5")
            .replace("B", "8").replace("b", "8"))


# _fix_month
def _fix_month(value):
    return (str(value).replace("0", "O").replace("1", "I")
            .replace("2", "Z").replace("3", "E").replace("4", "A")
            .replace("5", "S").replace("6", "G").replace("7", "T")
            .replace("8", "B").replace("9", "G"))


# _month_number
def _month_number(token):
    import difflib
    key = _fix_month(token).lower().strip(".")
    if key in MONTHS:
        return MONTHS[key]
    close = difflib.get_close_matches(key, MONTHS.keys(), n=1, cutoff=0.6)
    return MONTHS[close[0]] if close else None


# _year4
def _year4(value):
    year = int(value)
    if year < 100:
        return 2000 + year if year < 50 else 1900 + year
    return year


# _make_date
def _make_date(year, month, day):
    try:
        return datetime(_year4(year), int(month), int(day)).date().isoformat()
    except (ValueError, TypeError):
        return ""


# _normalize_date
def _normalize_date(s):
    if not s:
        return ""
    text = _fix_digits(str(s))
    m = ISO_DATE_RE.search(text)
    if m:
        result = _make_date(m.group(1), m.group(2), m.group(3))
        if result:
            return result
    m = MONTH_DATE_RE.search(text)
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
    m = DATE_RE.search(text)
    if not m:
        return ""
    a, b, y = (_fix_digits(m.group(1)), _fix_digits(m.group(2)),
               _fix_digits(m.group(3)))
    for month, day in ((a, b), (b, a)):
        result = _make_date(y, month, day)
        if result:
            return result
    return ""


# _age_from_dob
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


# _basic_clean
def _basic_clean(raw):
    if raw is None:
        return ""
    text = str(raw).replace("\ufffd", " ")
    text = re.sub(r"[\x00-\x1f\x7f]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


# _clean_name
def _clean_name(raw):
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


# _normalize_ocr_place
def _normalize_ocr_place(text):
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


# _clean_address
def _clean_address(raw):
    text = _basic_clean(raw)
    text = re.sub(r"[^\w\s.,#/\-()&]", " ", text, flags=re.UNICODE)
    text = re.sub(r"\s+([.,])", r"\1", text)
    text = re.sub(r"\s+", " ", text).strip(" .,#/-()")
    text = _normalize_ocr_place(text)
    words = text.split()

    while words:
        head = words[0]
        if not re.search(r"[A-Za-z0-9]", head):
            words.pop(0)
        elif len(head) <= 2 and not head[0].isdigit() and head.upper() not in PLACE_WORDS:
            words.pop(0)
        else:
            break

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
                pass
            elif junk:
                pieces.append(junk)
            pieces.append(word[index:index + len(place)])
            cursor = index + len(place)
        tail = word[cursor:]
        if tail:
            pieces.append(tail)
        expanded.extend(pieces)
    words = [w for w in expanded if w and not w.startswith("(")]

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
    text = re.sub(r"\b(OF)\s*,\s*", r"\1 ", text, flags=re.I)
    text = re.sub(r",\s*(?=OF\b)", "", text, flags=re.I)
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


# _clean_id_number
def _clean_id_number(raw):
    text = _basic_clean(raw)
    return re.sub(r"[^A-Za-z0-9\-]", "", text)


NAME_LABELS = ["name", "full name", "given name", "surname", "last name", "first name",
               "apelyido", "pangalan", "gitnang pangalan"]
ADDRESS_LABELS = ["address", "addr", "tirahan"]
ID_LABELS = ["id no", "id number", "card no", "license no", "passport no", "umid", "number",
             "philsys", "psn", "philid"]
EXPIRY_LABELS = ["expiry", "expires", "valid until", "valid thru", "expiration"]


# _find_labeled
def _find_labeled(lines, labels):
    low = [l.lower() for l in lines]
    for i, l in enumerate(low):
        for lab in labels:
            if lab in l:
                val = l
                for sep in (":", "-", "="):
                    if sep in val:
                        parts = val.split(sep, 1)
                        if len(parts) == 2 and parts[1].strip():
                            return parts[1].strip()
                if i + 1 < len(lines):
                    return lines[i + 1].strip()
    return ""


# parse_fields
def parse_fields(text):
    lines = [_basic_clean(ln) for ln in text.splitlines() if ln.strip()]
    full_text = "\n".join(lines)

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
    if not dob:
        for size in (2, 3):
            for i in range(len(lines) - size + 1):
                cand = _normalize_date(" ".join(lines[i:i + size]))
                if cand and 1900 <= int(cand[:4]) <= 2010:
                    dob = cand
                    break
            if dob:
                break
    if not dob:
        for ln in lines:
            cand = _normalize_date(ln)
            if cand and 1900 <= int(cand[:4]) <= 2010:
                dob = cand
                break
    if not dob:
        for ln in lines:
            dob = _normalize_date(ln)
            if dob:
                break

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
            if not nxt:
                continue
            if any(k in nxt.lower() for k in stop_address):
                break
            if nxt.upper() in ("PHL", "OF"):
                continue
            collected.append(nxt)
            if len(collected) >= 2:
                break
        for count in range(len(collected), 0, -1):
            candidates.append(", ".join(collected[:count]))
    if not candidates:
        for ln in lines:
            if re.search(r"\b(st|street|ave|avenue|rd|road|brgy|barangay|city|province|manila|villa)\b",
                         ln, re.I):
                candidates.append(ln)

# _address_score
    def _address_score(value):
        cleaned = _clean_address(value)
        score = len(cleaned)
        score += 3 * sum(1 for token in PLACE_WORDS if token in cleaned.upper())
        score += 2 * len(re.findall(r"\d+", cleaned))
        return score

    if candidates:
        address = _clean_address(max(candidates, key=_address_score))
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


# scan_id
def scan_id(image_bytes, id_type, demo_mode=False):
    text, boxes = run_ocr(image_bytes)
    fields = parse_fields(text)
    fields["id_type"] = id_type
    id_face_desc, _crop = detect_face_on_id(image_bytes)
    fields["id_face_found"] = bool(id_face_desc)
    fields["demo_mode"] = bool(demo_mode)
    fields["id_face_descriptor"] = id_face_desc
    required = ["full_name", "date_of_birth", "id_number"]
    missing = [r for r in required if not fields.get(r)]
    if demo_mode:
        fields["complete"] = (len(missing) == 0)
    else:
        fields["complete"] = (len(missing) == 0) and bool(id_face_desc)
    fields["missing"] = missing
    if missing:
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
