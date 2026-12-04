import re

from bs4 import BeautifulSoup


class ParseError(Exception):
    pass


_NUM = re.compile(r"-?\d[\d,]*\.?\d*")
_NO = re.compile(r"[?&]no=(\d+)")


def _text(td) -> str:
    return td.get_text(" ", strip=True).replace("\xa0", " ").strip()


def _num(text: str) -> float | None:
    m = _NUM.search(text or "")
    if not m or text.strip() in ("-", ""):
        return None
    return float(m.group().replace(",", ""))


def _int(text: str) -> int | None:
    v = _num(text)
    return None if v is None else int(v)


def _no(tr) -> int | None:
    for a in tr.find_all("a", href=True):
        m = _NO.search(a["href"])
        if m:
            return int(m.group(1))
    return None


# A table page may legitimately contain a few rows that look like data but are not (headers, notes), so a small loss is
# tolerated; losing more than half of the data-shaped rows means the layout changed (a date column moved, ...).
MIN_ROW_KEEP_RATIO = 0.5


def _rows(html: str, date_col: int, date_re: str, min_cols: int) -> list[list]:
    soup = BeautifulSoup(html, "html.parser")
    out = []
    candidates = 0  # rows with a stock link that are shaped like data rows (enough cells); sidebar links are one-cell rows
    for tr in soup.find_all("tr"):
        if tr.find("table"):
            continue
        tds = tr.find_all("td")
        if len(tds) < min_cols or _no(tr) is None:
            continue
        candidates += 1
        if not re.search(date_re, _text(tds[date_col])):
            continue
        out.append((tr, tds))
    if not out:
        raise ParseError("no rows found")
    if len(out) < candidates * MIN_ROW_KEEP_RATIO:
        raise ParseError(f"only {len(out)} of {candidates} data-shaped rows were usable (layout changed?)")
    return out


def is_missing_page(html: str) -> bool:
    """38.co.kr answers a withdrawn (or never existing) stock with a tiny page that only runs
    alert('해당 정보가 없습니다.'): short, and carrying exactly that message."""
    return len(html) < 1000 and "해당 정보가 없습니다" in html


def _date(text: str) -> str | None:
    m = re.search(r"(\d{4})[./](\d{2})[./](\d{2})", text or "")
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else None


def _range(text: str) -> tuple[str | None, str | None]:
    m = re.search(r"(\d{4})\.(\d{2})\.(\d{2})\s*~\s*(\d{2})\.(\d{2})", text or "")
    if not m:
        return None, None
    y, sm, sd, em, ed = (int(g) for g in m.groups())
    ey = y + 1 if em < sm else y
    return f"{y:04d}-{sm:02d}-{sd:02d}", f"{ey:04d}-{em:02d}-{ed:02d}"


def parse_schedule(html: str) -> list[dict]:
    result = []
    for tr, tds in _rows(html, 1, r"\d{4}\.\d{2}\.\d{2}\s*~", 6):
        start, end = _range(_text(tds[1]))
        band = re.findall(r"\d[\d,]*", _text(tds[3]))
        result.append({
            "no": _no(tr),
            "name": _text(tds[0]),
            "sub_start": start,
            "sub_end": end,
            "final_price": _int(_text(tds[2])),
            "band_low": int(band[0].replace(",", "")) if len(band) >= 1 else None,
            "band_high": int(band[1].replace(",", "")) if len(band) >= 2 else None,
            "underwriters": [u.strip() for u in _text(tds[5]).split(",") if u.strip()],
        })
    return result


def parse_demand(html: str) -> list[dict]:
    result = []
    for tr, tds in _rows(html, 1, r"\d{4}\.\d{2}\.\d{2}", 6):
        lock = _text(tds[6]) if len(tds) > 6 else ""
        result.append({
            "no": _no(tr),
            "name": _text(tds[0]),
            "final_price": _int(_text(tds[3])),
            "offer_amount_mil": _int(_text(tds[4])),
            "inst_competition": _num(_text(tds[5])),
            "lockup_pct": _num(lock) if "%" in lock else None,
        })
    return result


