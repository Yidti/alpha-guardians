# Alpha 安檢門（Alpha Security Gate）

送模擬之前，先把「一定會失敗」的表達式擋下來，免得白燒模擬額度。
像機場安檢：有問題的表達式不准登機。

> 「Alpha 守門雙俠」之一：**安檢門管進場**（送模擬前），**囤貨婆管出貨**（繳交前，見 `../inventory_keeper/`）。

- 只用 Python 標準函式庫，`gate.py` 離線執行，不呼叫 simulation API。
- `catalog_export.py` 只做唯讀 GET，抓你帳號看得到的欄位與運算子清單。

## v1.1／v1.2 改了什麼（2026-12-07，對照 12/01 Office Hour）

12/01 Office Hour 講到這個 agent 的原話重點（依錄音逐字稿）：**AI 產生的 expression 常常跑不動，需要一個 gate 擋下來；
這些都是很明確的規則，「用 script 去做比較好」，加 agent 去解釋也可以，但要留意 token 的使用效率。**

所以安檢門的原則是：**判斷全部由 script 做，AI 只在 BLOCKED 時才出場修正**，而且只讀 script 給的那幾行，不讀整份清單。

| 改了什麼 | 為什麼 |
|---|---|
| **修正建議**：欄位不存在時，script 從清單找出最像的 3 個（同 dataset 優先） | AI 修正時只要在 3 個裡挑，不用自己翻幾萬個欄位的清單，省 token |
| **結構檢查**：讀運算子定義裡每個參數的角色（`d`＝回看天數、`group`＝分組），擋「天數寫成 0／小數／欄位」、「分組參數放了數值」、「densify 放了數值」；連 `x = …` 變數也會判斷型別 | 同一場 Office Hour 給另一個作品（Alpha Tailor）的建議是「用運算子知識讓 expression 有正式結構」；這些規則一樣能用 script 判斷，就放進安檢門。拿平台真的回錯的表達式實測有效（見下表） |
| **dataset 筆記**（`dataset_notes.json`＋`notes.py`）：依模擬結果把「這個 dataset 要怎麼處理」記下來（附依據），檢查時自動帶出；標成 `block` 的欄位直接擋 | 也是給 Alpha Tailor 的建議：「資料清洗是以 dataset 為單位的，過去好用的處理方式記下來，下次直接援引」 |

另外同步了作者正式系統 11/25～12/01 新增的規則：GLB 重運算（不用 `ts_regression`、窗口 ≤120、最多 4 條腿）、Power Pool 上限提醒（≤8 operator／≤3 欄位）、ASI 不建議 STATISTICAL；也修了效能（同一份清單只讀一次，3,000 條從約 70 分鐘變 6 秒）。

## 怎麼確認它是對的（2026-12-07 實測）

| 項目 | 結果 |
|---|---|
| 正式系統擋下的 19 批 | 分享版全擋，擋的原因逐項相同 |
| 最近 400 批已跑完的批次（能讀到原檔的 168 批） | 判定與正式系統全部一致（含 6 批因短資料欄位被擋：v1.1 用 dataset 筆記擋下） |
| 平台真的回錯的表達式：回看天數 0（40 支） | **40 支全抓到**（新的結構檢查） |
| 平台真的回錯的表達式：densify 放數值（8 支） | **8 支全抓到** |
| 平台真的回錯的表達式：欄位不存在（40 支） | 27 支抓到並附最像欄位；10 支是 D0 沒匯出清單（回「無法判斷」）；2 支被別的規則先擋；1 支的欄位後來上架了 |
| 平台**跑成功**的 3,000 支 | **0 支被誤擋** |

## 會擋什麼

