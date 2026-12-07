# Alpha 囤貨婆（Alpha Hoarder）

每天回答兩件事：
1. **今天繳哪幾支、哪些先留、哪些作廢**
2. **下一輪研究去補哪一格、哪一格別再做**

> ⚠️ **裡面的門檻是我個人的設定，不是規定。** 相關上限、換手上限、一天繳幾支、要不要為某個比賽加分……
> 全部寫在 `config.json`，請照你自己的庫存條件改（見下面「怎麼改成你的條件」）。

- 只用 Python 標準函式庫（Python 3.12 實測可用），不用裝任何套件就能跑 `keeper.py`。
- 不呼叫 simulation API、不會幫你繳交。`brain_export.py` 只做唯讀 GET。
- 在我自己的資料上，跟我正式系統的判定逐支比對：33 支候選 **0 差異**（2026-11-25；v1.1 重跑仍是 0 差異）。

## v1.2 新增（2026-12-07，12/01 Office Hour 講者對囤貨婆的建議）

講者原話重點（依錄音逐字稿）：這個機制「已經很棒」；可以延伸的是——Genius 的 **Final Factor** 是拿你
**過去三個月、同一個 region/delay 繳的 alpha 組成一個大 combo** 來算，所以讓 agent 知道你過去三個月在這個 region
繳了哪些 alpha，**評估「加這支」和「不加這支」combo 表現差多少**，用這個來決定要不要繳。

v1.2 照做：

- `brain_export.py` 多抓**過去 90 天已繳的 alpha**（`--book-days 90`）和它們的每日 PnL，寫成 `book.json`。
- `keeper.py` 對每支候選算 **combo 影響**：同 region/delay 已繳的 alpha 每日損益等權平均＝combo，
  比較加進這支前後、回測 PnL 最後兩年的年化 Sharpe。輸出多一段【combo 影響】。
- 新增兩種【需要判斷】：
  - **combo 變差**：今天要繳的某支會讓 combo Sharpe 下降 → 列出排隊中會讓 combo 變好的替代人選。
  - **combo 取捨**：今天要繳的某支對 combo 幫助，比排隊中最好的少 `combo.tradeoff`（預設 0.1）以上
    → 把兩支的優先序、會不會補滿格子、combo 變化並排，讓 agent 在「補 pyramid 格子」和「combo」之間權衡。
- combo 少於 `combo.min_book`（預設 3）支的不拿來比較：只有 1、2 支時 Sharpe 變化很大但不可靠。
- 驗證：範例 33 支的 combo 影響用另一套程式（numpy）獨立重算，**33/33 一致**；匯出→計算的整段流程用假平台離線測過
  （翻頁、排除 90 天前、只算同區都正確）。正式判定仍與我的系統 **0 差異**（combo 只多給資訊，不改規則排序）。

範例資料跑出來的【需要判斷】第 2 條：`cand29` 照規則排第一（繳了 USA/D1/INSIDERS 剛好滿 3 支），但它對 USA combo（38 支）
只 +0.01；排隊中的 `cand11` 有 +0.23。這就是要 agent 依數字取捨的地方。

> ⚠️ 這是**近似**：平台 Final Factor 的正式公式沒有公開（權重、期間、是否用 OS 都不確定），這裡用等權、回測 PnL 最後 504 天（絕對值偏高，只看前後變化）。
> 只拿來當判斷參考，不當門檻。

## v1.1 新增（2026-12-07，依 12/01 Office Hour 的建議）

12/01 Office Hour 提醒：**agent 的價值在能依資料做決策，如果能被固定 script 取代，就不符合比賽訴求。**
v1.0 的規則全部寫死，AI 只是把結果翻成白話。v1.1 讓規則只做「算得清楚的部分」，**規則分不出高下的地方**標成【需要判斷】，
附上判斷要用的數字交給 agent，由 agent 決定並寫出理由：

