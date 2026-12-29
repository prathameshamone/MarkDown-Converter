"""Excel number formats: the text Excel shows for a number, a date/time or a text cell.

Covers format sections (positive;negative;zero;text) and [conditions], literals ("text", \\x,
_x, *x), colours/locales ([Red], [$€-407]), thousands separators and scaling commas, percent,
scientific (0.00E+00, ##0.0E+0), fractions (# ?/?, ?/8), dates, times, AM/PM, fractional
seconds and elapsed [h]/[m]/[s]. Anything it does not understand raises UnsupportedFormat, and
the caller shows the unrounded value instead: never a wrong one. Mirrors what SheetJS's SSF
shows in the extension.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from decimal import ROUND_HALF_UP, Decimal

__all__ = ["UnsupportedFormat", "format_cell", "format_value", "general", "hides_digits", "is_date_format", "stored", "to_serial"]


class UnsupportedFormat(ValueError):
    pass


def general(v) -> str:
    """The unrounded value (General format, as the converters always showed it)."""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    if isinstance(v, float):
        if v.is_integer() and abs(v) < 1e16:
            return str(int(v))
        return repr(v)
    return str(v)


# ------------------------------------------------------------------ tokenizer

_DATE_RE = re.compile(r"(yyyy|yy|e|g+|b2|b1|m{1,5}|d{1,4}|h{1,2}|s{1,2}|am/pm|a/p)", re.I)


def _sections(fmt: str) -> list[str]:
    out, cur, i = [], [], 0
    while i < len(fmt):
        ch = fmt[i]
        if ch == '"':
            j = fmt.find('"', i + 1)
            j = len(fmt) - 1 if j < 0 else j
            cur.append(fmt[i : j + 1])
            i = j + 1
            continue
        if ch in "\\_*" and i + 1 < len(fmt):
            cur.append(fmt[i : i + 2])
            i += 2
            continue
        if ch == "[":
            j = fmt.find("]", i)
            j = len(fmt) - 1 if j < 0 else j
            cur.append(fmt[i : j + 1])
            i = j + 1
            continue
        if ch == ";":
            out.append("".join(cur))
            cur = []
        else:
            cur.append(ch)
        i += 1
    out.append("".join(cur))
    return out


def _tokens(section: str) -> list[tuple[str, str]]:
    """(kind, text): lit (literal text), br ([...] contents), or ch (a format character)."""
    toks, i = [], 0
    while i < len(section):
        ch = section[i]
        if ch == '"':
            j = section.find('"', i + 1)
            j = len(section) if j < 0 else j
            toks.append(("lit", section[i + 1 : j]))
            i = j + 1
        elif ch == "\\" and i + 1 < len(section):
            toks.append(("lit", section[i + 1]))
            i += 2
        elif ch == "_" and i + 1 < len(section):
            toks.append(("lit", " "))
            i += 2
        elif ch == "*" and i + 1 < len(section):
            i += 2  # fill character: no fixed width in text
        elif ch == "[":
            j = section.find("]", i)
            j = len(section) if j < 0 else j
            toks.append(("br", section[i + 1 : j]))
            i = j + 1
        else:
            toks.append(("ch", ch))
            i += 1
    return toks


_COND = re.compile(r"^(<=|>=|<>|<|>|=)\s*(-?\d+(?:\.\d*)?)$")
_ELAPSED = re.compile(r"^(h+|m+|s+)$", re.I)


def _bracket(text: str) -> tuple[str, str]:
    """A [...] token: ('cond', ...), ('elapsed', ...), ('lit', currency) or ('skip', '')."""
    if _COND.match(text):
        return "cond", text
    if _ELAPSED.match(text):
        return "elapsed", text.lower()
    if text.startswith("$"):
        return "lit", text[1:].split("-", 1)[0]
    return "skip", ""  # colours ([Red], [Color 10]) and other display hints


def _clean(section: str):
    """Tokens with brackets resolved, plus the section's condition (if any)."""
    cond, out = None, []
    for kind, text in _tokens(section):
        if kind == "br":
            k, t = _bracket(text)
            if k == "cond":
                cond = t
            elif k == "elapsed":
                out.append(("elapsed", t))
            elif k == "lit" and t:
                out.append(("lit", t))
        else:
            out.append((kind, text))
    return out, cond


