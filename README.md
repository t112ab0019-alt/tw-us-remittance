# 台灣→美國匯款成本比較 PoC

比較同一筆匯款走「銀行電匯」「穩定幣（USDT）」「金融科技業者（示意）」三條路徑時，收款人實際到手金額與各項成本，並求出穩定幣與其他路徑的損益兩平（臨界）金額。

## 執行

    pip install -r requirements.txt
    uvicorn app.main:app --port 8000      # 瀏覽 http://localhost:8000
    pytest -q                              # 59 項測試
    python scripts/run_scenarios.py        # 產出報告用情境結果

## 結構

- `app/costmodel.py`：成本模型（純函式，不連網）
- `app/main.py`：FastAPI（/api/config、/api/compare、/api/curve）
- `static/index.html`：單頁前端（呼叫 API，繪製成本拆解與成本率曲線）
- `data/fees.json`：費用與市場參數快照；`verified:false` 代表假設或二手來源
- `tests/test_costmodel.py`：恆等式、獨立手算基準、曲線形狀、臨界金額、API 測試

## 展示前必做

`data/fees.json` 內所有 `verified:false` 的數值都是示範假設，請以銀行、交易所官網當日報價逐項覆寫並把 `verified` 改成 `true`，再把結果寫進報告。

## 實作範圍

- 已完成：費用計算、成本拆解、臨界金額、成本率曲線、API 與網頁、自動化測試
- 模擬：區塊鏈轉帳（只計入網路費，不送出交易）、匯率與費用（靜態快照）
- 未完成：即時報價串接、使用者操作測試