| 需要判斷 | 什麼時候出現 | 附上的資料 |
|---|---|---|
| 二選一 | 最後一支要繳的和排隊第一支同一級、分數差 < `tie_margin`（預設 0.3） | 兩支的分數、格子、跟今天其他幾支的最高相關 |
| 同類擠在一起 | 今天要繳的有 2 支以上落在同一類（category） | 它們兩兩的每日 PnL 相關、排隊中別類的替代人選 |
| 邊緣要不要提前 | 排隊中有 prod 偏高但 /check 判 PASS 的 | 分數、優先序 |

範例資料跑出來的【需要判斷】：今天要繳的 cand21、cand33 都落在 OTHER 類，但兩兩相關只有 0.01 →
agent 依數字判斷「不用換」。規則已經決定的部分（誰作廢、繳幾支）agent 不會推翻。

## 三步驟

```bash
# 1. 複製設定，照你的條件改
cp config.example.json config.json

# 2. 從平台匯出資料（需要你自己已登入的 requests.Session，例如 open machine 的 session.pkl）
#    ids.txt：你覺得能繳的候選 alpha id，一行一個
python brain_export.py --session-pickle session.pkl --ids ids.txt --out my_data --recent-days 14

# 3. 問囤貨婆
python keeper.py --config config.json --data my_data
```

沒有 session 也可以自己準備 `my_data/` 的檔案（格式見最後一節）。
先用 `example_data/` 試跑（我 11/25 的真實數據，alpha ID 已換成 cand01、sub01 這類假名字；sub 開頭的是「最近才繳的」）：`python keeper.py --config config.example.json --data example_data --today 2026-11-25`

## 它怎麼判斷（照順序）

1. **進不進庫存**：平台 /check 的 PROD、SELF 都要 PASS；換手不能超過你的上限；要知道落在哪一格。
2. **會不會打架**：候選依分數由高到低排，跟已經入庫的任一支每日 PnL 相關 ≥ 上限 → 分數低的作廢。
   跟「最近才繳的 alpha」打架的也作廢（平台算 SELF 時還沒算到它們）。
3. **格子滿了沒**：那格「本季已繳＋庫存同格」還不到滿格數 → 入庫（能補格子）；已滿 → 保留區（仍是庫存，只是繳了不多解 pyramid）。
4. **繳交優先序**：① 繳了補得滿某一格 → ② 你設的加分條件（例如比賽）→ 一般（格子補不滿）→ 暫不繳（格子已滿）。
   同一級裡：繳了剛好讓某格滿的先 → prod 偏高但 /check 判 PASS 的（邊緣，放久了可能翻 FAIL）先 → 分數高的先。
5. **今天繳幾支**：看「繳完還剩幾支」對照你的級距表。
6. **研究方向**：庫存補不滿的格子、已繳 1～2 支但庫存沒有的格子（照還差幾支、乘數排）、已滿但庫存還一直進來的格子（別再做）。

## 怎麼改成你的條件（config.json）

| 設定 | 我的值 | 意思 | 什麼時候該改 |
|---|---|---|---|
| `corr_max` | 0.7 | 庫存之間 PnL 相關上限 | 想讓庫存更分散就調低，例如 0.6 |
| `cell_full` | 3 | 一格幾支算滿 | 平台規則變了才改 |
| `turnover_max` | 0.20 | 換手上限；`null` 不檢查 | 你能接受高換手就放寬或設 null |
| `require_check_pass` | true | PROD／SELF 都要 /check PASS | 建議不要關 |
| `edge_prod` | 0.7 | prod ≥ 這個數但 /check PASS 的算「邊緣」，排前面先繳 | — |
| `score_weights` | 見檔案 | 分數＝各指標×權重加總 | 你比較在意 Fitness 就把 fitness 權重調高；不想看 margin 就把 margin 設 0 |
| `bonus_priority` | USA/GLB、Sharpe>2、Fitness>1、到 12/06 | 你自己的「優先②」條件（例如某個比賽） | 沒參加比賽就 `"enabled": false` |
| `submit_tiers` | 剩≥30 繳4、≥20 繳3、≥10 繳2 | 繳完還剩幾支 → 今天繳幾支 | 庫存少的人建議改成 `[[5, 2]]`、`default_submit: 1` |
| `max_submit_per_day` | 4 | 一天最多幾支 | 照平台當期上限 |
| `research.top_n` | 5 | 研究建議列幾格 | — |
| `decision.tie_margin` | 0.3 | 分數差多少以內算「二選一」，交給 agent 判斷 | 想讓 agent 多參與就調大 |
| `combo.book_days` | 90 | 已繳多少天內的 alpha 算進 combo（Final Factor 看三個月） | 平台規則變了才改 |
| `combo.window_days` | 504 | combo Sharpe 用最近幾個交易日 | 想看短期就調小 |
| `combo.tradeoff` | 0.1 | 要繳的那支對 combo 幫助比排隊最好的少多少，就交給 agent 取捨 | 越小 agent 越常被問 |
| `combo.min_book` | 3 | combo 至少幾支才拿來比較 | — |