| 種類 | 意思 | 我真的遇過的例子 |
|---|---|---|
| `missing_field` | 欄位在這個 region/universe/delay 不存在（附最像的 3 個） | 自己猜的 `opt40_ivcall40` → 建議 `opt40_ivcall90／60／30` |
| `vector_without_vec_op` | VECTOR 欄位沒先用 `vec_*` 包起來 | `earnings_volatility_risk_premium` 直接拿去 `ts_backfill` |
| `window_not_number` 🆕 | 回看天數寫成 0、小數、負數或欄位 | `ts_decay_linear(..., 0)`（平台回 lookback 要正整數，我的紀錄裡 595 次） |
| `group_not_group_field` 🆕 | 分組參數放了數值；densify 放了數值 | `densify(core)`，core 是數值（平台回 Incompatible unit，121 次） |
| `dataset_note_block` 🆕 | dataset 筆記標了「別用」的欄位 | `inst20_sq_market` 只有約 1 年資料，Sharpe 假高 |
| `heavy_region_*` 🆕 | GLB 運算太重（ts_regression、窗口 >120、腿 >4） | GLB 一批 127 支回「took too much resource」 |
| `unknown_operator` | 運算子不在你帳號的清單 | — |
| `wrong_arity`／`unbalanced_parens` | 參數個數不對、括號不成對 | `ts_mean(close)` 少了窗口 |
| `removed_field` | 欄位上次匯出還在、這次不見了（下架） | — |
| `unfilled_placeholder` | GA template 的 `<佔位符>` 沒給值 | — |

只提醒、不擋：gene 只是在換中性化方式、neutralization 屬 Power Pool 家族、超過 Power Pool 上限、ASI 用 STATISTICAL、你標記暫停的 region。

**PASS 不代表會賺錢**，只代表欄位、運算子、參數、結構都對，送出去不會因為寫錯而報錯。

## 三步驟

```bash
# 1. 匯出你要研究的區域的欄位與運算子清單（第一次大區可能要幾十分鐘；之後每週重跑一次就好）
python catalog_export.py --session-pickle session.pkl --region USA --universe TOP3000 --delay 1 --out catalog/

# 2. 把要送的表達式一行一個寫進 txt（# 開頭是註解）
# 3. 檢查（catalog/dataset_notes.json 存在就會自動讀）
python gate.py my_alphas.txt --region USA --universe TOP3000 --delay 1 --catalog catalog/
```

也可以直接檢查 GA template（`{"template": "...<field>...", "gene_pool": {"field": [...]}}`）或 seeds 檔
（`{"seeds": [{"expression": "..."}]}`），副檔名用 `.json`。template 會把每個 gene 的每個值都代進去檢查。

結束代碼：0＝可以送、1＝有會擋的問題、2＝無法判斷（例如沒匯出那個區）。可以直接接在你自己的排隊程式前面：
```bash
python gate.py batch.json --region USA --universe TOP3000 --catalog catalog/ && python my_submit_batch.py batch.json
```

### dataset 筆記

```bash
# 記一條（一定要附依據）
python notes.py add other553 "欄位幾乎都是 VECTOR，先 vec_avg" --evidence "11/04 一批 3 個欄位沒包被擋" --file catalog/dataset_notes.json
python notes.py list --file catalog/dataset_notes.json
```

格式（`example/dataset_notes.json` 是我真實踩過的 9 個 dataset）：
```json
{"institutions20": [{"note": "只有約 1 年資料，Sharpe 會假高", "level": "block",
                     "fields": ["inst20_sq_market", "inst20_yx_tv"], "evidence": "12/01 四批 525 支白跑"}]}
```
沒寫 `level` 的筆記只提醒；`level: block` 加 `fields` 會直接擋那些欄位。

### 可調的設定（`--config my.json`）

```json
{"halted_regions": {"MEA": "暫停中"},
 "heavy_compute": {"regions": ["GLB"], "max_window": 120, "max_legs": 4, "banned_ops": ["ts_regression"]}}
```
重運算規則是我在 GLB 實測出來的；GBR 跑 >120 天窗口沒問題，所以預設只套 GLB。

## 範例（`example/`，真實資料）

