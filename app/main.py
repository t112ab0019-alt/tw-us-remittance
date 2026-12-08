"""FastAPI：台灣→美國匯款成本比較 PoC。

啟動：uvicorn app.main:app --reload
"""
from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import costmodel

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "data" / "fees.json").read_text(encoding="utf-8"))

app = FastAPI(title="TW→US 匯款成本比較 PoC")
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


class Query(BaseModel):
    amount_usd: float = Field(..., gt=0, le=1_000_000, description="匯款金額（以中間價換算的美元等值）")
    bank_id: str = "sinopac"
    network: str = "TRC20"
    mid: float | None = Field(None, gt=0, description="覆寫：USD/TWD 市場中間價")
    premium: float | None = Field(None, ge=-0.05, le=0.2, description="覆寫：USDT/TWD 溢價（小數）")
    bank_spread: float | None = Field(None, ge=0, le=0.1, description="覆寫：銀行換匯加價（小數）")


def _check(q: Query) -> None:
    if q.bank_id not in CFG["banks"]:
        raise HTTPException(422, f"unknown bank_id: {q.bank_id}")
    if q.network not in CFG["stablecoin"]["networks"]:
        raise HTTPException(422, f"unknown network: {q.network}")


def _unverified(cfg: dict) -> int:
    """計算 fees.json 中尚未核對（verified=false）的參數數量。"""
    n = 0

    def walk(x):
        nonlocal n
        if isinstance(x, dict):
            if "verified" in x and x["verified"] is False:
                n += 1
            for v in x.values():
                walk(v)

    walk(cfg)
    return n


@app.get("/")
def index():
    return FileResponse(ROOT / "static" / "index.html")


@app.get("/api/config")
def config():
    return {
        "meta": CFG["meta"],
        "banks": {k: v["name"] for k, v in CFG["banks"].items()},
        "networks": list(CFG["stablecoin"]["networks"].keys()),
        "defaults": {
            "mid": costmodel.val(CFG["market"]["mid_usdtwd"]),
            "premium": costmodel.val(CFG["market"]["usdt_twd_premium"]),
            "bank_spread": costmodel.val(CFG["banks"]["sinopac"]["spread"]),
        },
        "unverified_params": _unverified(CFG),
    }


@app.post("/api/compare")
def compare(q: Query):
    _check(q)
    res = costmodel.compare(q.amount_usd, CFG, q.bank_id, q.network, q.mid, q.premium, q.bank_spread)
    kw = dict(bank_id=q.bank_id, network=q.network, mid=q.mid, premium=q.premium, bank_spread=q.bank_spread)
    res["breakeven"] = {
        "stablecoin_vs_bank": costmodel.breakeven(CFG, "stablecoin", "bank", **kw),
        "stablecoin_vs_fintech": costmodel.breakeven(CFG, "stablecoin", "fintech", **kw),
    }
    return res


@app.post("/api/curve")
def curve(q: Query):
    _check(q)
    return costmodel.cost_curve(CFG, q.bank_id, q.network, q.mid, q.premium, q.bank_spread)