def _test(cond: str, v: float) -> bool:
    op, num = _COND.match(cond).groups()
    n = float(num)
    return {"<": v < n, ">": v > n, "=": v == n, "<=": v <= n, ">=": v >= n, "<>": v != n}[op]


def _is_date(toks) -> bool:
    for kind, text in toks:
        if kind == "elapsed":
            return True
        if kind == "ch" and text.lower() in "ymdhs" and text:
            return True
    return False


def is_date_format(fmt: str) -> bool:
    if not fmt or fmt.lower() == "general":
        return False
    return any(_is_date(_clean(s)[0]) for s in _sections(fmt)[:3])


# ------------------------------------------------------------------ dates and times

_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]
_DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


def to_serial(v, epoch1904: bool = False) -> float:
    """An Excel serial number for a datetime, date, time or timedelta (as openpyxl returns them)."""
    if isinstance(v, dt.timedelta):
        return v.total_seconds() / 86400
    if isinstance(v, dt.time):
        return (v.hour * 3600 + v.minute * 60 + v.second + v.microsecond / 1e6) / 86400
    if isinstance(v, dt.date) and not isinstance(v, dt.datetime):
        v = dt.datetime(v.year, v.month, v.day)
    if isinstance(v, dt.datetime):
        base = dt.datetime(1904, 1, 1) if epoch1904 else dt.datetime(1899, 12, 30)
        days = (v.replace(tzinfo=None) - base).total_seconds() / 86400
        if not epoch1904 and days < 61:
            days -= 1  # serials before 1900-03-01 skip Excel's phantom 1900-02-29
        return days
    return float(v)


class _Day:
    """A calendar day as Excel shows it, including its 1900-01-00 and 1900-02-29."""

    def __init__(self, year, month, day, weekday):
        self.year, self.month, self.day, self._wd = year, month, day, weekday

    def weekday(self):
        return self._wd


def _date_parts(serial: float, epoch1904: bool, sub_digits: int):
    """(day, fractional seconds, total in sub-second units) for a serial, rounded as shown."""
    if serial < 0 or serial >= 2958466:  # Excel shows #### outside 1900..9999
        raise UnsupportedFormat("date out of range")
    total = round(serial * 86400 * 10**sub_digits)
    days = total // (86400 * 10**sub_digits)
    if epoch1904:
        d = dt.date(1904, 1, 1) + dt.timedelta(days=days)
    elif days == 0:
        return _Day(1900, 1, 0, 5), total
    elif days == 60:
        return _Day(1900, 2, 29, 2), total
    elif days > 60:
        d = dt.date(1899, 12, 30) + dt.timedelta(days=days)
    else:
        d = dt.date(1899, 12, 31) + dt.timedelta(days=days)
    # Excel counts weekdays from the serial (1900-01-01 is a "Sunday", as if 1900 were a leap year)
    return _Day(d.year, d.month, d.day, d.weekday() if epoch1904 else (days + 5) % 7), total


