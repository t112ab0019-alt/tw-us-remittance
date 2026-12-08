"""測試：1) 各項成本加總恆等式 2) 與獨立手算基準比對 3) 曲線形狀 4) 臨界金額 5) API。

獨立基準（reference_*）用 Fraction 與另一套寫法，不呼叫 costmodel 內的函式。
"""
import json
import time
from fractions import Fraction as F
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import costmodel as cm
from app.main import app

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "data" / "fees.json").read_text(encoding="utf-8"))
AMOUNTS = [50, 200, 500, 1000, 2000, 5000, 10000]


# ---------- 獨立手算基準（與 costmodel 不共用程式） ----------
def reference_bank_sinopac(S):
    S = F(S)
    mid = F("32.955")
    send = S * mid
    principal = send - 200 - 400            # 永豐：手續費 200 + 郵電費 400
    usd = principal / (mid * (1 + F("0.0016")))
    return usd - 15                         # 中間行 15、收款行 0


def reference_stablecoin_trc20(S):
    S = F(S)
    mid = F("32.955")
    usdt = (S * mid) / (mid * (1 + F("0.023")))   # 買幣價 = 中間價 × (1+溢價)
    usdt *= 1 - F("0.0016")                       # 台灣交易所吃單手續費
    usdt -= 3                                     # TRC20 提幣費 3 USDT（MAX 官方 API）
    usd = usdt * F("0.9992")                      # USDT→USD 價格
    usd *= 1 - F("0.001")                         # 美國端賣幣費
    return usd                                    # ACH 提領 0


def reference_fintech(S):
    S = F(S)
    return S - S * F("0.007")


@pytest.mark.parametrize("S", AMOUNTS)
def test_matches_independent_reference(S):
    """計算正確性：與獨立手算基準的差距 < 0.01 美元。"""
    r = {p["key"]: p for p in cm.compare(S, CFG, "sinopac", "TRC20")["paths"]}
    assert abs(r["bank"]["received_usd"] - float(reference_bank_sinopac(S))) < 0.01
    assert abs(r["stablecoin"]["received_usd"] - float(reference_stablecoin_trc20(S))) < 0.01
    assert abs(r["fintech"]["received_usd"] - float(reference_fintech(S))) < 0.01


@pytest.mark.parametrize("bank_id", list(CFG["banks"]))
@pytest.mark.parametrize("network", ["TRC20", "ERC20"])
@pytest.mark.parametrize("S", AMOUNTS)
def test_items_sum_to_total_cost(bank_id, network, S):
    """每條路徑各項成本加總 = 金額 − 到手金額（成本拆解不遺漏、不重複）。"""
    m = cm.Market.from_cfg(CFG)
    paths = [
        cm.bank_path(S, m, CFG["banks"][bank_id]),
        cm.stablecoin_path(S, m, CFG["stablecoin"], network),
        cm.fintech_path(S, CFG["fintech"]),
    ]
    for p in paths:
        assert sum(i["usd"] for i in p.items) == pytest.approx(p.cost_usd, abs=1e-9)


@pytest.mark.parametrize("path", ["bank", "stablecoin"])
def test_cost_pct_falls_with_amount(path):
    """含固定費用的路徑，成本率隨金額上升而下降（與 IMF 2026：$50 時 4.12% → $5,000 時 1.54% 的趨勢一致）。"""
    c = cm.cost_curve(CFG)[path]
    assert all(c[i] > c[i + 1] for i in range(len(c) - 1))


def test_fintech_is_flat_under_pure_percentage_fee():
    c = cm.cost_curve(CFG)["fintech"]
    assert max(c) - min(c) < 1e-6


@pytest.mark.parametrize("other", ["bank"])
def test_breakeven_is_exact_crossing(other):
    """臨界金額處兩條路徑到手金額相等，且臨界點兩側的優劣順序相反。"""
    be = cm.breakeven(CFG, "stablecoin", other)
    S = be["amount_usd"]
    assert S is not None and 20 < S < 100000
    at = {p["key"]: p["received_usd"] for p in cm.compare(S, CFG)["paths"]}
    assert abs(at["stablecoin"] - at[other]) < 0.01
    lo = {p["key"]: p["received_usd"] for p in cm.compare(S * 0.5, CFG)["paths"]}
    hi = {p["key"]: p["received_usd"] for p in cm.compare(S * 2, CFG)["paths"]}
    below_winner = "stablecoin" if lo["stablecoin"] > lo[other] else other
    above_winner = "stablecoin" if hi["stablecoin"] > hi[other] else other
    assert below_winner != above_winner
    assert be["higher_below"] == below_winner and be["higher_above"] == above_winner


def test_no_crossing_reports_winner():
    """掃描範圍內沒有交叉點時，回報全程較優的路徑。"""
    be = cm.breakeven(CFG, "stablecoin", "bank", lo=20, hi=500)
    assert be["amount_usd"] is None
    assert "stablecoin" in be["note"]


def test_higher_usdt_premium_raises_stablecoin_cost():
    base = cm.compare(1000, CFG)["paths"][1]["cost_usd"]
    stress = cm.compare(1000, CFG, premium=0.04)["paths"][1]["cost_usd"]
    assert stress > base
    assert stress - base == pytest.approx(1000 * (0.04 - 0.023) / 1.04, rel=0.05)

def test_illustrative_path_never_cheapest():
    "示意路徑（台灣不可用）不參與最高到手比較。"
    for S in AMOUNTS:
        r = cm.compare(S, CFG)
        assert r["cheapest"] != "fintech"
        ft = next(p for p in r["paths"] if p["key"] == "fintech")
        assert ft["illustrative"] is True


# ---------- API ----------
client = TestClient(app)


def test_api_compare_ok_and_fast():
    t0 = time.perf_counter()
    r = client.post("/api/compare", json={"amount_usd": 1000})
    dt = time.perf_counter() - t0
    assert r.status_code == 200
    body = r.json()
    assert {p["key"] for p in body["paths"]} == {"bank", "stablecoin", "fintech"}
    assert "breakeven" in body
    assert dt < 1.0


def test_api_rejects_bad_input():
    assert client.post("/api/compare", json={"amount_usd": -5}).status_code == 422
    assert client.post("/api/compare", json={"amount_usd": 100, "bank_id": "nope"}).status_code == 422
    assert client.post("/api/compare", json={"amount_usd": 100, "network": "SOL"}).status_code == 422


def test_api_config_flags_unverified():
    body = client.get("/api/config").json()
    assert body["unverified_params"] > 0