`example/example_expressions.txt` 有 7 條：4 條是我真的失敗過的（VECTOR 沒包、欄位猜錯、回看天數 0、densify 放數值），1 條是改好的版本，2 條示範。
用範例筆記檢查（`--notes example/dataset_notes.json`）的輸出（`example/example_output.txt`）：
```
共 7 個表達式：PASS 2、BLOCKED 5、無法判斷 0
第 2 行 BLOCKED：vrp = ts_backfill(earnings_volatility_risk_premium, 60); ...
  ✗ vector_without_vec_op earnings_volatility_risk_premium：VECTOR 欄位沒有先用 vec_* operator（例如 vec_avg）包起來，模擬會直接報錯
  📒 earnings_risk：earnings_volatility_risk_premium、atm_call_put_iv_spread 是 VECTOR，要先 vec_avg（依據：…）
第 6 行 BLOCKED：skew = -1 * group_zscore(ts_mean(ts_backfill(subtract(opt40_ivput20, opt40_ivcall40), 60), ...
  ✗ missing_field opt40_ivcall40：USA/TOP3000/D1 沒有這個欄位；最像的是：opt40_ivcall90、opt40_ivcall60、opt40_ivcall30
第 8 行 BLOCKED：rank(ts_mean(close))
  ✗ wrong_arity ts_mean：ts_mean 收 2 個參數，表達式給了 1 個
第 12 行 BLOCKED：b1 = divide(subtract(est_12m_net_raisednum_4wks, ...
  ✗ window_not_number ts_decay_linear：ts_decay_linear 的回看天數是 0；要正整數
第 14 行 BLOCKED：p = ts_backfill(opt3_volputatm, 60); ...
  ✗ group_not_group_field densify：densify 只收分組（…），這裡放的 core 是數值；平台會回 Incompatible unit（expected Group）
```

## 用 Claude Code（或其他 AI）當安檢員

把這段放進你的 `CLAUDE.md` 或 skill：

```
你是「Alpha 安檢門」。任何表達式或批次送模擬之前，由你決定能不能送，並負責修好。
1. 一定先跑 python gate.py <檔案> --region ... --universe ... --delay ... --catalog catalog/
   沒跑就不准說「可以送」。不准呼叫 simulation API。
2. BLOCKED 時自己修，不是只回報：
   - missing_field：從「最像的是」裡挑語意對的欄位（看欄位名稱和 dataset），改好重跑；都不對就說明原因、不硬塞。
   - window_not_number／group_not_group_field／wrong_arity：照原因改結構，改好重跑。
   - vector_without_vec_op：依題意選 vec_avg／vec_sum／vec_max…包起來。
   修到 PASS 才交出去；每次修改都寫出「改了什麼、為什麼」。
   省 token：判斷交給 gate.py，PASS 的不用你看；只讀 BLOCKED 那幾行和「最像的是」，不要自己去翻整份欄位清單。
3. 📒 dataset 筆記要照做（例如要先 vec_avg、這個 dataset 別用）。
4. 模擬結果回來後，發現某個 dataset 的處理規律（一定要 backfill、某欄位資料太短、整批出錯…），
   用 python notes.py add <dataset> "<規律>" --evidence "<哪一批、什麼結果>" 記下來；沒有依據不准記。
5. 無法判斷（結束代碼 2）：明說沒檢查到，不當作 PASS。
6. 欄位名稱不確定時以 catalog 為準，不憑記憶說「應該有這個欄位」。
```

## 已知限制

- 它只擋「清單和筆記查得到的錯」。我的排隊紀錄裡，同期還有 18 批是送出後才在平台端失敗（例如只回一部分結果），這種它擋不到。
- 結構檢查只擋「一定錯」的情況；看不出型別的（例如某個運算的回傳值拿去當分組）不擋，以免誤擋。
- 「最像的欄位」是照名字相似度找的，**不保證語意對**，所以要 agent 判斷，不是自動替換。
- 清單是匯出當下的快照；剛上架或剛下架的欄位，要重新匯出才知道。
- 只檢查 FastExpr；Python `@alpha` template 會回「無法判斷」。
- `catalog_export.py` 只在我自己的帳號實測過：GBR/TOP700/D1 匯出 18,294 個欄位，跟我正式系統每天同步的清單逐一比對完全相同。
  （平台的欄位計數最多只顯示到 10,000；第一版程式因此只抓到 10,000 個就停，已改成碰到上限就逐個 dataset 抓。）