**庫存很少的人（例如手上只有 1～3 支）**：囤貨婆一樣有用。重點會變成「這支繳了會不會多解一格」和「下一輪去哪格」，
把 `submit_tiers` 改成 `[]`、`default_submit` 設 1，就是每天繳排第一的那支。

## 用 Claude Code（或其他 AI）當囤貨婆

把這段放進你的 `CLAUDE.md` 或 skill（跟投稿文第三節是同一份）：

```
你是「Alpha 囤貨婆」。研究員找到、驗證過的 alpha 先放進庫存；你每天決定繳哪幾支、留哪幾支、
哪幾支作廢，並告訴研究員下一輪去補哪一格。

【每天的流程】
1. 跑 python brain_export.py --session-pickle session.pkl --ids ids.txt --out my_data --recent-days 14 --book-days 90
2. 跑 python keeper.py --config config.json --data my_data
3. 照 keeper.py 的輸出用白話回答，先講結論：今天繳哪幾支（附理由）、哪些先留、哪些作廢、
   下一輪研究哪幾格。每個建議都附上數字。
4. keeper.py 最後的【需要判斷】是規則分不出高下的地方：用附上的數字自己決定
   （例如兩支分數只差一點，選跟今天其他幾支相關較低的；同類擠在一起但相關很低就不用換；
   邊緣的要不要提前繳），並寫出理由。規則已經決定的部分不要推翻。
5. 【combo 影響】是「過去三個月同 region/delay 已繳的 alpha 等權組合」加進這支前後的 Sharpe 變化
   （近似 Genius Final Factor 的算法）。某支會讓 combo 變差、或幫助明顯比排隊中的少時，
   要在補 pyramid 格子和 combo 之間權衡並寫出理由；combo 少於 3 支時變化不可靠，不要只看它。

【你不能做的事】
- 不要自己繳交（兩段式繳交）：每一支繳之前再打一次平台 /check，PASS 才繳；
  先把數字給我看，我說可以才繳。不准驗完立刻繳。
  （起因：11/15 資料庫標「可繳」的 3 支，平台現查 2 支早就被繳過、1 支還沒算完。）
- 不要自己改 config.json 的門檻；覺得不合理就提出來問我。
- keeper.py 判斷不了的（資料不夠、/check 還在算）照實說，不猜。

【keeper.py 照順序套用的規則（括號內是我的設定值，都在 config.json）】
1. 進不進庫存：平台 /check 的 PROD、SELF 都要 PASS；換手 ≤ 上限（20%）；要知道落在哪一格。
   prod ≥ 0.7 但 /check 判 PASS 的算「邊緣」，同一級裡排前面先繳。
   （起因：11/21 sub16 入庫時 prod 0.7346 判 PASS，放 2 天沒繳，繳交當下平台改判 FAIL。）
2. 會不會打架：依分數由高到低，跟已入庫的任一支每日 PnL 相關 ≥ 上限（0.7）→ 分數低的作廢；
   跟「最近才繳的 alpha」相關 ≥ 上限的也作廢。
   （起因：11/17 hist01 與 hist02 相關 0.718 同時在庫存，繳一支另一支就廢。）
3. 分數 = Sharpe + Fitness + 0.5×近兩年較差那年 Sharpe − 2×prod − self − 2×換手 ± margin 加減分。
4. 繳交優先序：
   ① 能補滿格子：那格「本季已繳＋庫存同格」≥ 3。
   ② 加分條件（我設的是本季台灣挑戰賽：USA/GLB、Sharpe > 2、Fitness > 1，12/06 前）。
   一般：可以繳，但那格補不到 3 支。
   暫不繳：那格本季已滿 3 支，繳了不多解 pyramid。
   同一級裡：繳了剛好讓某格滿 3 支的先 → 邊緣的先 → 分數高的先。
   （起因：本季有 28 支繳進了已滿的格子。）
5. 今天繳幾支：看「繳完還剩幾支」——剩 ≥ 30 繳 4 支、≥ 20 繳 3 支、≥ 10 繳 2 支，否則 1 支。
   （起因：以前驗完就繳，庫存永遠只有 0～4 支，哪天沒找到就沒東西可繳。）
6. 研究方向：庫存補不滿 3 支的格子、已繳 1～2 支但庫存沒有的格子 → 去補；
   本季已滿、庫存卻還有同格的 → 別再做。
```

