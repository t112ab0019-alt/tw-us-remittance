"""台灣→美國匯款總成本模型（純函式，不連網）。

統一指標（參考 BIS WP 1385 / IMF 2026 的 all-in cost 概念）：
    輸入 S = 匯出金額，以市場中間價換算的美元等值。
    匯出台幣 = S × 中間價。
    到手金額 received = 收款人最後實際拿到的美元。
    總成本 = S - received，總成本率 = (S - received) / S。
每條路徑的各項成本（美元）加總必等於總成本，並由測試檢查。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def val(x: Any) -> float:
    """fees.json 的欄位可能是數字，也可能是 {"value":..., "source":...}。"""
    if isinstance(x, dict):
        return float(x["value"])
    return float(x)


@dataclass
class Market:
    mid_usdtwd: float
    usdt_twd_premium: float
    usdt_usd_price: float

    @classmethod
    def from_cfg(cls, cfg: dict) -> "Market":
        m = cfg["market"]
        return cls(val(m["mid_usdtwd"]), val(m["usdt_twd_premium"]), val(m["usdt_usd_price"]))


@dataclass
class PathResult:
    key: str
    name: str
    amount_usd: float
    received_usd: float
    items: list[dict] = field(default_factory=list)
    eta_hours: tuple[float, float] = (0, 0)
    illustrative: bool = False

    @property
    def cost_usd(self) -> float:
        return self.amount_usd - self.received_usd

    @property
    def cost_pct(self) -> float:
        return self.cost_usd / self.amount_usd

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "name": self.name,
            "amount_usd": round(self.amount_usd, 2),
            "received_usd": round(self.received_usd, 2),
            "cost_usd": round(self.cost_usd, 2),
            "cost_pct": round(self.cost_pct * 100, 3),
            "items": [
                {"label": i["label"], "kind": i["kind"], "usd": round(i["usd"], 4)}
                for i in self.items
            ],
            "eta_hours": list(self.eta_hours),
            "illustrative": self.illustrative,
        }


def _item(label: str, kind: str, usd: float) -> dict:
    return {"label": label, "kind": kind, "usd": usd}


def bank_path(amount_usd: float, m: Market, bank: dict, bank_spread: float | None = None) -> PathResult:
    """銀行電匯（SHA：中間行費由本金扣除）。"""
    send_twd = amount_usd * m.mid_usdtwd
    spread = val(bank["spread"]) if bank_spread is None else bank_spread

    pct_fee = val(bank["fee_pct"]) * send_twd
    if val(bank["fee_pct"]) > 0:
        pct_fee = min(max(pct_fee, val(bank["fee_min_twd"])), val(bank["fee_max_twd"]))
    fee_twd = val(bank["fee_fixed_twd"]) + val(bank["postal_twd"]) + pct_fee
    fee_usd_flat = val(bank["fee_usd"])  # 以美元計收的固定費（如數位帳戶）

    principal_twd = send_twd - fee_twd - fee_usd_flat * m.mid_usdtwd
    principal_mid_usd = principal_twd / m.mid_usdtwd
    bank_rate = m.mid_usdtwd * (1 + spread)
    usd_at_bank = principal_twd / bank_rate
    fx_cost = principal_mid_usd - usd_at_bank

    inter = val(bank["intermediary_usd"])
    recv = val(bank["recipient_usd"])
    received = usd_at_bank - inter - recv

    items = [
        _item("匯出行手續費＋郵電費", "fee", (fee_twd / m.mid_usdtwd) + fee_usd_flat),
        _item("銀行換匯加價（即期賣出價 vs 中間價）", "fx", fx_cost),
        _item("中間行扣費", "fee", inter),
        _item("收款行入帳費", "fee", recv),
    ]
    return PathResult("bank", bank["name"], amount_usd, received, items, tuple(bank["eta_hours"]))


def stablecoin_path(
    amount_usd: float, m: Market, sc: dict, network: str = "TRC20", premium: float | None = None
) -> PathResult:
    """穩定幣路徑：台幣入金 → 買 USDT → 鏈上轉帳 → 美國端賣 USDT → 提領至銀行。"""
    send_twd = amount_usd * m.mid_usdtwd
    prem = m.usdt_twd_premium if premium is None else premium

    dep_fee_twd = val(sc["deposit_fee_twd"])
    p_twd = send_twd - dep_fee_twd
    usdt_price_twd = m.mid_usdtwd * (1 + prem)
    usdt_gross = p_twd / usdt_price_twd
    usd_mid_value = p_twd / m.mid_usdtwd
    premium_cost = usd_mid_value - usdt_gross  # 以 1 USDT = 1 USD（中間價）估算的溢價成本

    buy_fee_usdt = usdt_gross * val(sc["buy_fee_rate"])
    usdt_after_buy = usdt_gross - buy_fee_usdt

    net_fee = val(sc["networks"][network]["fee_usdt"])
    usdt_arrived = usdt_after_buy - net_fee

    usd_gross = usdt_arrived * m.usdt_usd_price
    price_cost = usdt_arrived - usd_gross  # 1 USDT 未等於 1 USD 的差額（價差／輕微脫鉤）
    us_fee = usd_gross * val(sc["us_sell_fee_rate"])
    withdraw_fee = val(sc["us_withdraw_fee_usd"])
    received = usd_gross - us_fee - withdraw_fee

    items = [
        _item("台幣入金手續費", "fee", dep_fee_twd / m.mid_usdtwd),
        _item("USDT/TWD 溢價（買幣價 vs 中間價）", "fx", premium_cost),
        _item("台灣交易所買幣手續費", "fee", buy_fee_usdt),
        _item(f"鏈上／提幣網路費（{network}）", "fee", net_fee),
        _item("USDT 兌 USD 價差", "fx", price_cost),
        _item("美國交易所賣幣手續費", "fee", us_fee),
        _item("美國端提領費", "fee", withdraw_fee),
    ]
    return PathResult("stablecoin", sc["name"], amount_usd, received, items, tuple(sc["eta_hours"]))


def fintech_path(amount_usd: float, ft: dict) -> PathResult:
    """金融科技匯款業者（示意）：比例費用＋固定費＋換匯加價。"""
    fee = amount_usd * val(ft["fee_pct"]) + val(ft["fee_fixed_usd"])
    remaining = amount_usd - fee
    fx_cost = remaining * val(ft["fx_markup"])
    received = remaining - fx_cost
    items = [
        _item("業者手續費", "fee", fee),
        _item("換匯加價", "fx", fx_cost),
    ]
    return PathResult("fintech", ft["name"], amount_usd, received, items,
                      tuple(ft["eta_hours"]), bool(ft.get("illustrative", False)))


def compare(
    amount_usd: float,
    cfg: dict,
    bank_id: str = "sinopac",
    network: str = "TRC20",
    mid: float | None = None,
    premium: float | None = None,
    bank_spread: float | None = None,
) -> dict:
    m = Market.from_cfg(cfg)
    if mid is not None:
        m.mid_usdtwd = mid
    paths = [
        bank_path(amount_usd, m, cfg["banks"][bank_id], bank_spread),
        stablecoin_path(amount_usd, m, cfg["stablecoin"], network, premium),
        fintech_path(amount_usd, cfg["fintech"]),
    ]
    best = max((p for p in paths if not p.illustrative), key=lambda p: p.received_usd)
    return {
        "amount_usd": amount_usd,
        "paths": [p.to_dict() for p in paths],
        "cheapest": best.key,
    }


def cost_curve(
    cfg: dict,
    bank_id: str = "sinopac",
    network: str = "TRC20",
    mid: float | None = None,
    premium: float | None = None,
    bank_spread: float | None = None,
    lo: float = 50,
    hi: float = 10000,
    n: int = 40,
) -> dict:
    """對數間隔的金額格點，回傳各路徑的成本率曲線。"""
    ratio = (hi / lo) ** (1 / (n - 1))
    amounts = [round(lo * ratio**i, 2) for i in range(n)]
    out: dict[str, list[float]] = {"bank": [], "stablecoin": [], "fintech": []}
    for a in amounts:
        r = compare(a, cfg, bank_id, network, mid, premium, bank_spread)
        for p in r["paths"]:
            out[p["key"]].append(p["cost_pct"])
    return {"amounts": amounts, **out}


def breakeven(
    cfg: dict,
    path_a: str,
    path_b: str,
    bank_id: str = "sinopac",
    network: str = "TRC20",
    mid: float | None = None,
    premium: float | None = None,
    bank_spread: float | None = None,
    lo: float = 20,
    hi: float = 100000,
) -> dict:
    """找 path_a 與 path_b 到手金額相等的匯款金額（二分法）。

    回傳 {"amount_usd": 臨界金額或 None, "note": 說明}。
    """

    def diff(a: float) -> float:
        r = {p["key"]: p for p in compare(a, cfg, bank_id, network, mid, premium, bank_spread)["paths"]}
        return r[path_a]["received_usd"] - r[path_b]["received_usd"]

    d_lo, d_hi = diff(lo), diff(hi)
    if d_lo == 0:
        return {"amount_usd": lo, "note": "在掃描下限即相等"}
    if d_lo * d_hi > 0:
        winner = path_a if d_lo > 0 else path_b
        return {
            "amount_usd": None,
            "note": f"在 {lo:g}–{hi:g} 美元範圍內沒有交叉點，{winner} 全程到手金額較高",
        }
    a, b = lo, hi
    for _ in range(100):
        mid_a = (a + b) / 2
        d = diff(mid_a)
        if d == 0:
            a = b = mid_a
            break
        if (d > 0) == (d_lo > 0):
            a = mid_a
        else:
            b = mid_a
    root = (a + b) / 2
    return {
        "amount_usd": round(root, 2),
        "note": f"金額高於此值時 {'path_b' if d_lo > 0 else 'path_a'} 的到手金額較高",
        "higher_below": path_a if d_lo > 0 else path_b,
        "higher_above": path_b if d_lo > 0 else path_a,
    }