def _format_date(serial: float, toks, epoch1904: bool) -> str:
    # fractional seconds: "ss.00" -> the 0s after a '.' following s
    sub = 0
    flat = [t for t in toks]
    for k, (kind, text) in enumerate(flat):
        if kind == "ch" and text == "." and k > 0 and flat[k - 1][0] == "ch" and flat[k - 1][1].lower() == "s":
            n = 0
            while k + 1 + n < len(flat) and flat[k + 1 + n] == ("ch", "0"):
                n += 1
            sub = max(sub, n)
    # join letter runs (yyyy, mm, AM/PM) into units
    units, i = [], 0
    while i < len(toks):
        kind, text = toks[i]
        if kind == "ch" and text.lower() in "ymdhse":
            j = i
            while j < len(toks) and toks[j][0] == "ch" and toks[j][1].lower() == text.lower():
                j += 1
            units.append(("unit", "".join(t for _, t in toks[i:j])))
            i = j
            continue
        if kind == "ch" and text.lower() == "a":
            rest = "".join(t for k2, t in toks[i : i + 5] if k2 == "ch")
            if rest.lower().startswith("am/pm"):
                units.append(("ampm", rest[:5]))
                i += 5
                continue
            if rest.lower().startswith("a/p"):
                units.append(("ap", rest[:3]))
                i += 3
                continue
        if kind == "ch" and text == "." and units and units[-1][0] == "unit" and units[-1][1][0].lower() == "s" and sub:
            n = 0
            while i + 1 + n < len(toks) and toks[i + 1 + n] == ("ch", "0"):
                n += 1
            units.append(("frac", n))
            i += 1 + n
            continue
        units.append((kind, text))
        i += 1

    shows_date = any(
        kind == "unit" and (text[0].lower() in "yde" or (text[0].lower() == "m" and not _is_minute(units, k)))
        for k, (kind, text) in enumerate(units)
    )
    if serial < 0 or serial >= 2958466:
        raise UnsupportedFormat("date out of range")
    if shows_date:
        when, total = _date_parts(serial, epoch1904, sub)
    else:
        when, total = None, round(serial * 86400 * 10**sub)
    secs, frac = divmod(total % (86400 * 10**sub), 10**sub)
    clock = dt.datetime(2000, 1, 1) + dt.timedelta(seconds=secs)
    total_secs = total // 10**sub
    ampm = any(kind in ("ampm", "ap") for kind, _ in units)

    out = []
    for k, (kind, text) in enumerate(units):
        if kind == "lit":
            out.append(text)
        elif kind == "elapsed":
            unit = text[0]
            n = {"h": total_secs // 3600, "m": total_secs // 60, "s": total_secs}[unit]
            out.append(str(n).zfill(len(text)))
        elif kind == "frac":
            out.append("." + str(frac).zfill(sub)[:text] if text else "")
        elif kind == "ampm":
            out.append("AM" if clock.hour < 12 else "PM")
        elif kind == "ap":
            out.append(("A" if clock.hour < 12 else "P") if text[0] == "A" else ("a" if clock.hour < 12 else "p"))
        elif kind == "unit":
            low = text.lower()
            c = low[0]
            if c == "y" or c == "e":
                if when is None:
                    raise UnsupportedFormat("year without date")
                out.append(str(when.year)[-2:] if len(low) <= 2 and c == "y" else str(when.year))
            elif c == "d":
                if when is None:
                    raise UnsupportedFormat("day without date")
                n = len(low)
                out.append(str(when.day) if n == 1 else f"{when.day:02d}" if n == 2 else _DAYS[when.weekday()][:3] if n == 3 else _DAYS[when.weekday()])
            elif c == "h":
                h = clock.hour
                if ampm:
                    h = h % 12 or 12
                out.append(str(h) if len(low) == 1 else f"{h:02d}")
            elif c == "s":
                out.append(str(clock.second) if len(low) == 1 else f"{clock.second:02d}")
            elif c == "m":
                if _is_minute(units, k):
                    out.append(str(clock.minute) if len(low) == 1 else f"{clock.minute:02d}")
                else:
                    if when is None:
                        raise UnsupportedFormat("month without date")
                    n = len(low)
                    name = _MONTHS[when.month - 1]
                    out.append(str(when.month) if n == 1 else f"{when.month:02d}" if n == 2 else name[:3] if n == 3 else name if n == 4 else name[0])
        elif kind == "ch":
            if text in "0#?@":
                raise UnsupportedFormat("number placeholder in a date format")
            out.append(text)
    return "".join(out)


def _has_ampm(toks) -> bool:
    s = "".join(t for k, t in toks if k == "ch").lower()
    return "am/pm" in s or "a/p" in s


def _is_minute(units, k) -> bool:
    """m/mm is minutes right after an hour or right before a second (literals in between)."""
    for j in range(k - 1, -1, -1):
        kind, text = units[j]
        if kind == "unit":
            return text[0].lower() == "h"
        if kind == "elapsed":
            return text[0] == "h"
    for j in range(k + 1, len(units)):
        kind, text = units[j]
        if kind == "unit":
            return text[0].lower() == "s"
        if kind == "elapsed":
            return text[0] == "s"
    return False


# ------------------------------------------------------------------ numbers

def _round(v: float, decimals: int) -> Decimal:
    return Decimal(repr(float(v))).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)


