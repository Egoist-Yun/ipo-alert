from dataclasses import dataclass, field


@dataclass
class Ipo:
    no: int
    name: str
    url: str
    market: str | None = None
    industry: str | None = None
    is_spac: bool = False
    is_bio: bool = False
    sub_start: str | None = None
    sub_end: str | None = None
    listing_date: str | None = None
    band_low: int | None = None
    band_high: int | None = None
    final_price: int | None = None
    underwriters: list[str] = field(default_factory=list)
    offer_amount_mil: int | None = None
    inst_competition: float | None = None
    lockup_pct: float | None = None
    below_band_pct: float | None = None
    below_band_min_pct: float | None = None   # only bounds are known when a price row straddles the band bottom
    below_band_max_pct: float | None = None
    float_pct: float | None = None
    revenue_mil: int | None = None
    net_income_mil: int | None = None
    capital_mil: int | None = None
    par_value: int | None = None
    old_share_pct: float | None = None
    inst_count: int | None = None
    retail_competition: float | None = None
    total_shares: int | None = None
    retail_shares: int | None = None
    retail_shares_high: int | None = None        # upper end while the retail share is still a range (before the offer is fixed)
    retail_deposit_pct: float | None = None      # deposit rate of the retail side (50 = 50%)
    refund_date: str | None = None               # YYYY-MM-DD
    demand_start: str | None = None
    demand_end: str | None = None
    brokers: list[dict] = field(default_factory=list)  # [{name, shares, limit_text, limit_max}]
    open_price: int | None = None
    first_close: int | None = None
    signals: list[dict] = field(default_factory=list)
    flag_count: int = 0
    unknown_count: int = 0
    prediction: dict | None = None
    patterns: list[dict] = field(default_factory=list)
    warning: str | None = None  # None | "warn" | "strong"
    withdrawn: str | None = None  # KST date (YYYY-MM-DD) the offering was found to be called off: its page is gone and it left every list
    warning_pre: str | None = None  # the same judgment on the pre-subscription model only (differs from warning once the subscription has closed)


def first_day_return(ipo: Ipo) -> float | None:
    if ipo.first_close is None or not ipo.final_price:
        return None
    return ipo.first_close / ipo.final_price - 1