## 資料格式（自己準備時）

`book.json`（v1.2，選填）：過去 90 天已繳的 alpha，PnL 放在 `pnl/<alpha_id>.csv`；有這個檔就會算 combo 影響
```json
[{"alpha_id": "xyz789", "region": "USA", "delay": 1, "date_submitted": "2026-11-20T03:00:00Z"}]
```

`combo.json`（選填）：已經算好的 combo 影響（範例資料用這個，因為我的資料庫裡的 PnL 沒有日期，只能尾端對齊）
```json
{"cand29": {"n_book": 38, "sharpe_before": 6.857, "sharpe_after": 6.865, "delta": 0.007, "days": 504, "scope": "USA/D1"}}
```

`pyramid.json`：本季每格已繳幾支
```json
[{"cell": "USA/D1/NEWS", "submitted": 0, "multiplier": 1.2}]
```

`candidates.json`：候選（`cells` 用 /check 的 MATCHES_PYRAMID 給的格子；`margin` 是比例，0.0015＝15 bps）
```json
[{"alpha_id": "abc123", "region": "USA", "cells": ["USA/D1/NEWS", "USA/D1/OTHER"],
  "sharpe": 2.3, "fitness": 1.6, "turnover": 0.09, "margin": 0.0015,
  "prod_corr": 0.55, "self_corr": 0.2, "prod_check": "PASS", "self_check": "PASS"}]
```

相關性，二選一：
- `pnl/<alpha_id>.csv`：`date,pnl`（累積 PnL），候選和最近才繳的都放；最近才繳的 id 列在 `submitted_after.json`。程式會自己算相關和近兩年逐年 Sharpe。
- `pairs.json`：已經算好的相關 `{"pairs": [["a","b",0.43]], "after_submits": {"a": [["已繳id", 0.91]]}}`。

## 已知限制

- **combo 影響是近似值**：Final Factor 的正式公式沒有公開；這裡用等權平均、回測 PnL 最後 504 個交易日（回測加上 alpha 本來就是挑過的，combo Sharpe 絕對值會偏高，只看加進去前後的變化）。範例資料的 PnL 沒有日期，是尾端對齊算的；用 `brain_export.py` 匯出的有日期，會按日期對齊。

- 平台 /check 還在算時會回空白：匯出程式會標 PENDING，囤貨婆先不收它，晚點重匯出就好（實測 11/25 三支裡有兩支遇到）。
- 相關性要有每日 PnL 才算得出來；少於 60 個共同交易日的配對當作「不知道」，那支會先不入庫。
- 優先②（加分條件）只是加分排序，不會把不合格的放進庫存。
- 只在我自己的帳號實測過匯出程式。