def _fill_int(digits: str, pattern: list[tuple[str, str]], group: bool) -> str:
    """Integer digits into placeholders (0 # ?) and literals, right-aligned; extra digits go left."""
    places = [k for k, (kind, t) in enumerate(pattern) if kind == "ch" and t in "0#?"]
    if digits == "0":
        digits = ""
    if group and digits:
        digits = f"{int(digits):,}"
    out = [t if kind == "lit" or (kind == "ch" and t not in "0#?") else "" for kind, t in pattern]
    d = list(digits)
    for idx, k in enumerate(reversed(places)):
        t = pattern[k][1]
        if d:
            out[k] = d.pop()
            while d and d[-1] == ",":
                out[k] = d.pop() + out[k]
        else:
            out[k] = "0" if t == "0" else " " if t == "?" else ""
    if d:
        first = places[0] if places else len(out)
        if places:
            out[first] = "".join(d) + out[first]
        else:
            out.append("".join(d))
    return "".join(out)


def _fill_dec(digits: str, pattern: list[tuple[str, str]]) -> str:
    places = [k for k, (kind, t) in enumerate(pattern) if kind == "ch" and t in "0#?"]
    out = [t if kind == "lit" or (kind == "ch" and t not in "0#?") else "" for kind, t in pattern]
    digits = digits.ljust(len(places), "0")
    # trailing zeros are dropped by # and shown as spaces by ?
    last = len(places)
    while last > 0 and digits[last - 1] == "0" and pattern[places[last - 1]][1] != "0":
        last -= 1
    for n, k in enumerate(places):
        t = pattern[k][1]
        out[k] = digits[n] if n < last else (" " if t == "?" else "")
    return "".join(out)


def _split_number(toks):
    """(prefix, integer part, '.', decimals, suffix) with literals kept in place."""
    phs = [k for k, (kind, t) in enumerate(toks) if kind == "ch" and t in "0#?"]
    if not phs:
        return toks, [], False, [], []
    first, last = phs[0], phs[-1]
    dot = next((k for k, (kind, t) in enumerate(toks) if kind == "ch" and t == "."), None)
    if dot is not None and (dot < first or dot > last):
        # "#." or ".00": the dot is still the decimal point
        if dot > last:
            last = dot
        else:
            first = dot
    prefix, core, suffix = toks[:first], toks[first : last + 1], toks[last + 1 :]
    if dot is not None and first <= dot <= last:
        k = dot - first
        return prefix, core[:k], True, core[k + 1 :], suffix
    return prefix, core, False, [], suffix


def _lits(toks) -> str:
    out = []
    for kind, t in toks:
        if kind == "lit":
            out.append(t)
        elif kind == "ch":
            if t in "0#?.,%Ee@":
                if t == "%":
                    out.append("%")
                    continue
                if t == ",":
                    continue  # a scaling comma after the number
                raise UnsupportedFormat(f"unexpected {t!r}")
            if t.isalpha() and t not in "$":
                raise UnsupportedFormat(f"unknown letter {t!r}")
            out.append(t)
    return "".join(out)


def _format_fraction(v: float, toks) -> str:
    slash = next(k for k, (kind, t) in enumerate(toks) if kind == "ch" and t == "/")
    left, right = toks[:slash], toks[slash + 1 :]
    # denominator: placeholders (max digits) or a fixed number
    den_toks = []
    k = 0
    while k < len(right) and right[k][0] == "ch" and (right[k][1] in "0#?" or right[k][1].isdigit()):
        den_toks.append(right[k][1])
        k += 1
    suffix = right[k:]
    if not den_toks:
        raise UnsupportedFormat("fraction without denominator")
    den_text = "".join(den_toks)
    # numerator placeholders: the run right before the slash; an integer part before that
    j = len(left)
    while j > 0 and left[j - 1][0] == "ch" and left[j - 1][1] in "0#?":
        j -= 1
    num_pat = left[j:]
    head = left[:j]
    hi = [k for k, (kind, t) in enumerate(head) if kind == "ch" and t in "0#?"]
    sign = "-" if v < 0 else ""
    x = abs(v)
    if den_text.isdigit():
        den = int(den_text)
        whole = int(x) if hi else 0
        num = round((x - whole) * den) if hi else round(x * den)
        if hi and num == den:
            whole, num = whole + 1, 0
    else:
        maxd = 10 ** len(den_text) - 1
        whole = int(x) if hi else 0
        f = x - whole
        best = (0, 1, f)
        for d in range(1, maxd + 1):
            n = round(f * d)
            err = abs(f - n / d)
            if err < best[2] - 1e-12:
                best = (n, d, err)
        num, den = best[0], best[1]
        if hi and num == den:
            whole, num = whole + 1, 0
    if hi:
        int_text = _fill_int(str(whole), head[: hi[-1] + 1], False)
        rest = _lits(head[hi[-1] + 1 :])
    else:
        int_text, rest = _lits(head), ""
    if hi and num == 0:
        # a whole number: Excel leaves the fraction blank
        return sign + (int_text or "0") + rest.rstrip() + _lits(suffix)
    num_text = str(num).rjust(len(num_pat)) if num_pat else str(num)
    den_out = str(den) if den_text.isdigit() else str(den).ljust(len(den_toks))
    return sign + int_text + rest + num_text + "/" + den_out.rstrip() + _lits(suffix)