def parse_listing(html: str) -> list[dict]:
    result = []
    for tr, tds in _rows(html, 1, r"\d{4}/\d{2}/\d{2}", 9):
        result.append({
            "no": _no(tr),
            "name": _text(tds[0]),
            "listing_date": _date(_text(tds[1])),
            "final_price": _int(_text(tds[4])),
            "open_price": _int(_text(tds[6])),
            "first_close": _int(_text(tds[8])),
        })
    return result


def _label_value(soup, label: str) -> str | None:
    for cell in soup.find_all(["td", "th"]):
        if cell.find("table"):
            continue
        if _text(cell).replace(" ", "") == label:
            sib = cell.find_next_sibling(["td", "th"])
            if sib is not None:
                return _text(sib)
    return None


def _full_range(text: str | None) -> tuple[str | None, str | None]:
    found = re.findall(r"\d{4}\.\d{2}\.\d{2}", text or "")
    if len(found) >= 2:
        return _date(found[0]), _date(found[1])
    return None, None


def _last_pct(cells: list[str]) -> float | None:
    for c in reversed(cells):
        if "%" in c and _num(c) is not None:
            return _num(c)
    return None


def _old_share(offering: str | None) -> float | None:
    if not offering:
        return None
    old = re.search(r"구주매출[^()]*\((\d+(?:\.\d+)?)%\)", offering)
    if old:
        return float(old.group(1))
    new = re.search(r"신주모집[^()]*\((\d+(?:\.\d+)?)%\)", offering)
    return round(100.0 - float(new.group(1)), 2) if new else None


def _inst_count(soup) -> int | None:
    text = soup.get_text(" ", strip=True)
    m = re.search(r"참여건수\s*\(단위:건\)\s*신청주식수\s*\(단위:주\)\s*단순경쟁\s*([\d,]+)", text)
    return int(m.group(1).replace(",", "")) if m else None


def _share_range(text: str | None) -> tuple[int | None, int | None]:
    """'542,500~651,000 주 (25.0~30.0%)' -> (542500, 651000); a single value -> (value, None); nothing -> (None, None)."""
    m = re.search(r"([\d,]+)\s*~\s*([\d,]+)\s*주", text or "")
    if m:
        return int(m.group(1).replace(",", "")), int(m.group(2).replace(",", ""))
    return _int(text or ""), None


def _retail_deposit_pct(soup) -> float | None:
    """The deposit rate of the retail side (the page also shows the institutional 100%): it follows the 일반청약자 share."""
    text = soup.get_text(" ", strip=True)
    m = re.search(r"일반청약자\s*[\d,]+(?:\s*~\s*[\d,]+)?\s*주\s*\(\s*[\d.]+%?(?:\s*~\s*[\d.]+%?)?\s*\)\s*청약증거금율\s*:\s*(\d+(?:\.\d+)?)\s*%", text)  # shares/percent are ranges before the offer is fixed
    return float(m.group(1)) if m else None


def _brokers(soup) -> list[dict]:
    """The underwriter table (인수회사 | 주식수 | 청약한도 | 기타). Not every page has it: then an empty list."""
    for table in soup.find_all("table"):
        if table.find("table"):
            continue
        rows = [[_text(c) for c in tr.find_all(["td", "th"])] for tr in table.find_all("tr")]
        if not rows or len(rows[0]) < 3 or rows[0][0] != "인수회사":
            continue
        out = []
        for cells in rows[1:]:
            if len(cells) < 3 or not cells[0]:
                continue
            numbers = [int(n.replace(",", "")) for n in re.findall(r"\d[\d,]*", cells[2])]
            out.append({"name": cells[0], "shares": _int(cells[1]), "limit_text": cells[2],
                        "limit_max": max(numbers) if numbers else None})
        return out
    return []


def _is_below_band_row(label: str, band_low: int | None) -> bool:
    """The demand-table row for orders below the band bottom: '(하단) 미만', '미만(하단미만)', or a plain 'N원 미만' where N is the
    band bottom. Range rows ('초과 ~ 미만', '이상 ~ 미만') and a plain row at any other price are not it."""
    compact = re.sub(r"\s+", "", label)
    if re.search(r"초과|이상|~", compact):
        return False
    if re.search(r"[(]하단[)]미만|[(]하단미만[)]", compact):
        return True
    m = re.fullmatch(r"([\d,]+)원?미만", compact)
    return bool(m and band_low and int(m.group(1).replace(",", "")) == band_low)


