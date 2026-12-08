"""產出報告用的情境結果（只讀 data/fees.json，不連網）。執行：python scripts/run_scenarios.py"""
import json, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from app import costmodel as cm

CFG = json.loads((ROOT / "data" / "fees.json").read_text(encoding="utf-8"))

print("== 情境一：三種金額、三條路徑（永豐、TRC20）==")
for S in (200, 1000, 5000):
    r = cm.compare(S, CFG, "sinopac", "TRC20")
    for p in r["paths"]:
        print(f"S={S:>5}  {p['key']:<10} 到手 {p['received_usd']:>8.2f}  成本 {p['cost_usd']:>7.2f}  ({p['cost_pct']:.2f}%)")
    print("   最高到手：", r["cheapest"])

print("\n== 情境一：S=1000 成本拆解 ==")
r = cm.compare(1000, CFG)
for p in r["paths"]:
    print(p["key"])
    for i in p["items"]:
        print(f"   {i['label']:<36} {i['usd']:>8.3f}")

print("\n== 臨界金額（穩定幣 vs 銀行）：各銀行 × 網路 ==")
for b in CFG["banks"]:
    for n in ("TRC20", "ERC20"):
        be = cm.breakeven(CFG, "stablecoin", "bank", bank_id=b, network=n)
        print(f"{b:<8} {n:<6} {be['amount_usd']}  低於此值較優：{be.get('higher_below')}")

print("\n== 臨界金額（穩定幣 vs 金融科技，示意參數）==")
for n in ("TRC20", "ERC20"):
    be = cm.breakeven(CFG, "stablecoin", "fintech", network=n)
    print(n, be["amount_usd"], be.get("higher_below"), "->", be.get("higher_above"))

print("\n== 敏感度：USDT/TWD 溢價 對 穩定幣 vs 銀行 臨界金額 ==")
for prem in (0.001, 0.003, 0.006, 0.01, 0.02):
    be = cm.breakeven(CFG, "stablecoin", "bank", premium=prem)
    print(f"premium={prem:.3%}  臨界 {be['amount_usd']}")

print("\n== 敏感度：銀行換匯加價 對 臨界金額 ==")
for sp in (0.0005, 0.0016, 0.003, 0.005):
    be = cm.breakeven(CFG, "stablecoin", "bank", bank_spread=sp)
    print(f"bank_spread={sp:.2%}  臨界 {be['amount_usd']}")

print("\n== 成本率曲線（永豐/TRC20）==")
c = cm.cost_curve(CFG, lo=50, hi=10000, n=7)
for a, b, s, f in zip(c["amounts"], c["bank"], c["stablecoin"], c["fintech"]):
    print(f"S={a:>8.2f}  bank {b:6.2f}%  stablecoin {s:6.2f}%  fintech {f:6.2f}%")