def _format_number(v: float, toks, signed: bool) -> str:
    """One number section. signed: the section shows a minus sign itself (single section)."""
    chars = [t for kind, t in toks if kind == "ch"]
    if any(t == "@" for t in chars):
        raise UnsupportedFormat("@ in a number section")
    if any(t == "/" for t in chars) and any(t in "0#?" for t in chars):
        return _format_fraction(v if signed else abs(v), toks)
    pct = sum(1 for t in chars if t == "%")
    x = abs(v) * (100 ** pct)
    neg = signed and v < 0
    # scientific
    e_at = next((k for k, (kind, t) in enumerate(toks) if kind == "ch" and t in "Ee" and k + 1 < len(toks) and toks[k + 1][1] in "+-"), None)
    if e_at is not None:
        mant_toks, exp_toks = toks[:e_at], toks[e_at + 2 :]
        plus = toks[e_at + 1][1] == "+"
        exp_n = 0
        while exp_n < len(exp_toks) and exp_toks[exp_n][0] == "ch" and exp_toks[exp_n][1] in "0#?":
            exp_n += 1
        exp_suffix = exp_toks[exp_n:]
        prefix, ipat, has_dot, dpat, mid = _split_number(mant_toks)
        int_ph = sum(1 for kind, t in ipat if kind == "ch" and t in "0#?")
        decimals = sum(1 for kind, t in dpat if kind == "ch" and t in "0#?")
        step = int_ph if int_ph > 1 and any(t == "#" for kind, t in ipat) else 1
        if x == 0:
            exp = 0
        else:
            exp = math.floor(math.log10(x))
            exp = (exp // step) * step if step > 1 else exp - (int_ph - 1 if int_ph > 1 else 0)
        mant = _round(x / 10**exp, decimals) if x else Decimal(0)
        if x and mant >= Decimal(10) ** (step if step > 1 else max(int_ph, 1)):
            exp += step
            mant = _round(x / 10**exp, decimals)
        ip, _, dp = format(mant, "f").partition(".")
        text = _lits(prefix) + _fill_int(ip, ipat, False) + ("." + _fill_dec(dp, dpat) if has_dot else "") + _lits(mid)
        es = ("-" if exp < 0 else "+" if plus else "") + str(abs(exp)).zfill(exp_n)
        return ("-" if neg else "") + text + "E" + es + _lits(exp_suffix)
    prefix, ipat, has_dot, dpat, suffix = _split_number(toks)
    if not ipat and not dpat:
        return ("-" if neg else "") + _lits(toks)
    # thousands separator: a comma between integer placeholders; scaling: commas right after them
    group = False
    k = len(ipat)
    while k > 0 and ipat[k - 1] == ("ch", ","):
        k -= 1
    scale = len(ipat) - k
    ipat = ipat[:k]
    n = 0
    while n < len(suffix) and suffix[n] == ("ch", ","):
        n += 1
    scale += n
    suffix = suffix[n:]
    if any(t == ("ch", ",") for t in ipat):
        group = True
        ipat = [t for t in ipat if t != ("ch", ",")]
    x = x / (1000**scale)
    decimals = sum(1 for kind, t in dpat if kind == "ch" and t in "0#?")
    r = _round(x, decimals)
    ip, _, dp = format(r, "f").partition(".")
    text = _lits(prefix) + _fill_int(ip, ipat, group) + ("." + _fill_dec(dp, dpat) if has_dot else "") + _lits(suffix)
    return ("-" if neg else "") + text


def _format_text(s: str, toks) -> str:
    out = []
    for kind, t in toks:
        if kind == "lit":
            out.append(t)
        elif kind == "ch":
            out.append(s if t == "@" else t)
    return "".join(out)


def format_value(v, fmt: str | None, epoch1904: bool = False) -> str:
    """The text Excel shows for v (number, bool, str, datetime/date/time/timedelta) in fmt."""
    if v is None:
        return ""
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    fmt = fmt or "General"
    secs = _sections(fmt)
    if isinstance(v, str):
        text_sec = secs[3] if len(secs) >= 4 else secs[0] if len(secs) == 1 and "@" in secs[0] else None
        if text_sec is None:
            return v
        toks, _ = _clean(text_sec)
        return _format_text(v, toks)
    if isinstance(v, (dt.datetime, dt.date, dt.time, dt.timedelta)):
        v = to_serial(v, epoch1904)
    if not isinstance(v, (int, float)):
        return str(v)
    try:
        return _format(float(v) if isinstance(v, float) else v, secs, epoch1904)
    except (UnsupportedFormat, ValueError, OverflowError, IndexError, KeyError, StopIteration):
        return general(v)


def _format(v, secs, epoch1904):
    parsed = [_clean(s) for s in secs[:3]]
    if any(c for _, c in parsed):
        # [cond] sections: the first whose test passes; a section without a test catches the rest
        if v < 0:
            raise UnsupportedFormat("sign of a negative value in a [condition] section")
        for toks, cond in parsed:
            if cond is None or _test(cond, v):
                return _render(v, toks, True, epoch1904)
        return general(v)
    if len(parsed) == 1 or (v > 0) or (v == 0 and len(parsed) < 3):
        toks = parsed[0][0]
        return _render(v, toks, True, epoch1904)
    if v < 0:
        toks = parsed[1][0]
        return _render(v, toks, False, epoch1904)
    return _render(v, parsed[2][0], False, epoch1904)


def _general_at(toks):
    word = "".join(t if kind == "ch" else "\0" for kind, t in toks).lower()  # one char per token
    k = word.find("general")
    return k if k >= 0 and all(toks[j][0] == "ch" for j in range(k, k + 7)) else None


def _render(v, toks, signed, epoch1904):
    gen = _general_at(toks)
    if gen is not None:
        # "General" with literals around it ("Total: "General)
        return _lits(toks[:gen]) + general(v if signed else abs(v)) + _lits(toks[gen + 7 :])
    if _is_date(toks):
        if v < 0:
            raise UnsupportedFormat("negative date")
        return _format_date(v, toks, epoch1904)
    return _format_number(v, toks, signed)


# ------------------------------------------------------------------ digits a format hides

def _digits15(v: float) -> tuple[str, int]:
    """|v| at 15 significant digits (what Excel stores), as (digits, e10): |v| = int(digits) * 10**e10,
    without trailing zeros. Floating-point noise (0.30000000000000004) is gone at 15 digits."""
    m, _, e = f"{abs(float(v)):.14e}".partition("e")
    digits = m.replace(".", "").rstrip("0") or "0"
    return digits, (int(e) - (len(digits) - 1)) if digits != "0" else 0


def stored(v) -> str:
    """The stored value at 15 significant digits: 3.14159265358979, 1234567.891, 1.5e-05, 1e+20."""
    digits, e10 = _digits15(v)
    sign = "-" if v < 0 and digits != "0" else ""
    adj = len(digits) - 1 + e10  # floor(log10 |v|)
    if digits == "0":
        return "0"
    if adj < -4 or adj >= 15:
        mant = digits[0] + ("." + digits[1:] if len(digits) > 1 else "")
        return f"{sign}{mant}e{'-' if adj < 0 else '+'}{abs(adj):02d}"
    if e10 >= 0:
        return sign + digits + "0" * e10
    point = len(digits) + e10
    return sign + (digits[:point] if point > 0 else "0") + "." + ("0" * -point if point < 0 else "") + digits[max(point, 0):]


def _section_for(v, fmt: str):
    """(tokens, signed) of the section Excel uses for v, or None when the value is shown unformatted."""
    parsed = [_clean(s) for s in _sections(fmt)[:3]]
    if any(c for _, c in parsed):
        if v < 0:
            return None
        return next(((t, True) for t, c in parsed if c is None or _test(c, v)), None)
    if len(parsed) == 1 or v > 0 or (v == 0 and len(parsed) < 3):
        return parsed[0][0], True
    return (parsed[1][0], False) if v < 0 else (parsed[2][0], False)


def hides_digits(v, fmt: str | None) -> bool:
    """True when fmt shows v with fewer digits than it holds (3.14159265358979 as 3.1415926536,
    12.5% as 13%, 1/3 as 1/3, 1234567 as 1,235K), or hides it (a section with no digits, a
    negative section without a sign). Dates, times, General, text and formats the formatter
    cannot show are never lossy; neither is noise past 15 significant digits."""
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not fmt or fmt.lower() == "general":
        return False
    if isinstance(v, float) and not math.isfinite(v):
        return False
    try:
        sec = _section_for(v, fmt)
        if sec is None:
            return False
        toks, signed = sec
        if _general_at(toks) is not None or _is_date(toks):
            return False
        chars = [t for kind, t in toks if kind == "ch"]
        if "@" in chars:
            return False
        if not signed and v < 0 and not any(c in _lits_loose(toks) for c in "-(−"):
            return True  # "0;0": the minus sign is gone
        digits, e10 = _digits15(v)
        if digits == "0":
            return False
        if "/" in chars and any(t in "0#?" for t in chars):
            return _fraction_hides(v, toks)
        pct = chars.count("%")
        e10 += 2 * pct
        e_at = next((k for k, (kind, t) in enumerate(toks) if kind == "ch" and t in "Ee" and k + 1 < len(toks) and toks[k + 1][1] in "+-"), None)
        if e_at is not None:
            prefix, ipat, has_dot, dpat, _ = _split_number(toks[:e_at])
            int_ph = sum(1 for kind, t in ipat if kind == "ch" and t in "0#?")
            decimals = sum(1 for kind, t in dpat if kind == "ch" and t in "0#?")
            step = int_ph if int_ph > 1 and any(t == "#" for kind, t in ipat) else 1
            adj = len(digits) - 1 + e10
            exp = (adj // step) * step if step > 1 else adj - (int_ph - 1 if int_ph > 1 else 0)
            return max(0, -(e10 - exp)) > decimals
        prefix, ipat, has_dot, dpat, suffix = _split_number(toks)
        if not ipat and not dpat:
            return True  # no digits shown at all
        k = len(ipat)
        while k > 0 and ipat[k - 1] == ("ch", ","):
            k -= 1
        scale = len(ipat) - k
        n = 0
        while n < len(suffix) and suffix[n] == ("ch", ","):
            n += 1
        e10 -= 3 * (scale + n)
        decimals = sum(1 for kind, t in dpat if kind == "ch" and t in "0#?")
        return max(0, -e10) > decimals
    except (UnsupportedFormat, ValueError, IndexError, KeyError, StopIteration):
        return False


def _lits_loose(toks) -> str:
    return "".join(t for kind, t in toks if kind == "lit" or (kind == "ch" and t not in "0#?.,%Ee@"))


def _fraction_hides(v: float, toks) -> bool:
    """A fraction format hides digits unless one of the fractions it can show equals the value
    at 15 significant digits (1/3 shows 0.333333333333333 exactly; 2.7 as 2 3/4 does not)."""
    slash = next(k for k, (kind, t) in enumerate(toks) if kind == "ch" and t == "/")
    left, right = toks[:slash], toks[slash + 1:]
    den_text = ""
    for kind, t in right:
        if kind == "ch" and (t in "0#?" or t.isdigit()):
            den_text += t
        else:
            break
    if not den_text:
        return False
    j = len(left)
    while j > 0 and left[j - 1][0] == "ch" and left[j - 1][1] in "0#?":
        j -= 1
    x = abs(float(v))
    whole = math.floor(x) if any(kind == "ch" and t in "0#?" for kind, t in left[:j]) else 0
    f = x - whole
    target = f"{x:.14e}"
    dens = [int(den_text)] if den_text.isdigit() else range(1, 10 ** len(den_text))
    for d in dens:
        if d and f"{whole + math.floor(f * d + 0.5) / d:.14e}" == target:
            return False
    return True


def format_cell(v, fmt: str | None, epoch1904: bool = False) -> str:
    """format_value, plus the stored value in brackets when the format hides some of its digits:
    3.1415926536 (3.14159265358979). Nothing is lost to a cell's rounding."""
    text = format_value(v, fmt, epoch1904)
    if hides_digits(v, fmt) and text != general(v):
        return f"{text} ({stored(v)})"
    return text