def _shares(cell: str) -> int | None:
    """A share count cell of the demand table: "-" means none."""
    digits = re.sub(r"[,주\s]", "", cell)
    if digits == "-":
        return 0
    return int(digits) if digits.isdigit() else None


def _demand_summary_shares(soup) -> int | None:
    """The share count of the (참여건수, 신청주식수, 단순경쟁) summary table."""
    for table in soup.find_all("table"):
        if table.find("table"):
            continue
        rows = [[_text(c) for c in tr.find_all(["td", "th"])] for tr in table.find_all("tr")]
        if len(rows) >= 2 and len(rows[0]) == 3 and "신청주식수" in rows[0][1] and len(rows[1]) == 3:
            return _shares(rows[1][1])
    return None


def _price_range(label: str, band_low: int) -> tuple[float, float] | str | None:
    """The prices [low, high) a demand-table row covers, "none" for orders without a price, None when the label is not understood."""
    text = re.sub(r"\s|[(][^)]*[)]|밴드", "", label)
    if "미제시" in text:
        return "none"
    if text in ("미만", "하단미만") and re.search(r"하단", label):
        return (0, band_low)
    text = re.sub(r"(?<=\d)[.,](?=\d{3}(?!\d))", "", text)   # some pages write 15.800원
    one = r"(\d+)원?(초과|이상|미만|이하)?"
    m = re.fullmatch(one + r"(?:[~-]?" + one + r")?", text)
    if not m:
        return None
    a, first, b, second = m.groups()
    prices = [int(p) for p in (a, b) if p]
    if any(p < band_low / 3 for p in prices):
        return None   # nobody bids that far under the band: the label was misread
    if b:
        return (min(prices), max(prices)) if first or second or "~" in text else None
    price = prices[0]
    if first in ("초과", "이상"):
        return (price, float("inf"))
    if first == "미만":
        return (0, price)
    if first == "이하":
        return (0, price + 1)
    return (price, price + 1)


def _demand_below_band(rows: list[list[str]], band_low: int | None, summary_shares: int | None) -> tuple[float | None, float | None, float | None]:
    """(below-band share, floor, ceiling) of one demand-price table, worked out from the share counts of its price rows. The
    share is given when every row is clearly under or not under the band bottom; floor and ceiling only when some row straddles it.
    Nothing unless the rows add up to the total row (or, when that row is broken, to the summary table's count)."""
    total_row = next((r for r in rows if r and re.sub(r"\s", "", r[0]) == "합계" and len(r) >= 4), None)
    total = _shares(total_row[2]) if total_row else None
    if not band_low or total_row is None:
        return None, None, None
    counted = under = straddling = 0
    for cells in rows[1:]:
        if cells is total_row or len(cells) < 4:
            continue
        shares = _shares(cells[2])
        if shares is None:
            return None, None, None
        if shares == 0:
            continue
        span = _price_range(cells[0], band_low)
        if span is None:
            return None, None, None
        counted += shares
        if span == "none":
            continue
        if span[1] <= band_low:
            under += shares
        elif span[0] < band_low:
            straddling += shares
    if not counted or counted != (total or summary_shares):
        return None, None, None
    if straddling:
        return None, round(under / counted * 100, 2), round((under + straddling) / counted * 100, 2)
    return round(under / counted * 100, 2), None, None


def _float_pct(rows: list[list[str]]) -> float | None:
    """The free-float ratio of the shareholder table. The column order differs between pages, so the headers decide."""
    total = next((r for r in rows if r and re.fullmatch(r"(공모후)?(합계|총계)", re.sub(r"\s", "", r[0]))), None)
    if total is None:
        return None
    ratios = [_num(c) for c in total[1:] if "%" in c]
    if not ratios and len(total) >= 9:  # a table printed without percent signs: (shares, ratio) x 4
        ratios = [_num(total[i]) for i in (2, 4, 6, 8)]
    if not ratios:
        return None
    headers = [re.sub(r"\s", "", c) for r in rows for c in r]
    free = next((i for i, c in enumerate(headers) if re.search(r"유통가능(물량|주식)", c)), None)
    locked = next((i for i, c in enumerate(headers) if re.search(r"매각제한(물량|주식)", c)), None)
    if free is None or locked is None or free >= locked:
        # 100 here means the percentages are shares of each column (or of nothing but the total), not the free float
        return ratios[-1] if ratios[-1] is None or ratios[-1] < 100 else None
    # free float first: it is the second to last ratio, trusted only when the two add up to the whole
    pair = ratios[-2:]
    return pair[0] if len(pair) == 2 and None not in pair and abs(sum(pair) - 100) <= 0.5 else None


# Labels every real detail page has (checked on 900+ cached pages from 2015 on). If none is found the page layout changed (or the
# page is not a detail page): fail loudly instead of returning an all-empty record that looks like valid data.
DETAIL_ANCHORS = ("시장구분", "공모청약일", "희망공모가액")


def parse_detail(html: str) -> dict:
    soup = BeautifulSoup(html, "html.parser")
    if not any(_label_value(soup, label) for label in DETAIL_ANCHORS):  # a label with an empty value is as good as missing
        raise ParseError(f"detail page has none of its anchor labels ({', '.join(DETAIL_ANCHORS)}) - layout changed?")
    band = re.findall(r"\d[\d,]*", _label_value(soup, "희망공모가액") or "")
    sub_start, sub_end = _full_range(_label_value(soup, "공모청약일"))
    demand_start, demand_end = _full_range(_label_value(soup, "수요예측일"))
    retail_shares, retail_shares_high = _share_range(_label_value(soup, "일반청약자"))
    lock = _label_value(soup, "의무보유확약") or ""
    band_low = int(band[0].replace(",", "")) if band else None

    below_band = below_min = below_max = stated_below = None
    float_pct = None
    summary_shares = _demand_summary_shares(soup)
    for table in soup.find_all("table"):
        if table.find("table"):
            continue
        rows = [[_text(c) for c in tr.find_all(["td", "th"])] for tr in table.find_all("tr")]
        for cells in rows:
            if cells and stated_below is None and _is_below_band_row(cells[0], band_low):
                stated_below = _last_pct(cells)
        if below_band is None and below_max is None and "신청주식수" in _text(table):
            below_band, below_min, below_max = _demand_below_band(rows, band_low, summary_shares)
        if float_pct is None and "유통가능" in _text(table):
            float_pct = _float_pct(rows)

    # the page's own percentage wins over the sum of share counts unless the two are clearly different rows
    if stated_below is not None and (below_band is None or abs(below_band - stated_below) <= 0.6):
        below_band, below_min, below_max = stated_below, None, None

    return {
        "market": _label_value(soup, "시장구분"),
        "industry": _label_value(soup, "업종"),
        "band_low": int(band[0].replace(",", "")) if len(band) >= 1 else None,
        "band_high": int(band[1].replace(",", "")) if len(band) >= 2 else None,
        "final_price": _int(_label_value(soup, "확정공모가") or ""),
        "offer_amount_mil": _int(_label_value(soup, "공모금액") or ""),
        "sub_start": sub_start,
        "sub_end": sub_end,
        "listing_date": _date(_label_value(soup, "신규상장일") or ""),
        "inst_competition": _num(_label_value(soup, "기관경쟁률") or ""),
        "lockup_pct": _num(lock) if "%" in lock else None,
        "below_band_pct": below_band,
        "below_band_min_pct": below_min,
        "below_band_max_pct": below_max,
        "float_pct": float_pct,
        "revenue_mil": _int(_label_value(soup, "매출액") or ""),
        "net_income_mil": _int(_label_value(soup, "순이익") or ""),
        "capital_mil": _int(_label_value(soup, "자본금") or ""),
        "par_value": _int(_label_value(soup, "액면가") or ""),
        "old_share_pct": _old_share(_label_value(soup, "상장공모")),
        "inst_count": _inst_count(soup),
        "retail_competition": _num(_label_value(soup, "청약경쟁률") or ""),
        "total_shares": _int(_label_value(soup, "총공모주식수") or ""),
        "retail_shares": retail_shares,
        "retail_shares_high": retail_shares_high,
        "retail_deposit_pct": _retail_deposit_pct(soup),
        "refund_date": _date(_label_value(soup, "환불일") or ""),
        "demand_start": demand_start,
        "demand_end": demand_end,
        "brokers": _brokers(soup),
    }
