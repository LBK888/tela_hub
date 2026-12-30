[English](USER_GUIDE.md) | **[繁體中文](USER_GUIDE.zh-TW.md)**

# Tela Hub 使用說明

## Tela 0.6.1 的長影片與提示詞批次匯入

在 Tela 0.6.1 以上的工作機，新建 Long Video 預設使用 **Latent 逐段續接**。可在「長影片生成方式」手動改回「原生重疊視窗」。使用 Latent 時，Hub 會依草稿順序生成每段 H3 影音資料，以上一段片尾作為下一段開頭，最後連續解碼成一支影片。

1. 用「約分為幾段」規劃，或在提示詞中用獨立的 `[Chunk 1]`、`[Chunk 2]` 標題。檢查草稿列出的實際段數與時間。各段共用參考素材，seed 從第一段開始逐段加一。
2. 生成音訊時自動取 39 幀，靜音自動取 22 幀。此模式不接受鎖定外部音軌。銜接噪聲可設 0 到 0.5，預設 0。一般視窗要搭配 pin 或 warmup。
3. 在故事庫勾選多則提示詞，從「批次匯入提示詞」選工作流，按「匯入到建立任務」，再選人物與素材。Multi-Reference 每則各一部單段影片，共用所有參考素材。Long Video 可各自生成，也可以勾選「依序續接成一部影片」，依序套用每則的秒數與提示詞。原生重疊視窗使用平均段長。詳見[操作說明](STUDIO.zh-TW.md#故事庫與批次匯入提示詞)。
4. 如需日後續接，開啟「另存 .safetensors」，在結果頁下載或加入 **H3 Latent 片段**。再次建立 Long Video 時可以選它作為起點。新影片沿用原生尺寸，開頭包含之前的 39 幀。合併新舊 Latent 時填入 39 幀重疊即可去重。此處的原生尺寸可能包含 MP4 成品裁去的邊界。
5. 每個工作機會保留分段暫存供重試。完成的片段須通過校驗才能重用。清除工作紀錄會失去續跑資料，請先保留需要的成品。Latent 佔用的磁碟空間可能遠大於 MP4。

**Extend** 可選來源片頭或片尾。自動時一般影片取片頭，Latent 取片尾。音畫鎖定使用 39、90、141…幀，僅鎖畫面可用 5、22、39…幀。

**Latent Decode** 按選取順序處理相同尺寸且音軌狀態一致的完整 H3 檔。可輸出 MP4、單張 PNG，或用 CPU 合併為 Latent。自動比對無法判斷時，請填寫重疊幀數。RefMod、模型權重和未完成降噪的檔案無法作為影片輸入。

**兩階段 Latent 放大** 位於 H3 圖片、圖片編輯、多參考、參考影片及說話影片設定中。**輸出像素上限（MP）套用於最終成品**。例如選 1.2 MP、9:16、2×，第一階段生成 416×736，第二階段放大到 832×1440，裁去補邊後得到 810×1440。草稿會列出第一階段與成品尺寸。

在「機器設定」的「檢查與安裝模型」可選 H3 Latent BF16 或 FP16。兩者預設放大 2 倍，第二階段降噪為 0.3。影片也可選 TaoMate-RefVSR，安裝工具會一併選取配套 LoRA，生成時自動載入。選「自訂模型或參數」可輸入工作機檔名或路徑，例如 `model.safetensors:6+2:x2`。若指定 `:size=寬x高`，兩邊須為 32 的倍數，總像素不得超過 MP 上限。第二階段 Spark 預熱比例為 0 到 1。請關閉 Latent 另存與 Spectral Tracing。


在 Windows 雙擊 `G:\tela\tela_hub\tela_hub.bat`，或在 PowerShell 執行：

```powershell
cd G:\tela\tela_hub
.\tela_hub.bat
```

會開啟 <http://127.0.0.1:8765>。這是有後端的本機 HTML 應用，請用啟動檔開啟，不要直接雙擊 index.html。關閉瀏覽器不會停止工作。後端需要 Python 3.11 以上，使用 Python 標準庫、SQLite 與原生 JavaScript；不需要 npm、Node、Flask、PyTorch 或常駐模型服務。VLM 與 Tela 只在執行對應任務時由子程序載入。

右上角 **繁中／English** 可切換介面語言，瀏覽器會記住選擇。切換保留尚未送出的選圖、設定與手寫 prompt；檔名、任務名稱、prompt 與 log 保持原文。

完整 CLI 操作與 AI agent 範例請見 [CLI 操作與 AI agent 指南](CLI.zh-TW.md)，可執行 `tela-hub capabilities` 取得所有操作與參數。

AI agent 可先閱讀 [SKILL.md（英文）](SKILL.md)，了解工作選擇、草稿檢查、排程與結果處理。

## 工作方式

1. 新安裝的「機器設定」先建立本機；可新增 `user@192.168.1.100` 等 SSH 主機。從既有資料庫升級會保留原機器。儲存機器設定、安裝或更新 Tela、安裝模型後會自動檢查。按「檢查 Tela／VLM」可重新檢查原生 Tela、FFmpeg、Python、VLM runtime 與 GPU。檢查不會載入模型。其他 Linux 機器也可透過 SSH 新增；需先完成金鑰登入與 known_hosts。
2. 「素材與提示詞」可上傳檔案，或按「匯入既有 ref_* 資料夾」掃描 `tela-windows-works`。角色圖放 ref_char；含人物與背景的圖放 ref_pics；動作影片放 ref_vids；長音訊放 ref_voice。重複內容會去重，不重複複製。
3. 勾選圖片後按「為已選圖片重新生成提示詞」，選擇本機或 GB10 的本地 VLM，建立草稿再排程。「補上所有缺的提示詞」會掃描全部角色圖與場景圖：角色圖需要角色描述，場景圖需要角色描述與場景描述；只填補空白欄位，保留已有人工文字。也可直接編輯描述。一批圖片只載入一次 VLM。重新生成時若使用者又手動改了描述，人工修改優先；VLM 結果保留為可查看、修改與套用的提案。
4. 「建立任務」包含官方十二節功能與兩種 VLM 工作，選單附簡短中文說明。Motion control、Character Swap、人物圖＋長音訊會展開圖片 × 來源的所有組合；VLM 是一批多圖。其他原生模式會將勾選素材組成同一項任務，依選取順序編號；FL2VA／pi 的首幀與尾幀可分別多選，依首幀 × 尾幀展開；I2V＋Audio／Talking Head 也按圖片 × 聲音分別生成。遮罩、RefMod、分鏡與模型參數依工作型態顯示。完整對照與 JSON 範例見 [功能對照與範例](FEATURES.zh-TW.md)。
5. 先「建立草稿」，每部影片都會列出圖片、來源、解析度、seed 與最終 prompt（可自由編寫，六段格式為選用）。可以逐部修改，確定後再「送入排程」。排隊中但尚未派送的個別工作也可修改；一經派送即固定。隨機 seed 在建立草稿時抽取，重開、重試與分段續跑都沿用原值。
6. 同台機器一次執行一組，組內每部影片逐一執行。不同機器可並行。可上移／下移尚未開始的組、移除組，或暫停後續派單。暫停會讓目前這部完成，再停止派下一部；移除執行中組則會請求取消自有程序樹。
7. 影片完成後可播放／下載原始結果，以及 Motion／Swap 的左右比較影片。左邊來源、右邊生成結果；每格寬高各縮成 50%，保留比例補邊，合併後總寬約為原結果寬、高約為原結果高的一半。使用結果的音訊，CPU 單執行緒編碼。原結果保持原尺寸。

## 解析度、姿勢與提示詞

- 三種影片工作均預設 **1.2 MP 像素上限、9:16 直式**；也可選 16:9、1:1、3:4、4:3、2:3、3:2、21:9，或原始比例。影片工作取來源影片比例；Lip 的原始比例取人物圖。MP 可自訂 0.1–16。畫布會按模型需求對齊且不超過像素上限，再裁成所選比例，不拉伸；預設原生 832×1440、最終 810×1440（約 1.17 MP）。草稿列出實際尺寸與 MP。
- 圖片編碼預算 `0.92mp`、動作影片編碼預算 `0.28mp`，與輸出解析度分開。既有草稿與已派送工作保留原尺寸。
- 「每段主體長度」預設 10 秒；「多段重疊秒數」預設 **3 秒**，對應前後各 1.5 秒上下文。重疊部分在拼接時裁掉，不會延長成片，也不是 crossfade；原生補幀可能增加實際讀取的重疊。既有 long_render 會處理幀數對齊、分段接續、保留來源聲音與最終拼接。
- Motion 預設在 `retention_analysis` 強調：第一幀與全程以 `<Video 1>` 的身體姿勢、肢體、頭部方向、視線、表情表演、動作節奏與攝影角度為主；`<Picture 1>` 只提供角色、服裝、物種、風格與場景。這是引導，無法保證模型克服極大的姿勢／身材落差。
- 「動作來源的人物」可指定如 `the woman in the center of <Video 1>`。草稿最終 prompt 可進一步逐部調整。
- 素材描述變更只影響新草稿；已建立的草稿有自己的完整 prompt，不會被後續 VLM 或 sidecar 改寫。

## 斷線、重開與保存

在左下角開啟「登入 Windows 後自動續跑」，或使用下面的 CLI。Windows 重開後，**登入同一帳號**會隱藏啟動調度器；不需重新開瀏覽器。不是登入前的 Windows 系統服務。

遠端代理獨立於 SSH 與瀏覽器運行。Hub 重啟後會查詢同一 job ID；SSH 失聯時保留機器 slot，不會因逾時而重複派送。目標機器重開後，確認舊程序已不存在才接續相同工作；已完成片段由原 long_render manifest 驗證、重用。失敗工作可按「續跑重試」。

**續跑固定在原機器、原資料夾、原模型與原工具版本。** Hub 會保留每項工作的程式 bundle；不會因部署新版 helper 而覆寫舊工作程式。改解析度、prompt、preset 或模型後，應建立新草稿。若 renderer 已發布 MP4 但來不及提交 complete，且全部分段已提交，Hub 會把該 MP4 保存為 output.uncommitted.<id>.mp4，再交回原 renderer 驗證輸入與所有片段、重新拼接。若分段不完整或內容變更，會保留並報錯，不會靜默刪除檔案。agent-only 崩潰留下的 Linux 子程序會占住 slot，直到確認終止或取消。

預設會等待另一個既有 GPU 工作完成（GPU utilization ≤20% 才開始）；GPU lock 也與原 01–05 腳本相容。ComfyUI 閒置但仍占大量記憶體時，仍需使用者釋放模型記憶體，VLM 的原有記憶體檢查會另外生效。

本地資料在 `G:\tela\tela_hub\hub_data`：

| 路徑 | 內容 |
|---|---|
| `hub.sqlite3` | 機器設定、素材描述 revisions、草稿、排程、狀態與 API token |
| `blobs` | 依 SHA-256 去重的素材副本 |
| `bundles` | 每項工作固定使用的 Python helper 版本 |
| `logs/<job-id>.log` | 自動回收的完整執行 log，包含原生 Tela 分段 log |
| `results/<job-id>.<ext>`、`results/<job-id>_compare.mp4` | 平放的最終輸出與比較影片 |
| `server.log`、`bootstrap.log` | 調度器與啟動錯誤 |

目標機器的 `<工作資料夾>/.hub` 保存遠端素材快取、固定工具 bundle、job 狀態與分段檔。中斷執行中工作會保留「已中斷」紀錄與部分成品；清除完成紀錄會清除 log 與中間檔，保留 results 中的最終輸出。這些資料可能很大，需自行備份／規劃磁碟空間；不要在活躍工作中清理 `.hub` 或 hub_data。

Hub 的描述儲存在 SQLite；匯入時讀取既有 `.description.txt`／`.scene.txt`，之後以 Hub 為準。原始圖片、舊腳本的 sidecar 與舊輸出不會被修改。繼續使用舊 BAT／SH 時仍會讀取原 sidecar；要使用 Hub 內的編輯請用 Hub UI 或 CLI 執行。

## CLI：所有 UI 功能都可呼叫

```powershell
# 開背景調度器，不開瀏覽器；檢查狀態
.\tela_hub.bat start
.\tela_hub.bat status
.\tela_hub.bat machines list
.\tela_hub.bat machines check gb10
.\tela_hub.bat machines pause gb10
.\tela_hub.bat machines pause gb10 --resume

# 自動登入啟動（enable / disable / status）
.\tela_hub.bat autostart enable

# 匯入／列出素材，讀取 ID 與 revision
.\tela_hub.bat assets scan
.\tela_hub.bat assets import 'G:\assets\new-image.png' --category ref_pics
.\tela_hub.bat assets list
.\tela_hub.bat assets get ASSET_ID
.\tela_hub.bat assets edit ASSET_ID --revision 1 --description-file .\character.txt --scene-file .\scene.txt
.\tela_hub.bat assets fill-prompts --machine gb10

# JSON 設定建立草稿，再查看、修改個別 prompt 後才 enqueue
.\tela_hub.bat batches plan --file .\plan.json
.\tela_hub.bat batches get BATCH_ID
.\tela_hub.bat jobs edit JOB_ID --revision 1 --prompt-file .\final-prompt.txt --seed 42
.\tela_hub.bat batches enqueue BATCH_ID
.\tela_hub.bat jobs logs JOB_ID --follow
.\tela_hub.bat jobs results JOB_ID
.\tela_hub.bat jobs retry JOB_ID
.\tela_hub.bat batches reorder BATCH_ID_2 BATCH_ID_1
.\tela_hub.bat batches cancel BATCH_ID
.\tela_hub.bat batches delete BATCH_ID
```

`plan.json` 範例（ID 由 assets list 取得）：

```json
{
  "name": "Motion tests 2 × 5",
  "kind": "motion",
  "machine": "gb10",
  "images": ["IMAGE_ID_1", "IMAGE_ID_2"],
  "sources": ["VIDEO_ID_1", "VIDEO_ID_2", "VIDEO_ID_3", "VIDEO_ID_4", "VIDEO_ID_5"],
  "megapixels": 1.2,
  "aspect_ratio": "9:16",
  "seed": null,
  "chunk_seconds": 10,
  "overlap_seconds": 3,
  "pose_priority": true,
  "performer": "the main performer in <Video 1>"
}
```

`seed: null` 表示每部獨立隨機；數字表示固定 seed。Swap 使用 `kind: "swap"`、ref_char 的 images，若要維持影片比例可設 `aspect_ratio: "original"`。Lip 使用 `kind: "lip"`、ref_pics 的 images、ref_voice 的 sources。VLM 使用 `kind: "character_prompt"` 或 `"motion_prompt"`、images；不需要 sources，可選 `cpu: true`、`missing_only: true`。舊的 `size`／`context_seconds` 仍可使用，但不可分別與新 MP／比例或 overlap 欄位一起指定。

完整 JSON API 也直接提供 CLI：

```powershell
.\tela_hub.bat call machines.list
.\tela_hub.bat call catalog
.\tela_hub.bat call assets.list '{"category":"ref_pics"}'
.\tela_hub.bat call batches.plan '@plan.json'
.\tela_hub.bat machines save --file .\machine.json
```

API 入口是 `POST /api/call`，格式 `{"op":"batches.plan","args":{...}}`。與 CLI 共用 `service.py`，不會另開第二個 scheduler。預設 JSON 回應，失敗 exit 1、錯誤 JSON 寫到 stderr；logs --follow 為文字串流，Ctrl+C 只停止觀看。

可用 operations：`capabilities`、`catalog`、`state`、`machines.list/save/check/pause`、`assets.list/get/import/scan/edit/rename/delete/plan_missing_prompts`、`batches.list/plan/get/enqueue/reorder/cancel/delete/clear_completed`、`jobs.get/edit/retry/logs/results/import_result/import_refmod`、`maintenance.prepare/enqueue`、`models.check`、`autostart`。`assets.plan_missing_prompts` 接受 machine（可選 cpu），回傳按角色／場景分組的補缺草稿。編輯、改名或刪除素材，以及編輯 job 時，請傳目前 revision，避免覆寫別人的修改。`batches.reorder` 需傳所有未隱藏 batch ID 的完整順序，執行中組保持優先直到整組完成。

「機器設定」提供「安裝 Tela」、「更新 Tela」、「檢查與安裝模型」及「更新 Tela Hub」，先檢查並確認確切版本或模型清單，按下確認即直接排入該機器佇列，不建立草稿。模型權重需另外準備；專用模型缺少時會明確報錯。安裝、升級、ARM64 原始碼建置與遠端檔案清理規則見 [安裝、維護與儲存說明](MAINTENANCE.zh-TW.md)。

遠端 Hub 生成結果位於機器設定的 `<root>/.hub/jobs/<job-id>/`。UI 顯示成功且本機 `hub_data/results/<job-id>.<ext>` 成品已下載後，可刪除該筆已完成工作的遠端副本。請保留執行中工作、共用 `.hub/blobs`、`.hub/bin` 及本機資料庫。

HTTP 僅綁 127.0.0.1，寫入請求需 `X-Hub-Token`。同一使用者的本機程式可從 `GET /api/bootstrap` 取得 token；請勿將服務反向代理到公開網路。影片支援 HEAD／Range，觀看不需把整檔載入記憶體。瀏覽器沒有 autoplay；背景分頁暫停 polling。

自訂資料夾／port 的全域參數放在子命令之前：

```powershell
tela-hub --data G:\my_hub_data --port 8766 open
```

## 驗證範圍

0.8.0 的 167 項 CPU／整合測試（本機 2 項依條件略過）涵蓋佇列、斷線、續跑、HTTP 權限與 Range、隱藏視窗、提示詞 revision、各模式素材與參數契約、維護直接排程與重複點擊去重、固定版本安裝、不同 CUDA 版本並存、模型分段下載／校驗與衝突保留。wheel 會在 checkout 外測試安裝。

實際瀏覽器驗證 23 種生成工作的欄位與素材區塊、影片／音訊播放、隱藏欄位不送出、分鏡逐鏡編輯，以及模型維護確認後直接排隊。390px 手機版沒有橫向溢出，無 console error。介面使用真實素材、執行狀態與進度。

已使用 RTX 5090 與 GB10、Tela 0.5.19 及現有素材進行 GPU 實測，涵蓋新增原生模式、原生長片、專用模型及圖片／影片放大。各項測試的解析度與長度不同，個別結果、尺寸、影格數、耗時與 log 由 Hub 保存；短片測試的耗時不能直接當作 1.2 MP 長片效能。既有工作保留原版本與 frozen bundle。

## 任務欄位與預覽

- 只有 Motion／Swap／Lip 顯示分段長度與重疊秒數。
- H3 Image 只顯示圖片、解析度、seed 與提示詞；沒有影片、音訊或秒數。
- FL2VA／pi 使用首尾幀選擇器；Viggle 需要一部動作影片與角色／固定影格圖。
- Inpainting 可多選原始圖片／影片（Canvas），使用關鍵字或手動遮罩；FaceFix 選臉部圖片參考、待修復影片及自動／手動遮罩。影片長度沿用來源，Canvas 與遮罩同步裁切／補邊，成品依所選 MP 與比例輸出。舊 CLI 的靜圖 Canvas 仍受支援，靜圖時隱藏音訊。
- RefMod Build 只顯示烘焙素材與設定。Upscale 可多選圖片與影片，逐檔放大，沿用來源影格率／音軌。
- 多參考模式的圖片、影片、聲音標為可選；素材順序會保存。播放影片會開啟播放器，音訊可直接播放；預覽不會勾選素材，也不會自動播放。

## 模型檢查與直接維護排程

「機器設定 → 檢查與安裝模型」列出已安裝、可從該機 ComfyUI 複製及需要下載的權重，並顯示空間。確認後直接排程執行；每台機器仍一次執行一組。模型使用固定官方版本、SHA-256 與可續傳暫存檔，已有衝突檔案會保留。成功後只更新未來工作使用的模型設定。

模型目錄的通用安裝選項與每台機器的實際生成設定分開；本專案已設定的本機與 GB10 以 `model_policy` 為影片工作指定 Sulphur 主模型與同一份 INT8 Video VAE 編解碼。Viggle 仍需專用權重，pi-H3／AnyFlow 保留必要 adapter。詳見下方「本專案的 Sulphur／INT8 模型設定」。

CLI 與 UI 相同：

```powershell
.\tela_hub.bat call models.check '{"machine":"local"}'
.\tela_hub.bat call maintenance.prepare '{"kind":"install_tela","machine":"local","options":{"version":"latest","cuda":"cu128"}}'
# 查看回應中的確切版本／清單後，用其 id 直接排程：
.\tela_hub.bat call maintenance.enqueue '{"id":"INSPECTION_ID"}'
```


## 自由提示詞、首尾幀批次與 RefMod

- 首幀與尾幀各有圖片勾選區。2 張首幀 × 3 張尾幀會建立 6 項工作；只選一側時逐張生成。FL2VA 至少需要一張，pi 可不指定首尾幀。每項的最終配對與 seed 在草稿中固定。
- 一般生成及分鏡的 prompt 可以是自然語言，不必包含六段標題。空白內容與無效素材引用仍會檢查。通用模板可編輯或重新套用；`{{character}}`、`{{scene}}` 在每項草稿建立時換成該圖片的描述，之後修改圖片描述不會改動既有草稿。
- RefMod Build 可先填名稱；成功收集結果後自動加入「素材與提示詞 → RefMod 參考檔」。舊結果使用「命名／加入素材庫」，素材庫也能修改名稱。之後在 RefMod Render 勾選即可使用。素材庫保留獨立副本，清除工作紀錄不會移除它。
- 來源影片預覽最高 720px，高度也受視窗限制；點彈窗外側可關閉，播放會停止。

| 工作 | 適合用途 | 聲音方式 |
|---|---|---|
| Lip Sync | 圖片＋既有長音檔，切段生成再拼接 | 使用所選音檔 |
| Talking Head | 人物對鏡說話；可直接從對白文字生成聲音 | 生成對白，或鎖定既有音檔 |
| I2V＋Audio | 一般圖片動畫，包含動作聲、環境音等 | 生成音訊，或鎖定既有音檔 |

後兩者共用原生生成模型。Talking Head 模板不預填台詞。要生成對白，請填入說話者和原文，例如 `(S1) <d>[Chinese] 你來啦。</d>`。生成模式中的人聲樣本用於引導音色，已有完整配音時建議鎖定音檔。三者的 UI 均不提供「無音訊」。I2V 也能生成環境聲和動作聲。

CLI 與 UI 使用同一組操作：

```powershell
tela-hub jobs import-refmod JOB_ID --name "紅外套角色"
tela-hub assets rename ASSET_ID --revision 1 --name "紅外套角色 v2"
```

首尾幀的 CLI 批次選項是 `options.first_frame_ids`、`options.last_frame_ids`（素材 ID 陣列）；舊的單張 `first_frame_id`、`last_frame_id` 仍可使用，每側請擇一格式。


## 成品入庫、執行耗時與拖曳匯入（0.4）

- 每項成品與執行紀錄會顯示耗時秒數。新工作計算實際執行時間，包含 SAM3 前處理、生成及比較影片，不含排程等待；續跑會累計執行時間。能從舊程序時間戳還原的歷史工作顯示實際耗時，其餘會明確標為估計值（可能含等待）。
- 在「素材與提示詞」切換到目標分類後，可拖曳多個檔案到頁面加入。匯入按鈕仍可使用，匯入中的檔案數量會顯示在拖曳區。
- 已完成成品下方的「改名並加入素材庫」支援圖片、影片、音訊及 RefMod。圖片可選場景／人物圖、角色圖或遮罩分類；素材庫保留獨立副本，清除工作紀錄不影響已匯入素材，results 原始成品也保持原檔名。相同內容在同分類會重用同一筆素材。

```powershell
tela-hub jobs import-result JOB_ID --name "新場景" --category ref_pics
tela-hub jobs import-result JOB_ID --name "短片範例" --category ref_vids
tela-hub jobs get JOB_ID
```

## SAM3.1 自動 FaceFix

1. 選 FaceFix，在「人臉參考圖」勾選參考圖，在「要修復的影片」選一部或多部影片。每張參考圖都會與每部影片配對。
2. 「臉部遮罩來源」預設為 SAM3.1，可直接填 `face`；多人畫面可寫 `face of the woman` 等具體目標。可調整信心門檻，或切換回手動遮罩。
3. 工作先使用目標機器的 ComfyUI Python 載入 `sam3.1_multiplex_fp16.safetensors`，依文字偵測、追蹤臉部並產生遮罩，再卸載該程序，交由 Tela 局部修復。

實作依附件中的 `SAM3_VideoTrack → SAM3_TrackToMask → 遮罩收縮／擴張 → FaceFix 裁切修復` 流程。影片鏡頭切換會重設追蹤；每次最多處理 120 幀追蹤（可在進階 JSON 設 `mask_chunk_frames`），使用上一批末幀遮罩銜接，避免把整段影片一次載入 RAM。SAM 輸入長邊上限 640，再還原為與生成 Canvas 相同的尺寸和幀率。沒有偵測到臉會停止並留下 log，不會以整張畫面作遮罩。

ComfyUI 需具有核心 `SAM3_VideoTrack`、`SAM3_TrackToMask` 節點及 PyTorch、PyAV、NumPy、OpenCV。權重可透過「檢查與安裝模型」安裝。Hub 本體依然只使用 Python 標準函式庫，不載入 GPU 模型。

進階設定可用 `auto_mask: "sam3"`、`mask_prompt`、`sam3_threshold`、`mask_grow`（預設 16）、`mask_shrink`（預設 12）、`mask_chunk_frames`。手動模式指定 `mask_id`，不可同時要求自動遮罩。

## 本專案的 Sulphur／INT8 模型設定

依本機與 GB10 的 `model_policy`，標準 MiniMax-H3 影片工作固定使用 `Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors`。FL2VA、Ref2VA、FaceFix、分鏡、AnyFlow 與 pi-H3 的標準主模型選擇均套用此設定，沒有 NVFP4 主模型自動回退；不額外疊加 LightX2V／Turbo Fusion LoRA。Text encoder 沿用指定 Heretic 模型。

Video VAE 編碼、解碼共用 `minimax_h3_video_vae_int8_convrot.safetensors`，並明確指定 INT8 運算；這也適用於 RefMod 的視覺編碼。Viggle Remake 是獨立架構，仍需專用 checkpoint，介面會清楚說明；其 Video VAE 同樣為 INT8。pi-H3 與 AnyFlow 各自必要的專用 adapter 保留。

機器的模型設定用於新建立的工作。既有工作已保存各自的設定；要套用新的模型設定，請建立新草稿。舊的執行中任務、preset、權重與 worker bundle 不會因更新而被覆蓋。


## H3 Image · Character Designer

選擇一張主圖，再選最多三張部位參考圖，依勾選順序指定臉部、髮型、服裝、手部或鞋履等用途。可選標準五視圖、全身三視圖、頭部六視圖、完整 13 視圖、自訂組合或六格表情。點選版面中的格子可以修改或還原該格提示詞。關閉六格表情可回到原視圖組合。預設沿用主圖畫風，選擇「使用版面引導圖」會加入 Hub 繪製的幾何示意圖。生成結果的格數與方向可能隨 seed 變化。

本功能移植自 [H3 Character Sheet Designer](https://github.com/ukr8b3g-cmyk/H3-Character-Sheet-Designer) 的 MiniMax H3 Image 節點，直接使用 Tela 的 H3 Image 模型。原始程式的授權與出處見 [NOTICE](tools/tela_hub/character_sheet/NOTICE.md)。

## 機器預設與素材排序

「機器設定 → 編輯設定」可為各機器指定新草稿的 VRAM 上限。留空代表自動分配，已排隊時也可單獨儲存這個預設。素材區可依名稱、入庫時間、有效使用次數、時長、收藏排序。排序不改變勾選順序。紅色「提示詞待補齊」仍可勾選。新圖片沒有描述時，素材欄位保持空白，生成草稿可套用通用文字。

FaceFix Pro 預設以 200 px 為臉部高度上限，局部 1 MP、裁切 2 倍、Beta 強度 0.4、8 步、羽化 50 px、FP16 VAE、自動分鏡與 VOSR2。未安裝 ComfyUI-VOSR2 時可取消勾選。若想檢查追蹤範圍，可先選「僅生成遮罩／預覽追蹤結果」並排程，再從結果沿用追蹤建立修復草稿。

## 直接拖曳檔案建立任務

每個區域都可選擇將新檔案加入素材庫。提示詞生成工作預設入庫，其餘工作預設僅供任務使用。

在任一工作的素材區上方拖入檔案，或按「選擇檔案」。可與下方素材庫混選。Hub 會保存輸入副本供排程、預覽和重試使用，任務專用檔案不列入素材庫。即使取消選取，副本也會保留。

- FaceFix 可將 5 支影片拖進影片區，再從素材庫選 1 張人臉圖，得到 5 項。換成 3 張人臉圖配 1 支影片會得到 3 項。未選人臉圖時會修復原片的人臉。
- Inpainting 每個原始素材各生成一項。選 SAM3.1 後，用英文描述原圖中要找的目標，例如 `red shirt`。在生成提示詞描述想要的結果，例如 `Change the shirt to blue.`。一次追蹤一個目標。找不到目標時該項會停止，可降低門檻、換關鍵字或選手動遮罩。
- Upscale 可同時選圖片和影片，逐檔放大。

## 最近結果分頁與素材刪除

「最近結果」先依結束時間由新到舊排序，每頁顯示 12 組，可用頁碼或上一頁／下一頁查看全部紀錄。執行中任務與草稿維持原本列表；清除紀錄後頁碼會自動調整。

素材卡片提供「刪除」：從素材庫隱藏這一筆，保留原始檔、共用 blob 與已建立工作的快照，避免破壞排程與過往結果。重新匯入相同檔案可恢復同一筆素材；新建任務不可選用已刪除項目。刪除後尚在執行的 VLM 結果不會把它自動加回素材庫。

```powershell
tela-hub assets delete ASSET_ID --revision 1
```

所有用於圖片、影片及手動遮罩的選取區都使用縮圖卡片與預覽按鈕。FaceFix 的圖片區是身份參考，影片區是待修復的目標，目標影片不會同時當成 guide reference 傳給引擎。Inpainting 的原始圖片／影片與遮罩也各有獨立卡片區；可多選原始素材，共用一份手動遮罩或一組關鍵字。FL2VA 首尾幀仍可分別多選。


## VRAM 與逐項跳過（0.6）

草稿確認頁可設定 VRAM 上限，留空由 Tela 自動管理。可套用到所有尚未派送項目，或在逐項編輯器設定不同值；送入排程也會保存尚未套用的輸入值。此預算不包含 SAM3 前處理。

逐項列表可「跳過此項」或「中斷此項」，其他項目繼續執行，紀錄與部分成品保留。未派送的跳過項目可恢復。CLI 同樣支援；可直接傳入外部素材路徑，自動匯入並建立工作，詳見 [CLI 指南](CLI.zh-TW.md)。


## 直接路徑建立任務（0.7）

CLI 現在可一次傳入外部圖片、影片及音訊，省略匯入與查 ID 步驟：

```powershell
tela-hub batches plan --kind motion --machine gb10 --image "D:\incoming\person.png" --video "D:\incoming\motion.mp4" --prompt "Follow the source motion."
tela-hub batches plan --kind lip --machine local --image "D:\incoming\person.png" --audio "D:\incoming\speech.wav" --prompt "Speak in sync with the supplied audio." --enqueue
```

預設建立草稿，加 `--enqueue` 才直接提交。相同旗標可重複以選多個素材；
首尾幀另有 `--first-frame`／`--last-frame`。JSON 也能用 `files` 物件，並與既有素材 ID 混用。
路徑必須由 Hub 主機讀取；JSON 內相對路徑以該 JSON 目錄解析，CLI 旗標則以目前目錄解析。
完整範例、音訊鎖定與參數說明見 [CLI 指南](CLI.zh-TW.md)。

## 草稿提示詞強化（0.8）

1. 打開生成草稿，選「強化整批」或逐項的「提示詞強化」。選 VLM 機器和故事方式，可補充角色要做什麼、手上物件、結局與原文對白。片長沿用已設定的工作。若需要逐字保留，建議使用 `(S1) <d>[Chinese] 今天一起走吧。</d>`。
2. 按「開始強化」只排程 VLM。每組獨立檢視素材，整理人物與場景，再處理動機、手部與道具連戲、視線、機位和時間，最後撰寫英文提示詞。對白及畫面文字保留原文。純文字工作依文字推演，RefMod 權重無法當成圖片看，可加參考圖或補充描述。
3. 預設勾選「自動套用強化成功的提示詞」。即使關閉瀏覽器，成功的項目也會更新草稿。失敗、跳過或等待期間改過的項目會保留原稿。點「已套用提案」可比較強化前後的文字。若想先審閱再手動套用，請在開始強化前取消勾選。等強化完成後仍可編輯，確認後再送入生成排程。

強化會核對 `<d>` 原文和次數。需要重複同一句時，請在原稿中按次數寫出。無言表演可保留動作聲，完全靜音的任務請省略對白。必要的可見文字請指定道具和位置。檢查成片時，逐句確認說話者、停頓、切鏡與片尾有沒有多餘人聲或字幕。提示詞中的時間僅供引導。

| 工作 | 建議故事方式 |
| --- | --- |
| 故事影片、首尾幀、分鏡 | 場景與逐字對白、15 秒情緒微劇、18 秒因果微喜劇、20 秒近距離互動。也可選街訪跟拍、產品實證、固定鏡位揭曉或首尾動作銜接 |
| 動作控制與換角 | 逐拍動作與重心、道具與手部連戲、身份與光影延續 |
| 說話及唇形同步 | 口白與呼吸、訪談反應、近距離互動 |
| 局部重繪與臉部修復 | 局部材質還原、身份與光影延續，保留遮罩外內容 |
| H3 Image | 敘事瞬間、海報與資訊層次、商品與材質攝影 |

原生首幀、尾幀及雙端定位使用 I2VA、L2VA、FL2VA。一般圖片參考（含 I2V + Audio）依 Tela 的 `--ref` 使用 Ref2VA 六段格式。無參考影片生成採 T2VA。H3 Image 分純文字與圖片編輯。放大、烘焙、素材描述及維護工作不消費生成提示詞，因此不顯示強化。

一般影片強化（Motion Control 除外）依影像軌長度取樣五個時間點，避開片尾只剩音訊的部分。若取不到畫面，系統會往前取樣並在紀錄中標示調整後的時間。快速動作可能漏掉，重要細節請寫進故事方向。音訊會讀取長度與前 180 秒的靜音區間，沒有語音轉文字。Swap 與 Lip 各段沿用同一提示詞。素材庫描述和所有強化均使用 Muse-Glimmer-1.5 30B。素材庫與 Motion Control 使用 16K 上下文，其他強化使用 64K。VLM 另有顯存需求，不受 Tela 渲染預算控制。

Motion Control 會單獨描述原圖中的人物與場景。每段從保留區間取前、中、後三幀，交界共用。兩段共取五幀。若模型只能確認少於兩幀有可辨識的表演者，就只要求跟隨影片中可見的動作。快速轉身和短暫手勢可能漏掉。草稿中的 [Motion 2 @72-144] 表示第二段使用 24 fps 的第 72 至 143 幀，生成時只會傳入該段的動作。原圖描述和逐段動作分開快取在工作機的 .hub/enhance-cache。同一模型、同一設定下重複配對，直接組合提示詞，省下重新看圖、撰稿與規劃。

「從上一段尾畫面延續動作」預設開啟。第二段起，沿用原圖固定外觀與環境，並從前一段最後五幀挑選清晰尾圖。重疊秒數由接縫兩側平分。每側至少五幀時，下一段開頭會鎖定上一段已生成的連續畫面，長度就近對齊 5、22、39 等幀數，最多取前一段主體的長度。1.5 秒通常鎖定 22 幀，3 秒通常鎖定 39 幀。重疊設為零時只使用尾圖。成片每幀保留一次，聲音沿用原時間軸。來源有刻意切鏡時可關閉延續。

素材庫補提示詞會忽略 JSON 的額外附註欄位，仍驗證所有必要欄位；格式不合時重試該張一次，失敗後繼續其他圖片。已完成的結果會匯回素材庫，即使整批有失敗；既有文字與版本衝突保護仍有效。批次維持失敗狀態並顯示錯誤，下一次「補上所有缺的提示詞」只選仍缺少內容的素材。已派送工作的程式快照不會改變，修正後請建立新的補缺工作。

寫作及推理設計參考 [MiniMax H3](https://github.com/MiniMax-AI/MiniMax-H3/tree/main/skills/h3-prompt-writing) · [MiniMax H3 Image](https://github.com/MiniMax-AI/MiniMax-H3-Image/tree/main/skills/h3-image-prompt-writing) · [T8 Creative DNA](https://github.com/T8mars/minimax-h3-prompt-skill-T8) · [ComfyUI-llama-cpp VLM](https://github.com/LBK888/ComfyUI-llama-cpp_vlm)


## 媒體瀏覽與 H3 圖片編輯

建立任務、生成畫廊及素材庫的影片縮圖支援滑鼠懸停有聲播放，移開即暫停。瀏覽器若禁止有聲自動播放，先點擊縮圖播放一次。素材庫和畫廊可直接點縮圖放大；圖片和影片保持比例，高度不超過視窗的 80%。查看彈窗支援 ←／→ 上一筆／下一筆、↑／↓ 捲動、空白鍵播放／暫停影片、Delete 刪除（會先確認）。文字輸入欄內保留原本的編輯按鍵。畫廊「重新生成」先建立新 seed 的可編輯草稿，確認 prompt 後再送入排程。

在「建立任務」切換工作時，已選素材會保留。不支援或超過數量上限的素材顯示為灰色並標示「本次不使用」，可按 × 移除。切回相容的工作時會再使用。改過的 Prompt 會帶到有 Prompt 欄位的工作。其餘設定沿用目前瀏覽器為各工作分別記住的參數。離開後重新進入「建立任務」會清空選取。

畫廊卡片和放大預覽共用三個操作。「重新生成」用新 Seed 建立草稿。「下一步任務」把成品當成新素材，圖片和影片預選 Upscale，影片可改選 Dub。新素材只供任務使用，不會自動加入素材庫。「重開原任務」則帶回該筆原始素材及參數，供修改後再建立草稿。從任務佇列按「重開原任務」預設帶回整批素材。

表情按鈕與「標記」共用評分。灰色表示未評分，按一下給 3 分，繼續按依序切換為 4、5、1、2、3 分。可在「標記」選「無」清除。依評分排序時，未評分成品排在最後。「全部選取」會選取所有頁面符合目前篩選條件的成品。

- **H3 Image**：零張參考圖為文字生圖；多選時逐張建立獨立工作，套用同一份 prompt，每項工作最多一張參考圖。
- **H3 Image（多圖參考）**：主要圖一張，次要圖零至十五張；所有圖片共同編輯，不做素材配對批次。主要圖為 `<Picture 1>`，次要圖依勾選順序編號，可點標籤插入 prompt。提供人物取代、人物融入場景、更換物體、換衣、風格轉換和多人物融合模板。生成張數預設二，每張使用不同 seed。
- 兩種 H3 圖片工作預設上限為 **2.0 MP**。模板參考 [MiniMax H3 Image 官方提示詞指南](https://github.com/MiniMax-AI/MiniMax-H3-Image#prompting-tips)，仍應明確寫出各圖提供的內容、位置及要保留的部分。

### Motion Control 起始姿勢一致

草稿可逐項、整批或只校正勾選項目。每次都取原始人物圖及驅動影片第 10 幀，若畫面接近全黑、全白或純色，會在前 60 幀內尋找替代。相同影片只抽取一次。人物側身或遮擋時，可用動作補充欄明確指定頭部方向、左右手和構圖。

- 預設 Ideogram 骨架引導。執行機器的 ComfyUI/models/detection 下需要 vitpose-l-wholebody.onnx，VLM Python 需要 numpy、OpenCV 及 onnxruntime。適合畫面中央單人，無可靠骨架時會停止該項。
- Ideogram 輪廓引導以 FFmpeg 產生邊緣圖，無需骨架模型。H3 Image 保留原雙圖法。ControlNet 採用五幀短片的首幀，屬實驗選項。
- 勾選提示詞強化後，校正完成才會把新圖交給 VLM，自動套用成功結果。再勾選自動排程，所有指定項目都成功且未改動時才會送出。只選一部分會另外建立生成批次，其餘項目保留草稿。可關閉瀏覽器。完成代表檔案與版本驗證通過，不保證動作、外觀和手指完全符合。建議先用一項測試。

### LoRA

建立任務時展開 LoRA，按「掃描 LoRA」。掃描執行機器的 Tela 及 ComfyUI 模型目錄下的 loras 子目錄。可同時指定多個相容的 safetensors 權重並設定強度、Fold 或 Branch。切換執行機器會清除選擇。請確認基底架構、量化與授權，避免在已融合加速權重的模型上疊加同類加速器。LoRA 只影響最終生成，姿勢校正由獨立的輔助模型執行。


### 重新載入更新後的 Hub

Hub 是背景服務，關閉瀏覽器或再次執行 UI 啟動器都會沿用既有程序。更新程式後，請等佇列閒置，再按頂端的「重啟 Hub」。它使用閒置檢查，完成後自動重載網頁；不會中斷生成。亦可用 CLI `call hub.restart_idle`。每次服務啟動會固定當時的 HTML、JavaScript 與樣式，避免舊後端搭配新前端而出現缺少功能或 404。

## 工作設定與批次強化

- 每個素材區可分別搜尋檔名、描述、標記與收藏集，空格分隔的關鍵字需全部符合。全選／清除可見項目會保留其他勾選。
- Upscale 可選 RelayVSR 2× 或 4×（需匹配的模型與 VAE），SeedVR2 3B 可選 2×、3×、4×。進階 JSON 的 upscaler 優先。
- H3 Image 與 H3 Image（多圖參考）使用 MiniMax H3 Image 與自動圖片 VAE。影片的模型設定不會覆蓋這些工作。
- 「強化整批」可勾選「套用後自動排入任務」。必須開啟自動套用。所有項目成功且版本仍吻合才會送出原草稿。若中途修改、跳過、取消或失敗，請回草稿檢查。暫停派單的機器會保留已排隊的工作。
- 完成影片預設停在 0.1 秒。點「顯示結果」或「顯示比較」會從頭播放。
- 透過 Hub 更新引擎成功後會清理比前一版更舊的受管理安裝。草稿、未完成工作或其他機器仍引用的版本會保留到後續更新。保留的前版可由機器設定指定執行檔。

## Tela 0.5.25 工作

「機器設定」中按「檢查與安裝模型」，可只選 Ideogram、ControlNet 或 SeedVR2 7B Sharp。下載前確認機器和空間。Ideogram 使用 [官方權重](https://huggingface.co/ideogram-ai/Ideogram-4.6-dev-Comfy)，請先取得存取權並在執行機器以 `hf auth login` 登入。Hub 在該機器讀取登入資訊，不要把 token 寫進工作設定。

| 工作 | 設定 |
|---|---|
| Ideogram 4.6 dev（文字生圖） | 預設方圖、12 步。用雙引號指定正確字樣。張數預設 1。 |
| Ideogram 4.6 dev（多圖參考編輯） | 一張主圖及最多 15 張次要圖，依序點標籤插入 the first image、the second image 等。每組預設產出兩張。背景鎖定沿用主圖尺寸，適合局部修改。融合與換風格請關閉。所有參考共用 20,480 個影像 token 的限制。 |
| ControlNet | 使用 Fun ControlNet Union 2.0。控制圖或影片須預先製作深度、骨架或邊緣。另可選外觀參考圖。強度預設 1，採樣比例預設 0 到 1。 |
| Dub | 可多選影片，共用音效或對白描述。每部影片各建立一項工作，保留原影像和片長，重新生成音軌。 |
| Extend | 輸出秒數包含保留的開頭。影格數以 24 fps 計算。硬鎖定影片可用 5、22、39、56…幀，保留音訊用 39、90、141…幀。柔性參考允許其他幀數。 |
| Spectral Tracing | 在支援的 H3 工作可選關閉、開啟或加速。加速模式也會簡化參考影像。僅適用單階段相容採樣器，不能套用於 ControlNet、Dub、Extend 或原生長片視窗。 |
| Upscale | SeedVR2 7B Sharp 使用 7B Sharp FP16 檔及 EMA VAE。支援 2×、3×、4×。 |

[官方 CLI 參考](https://github.com/sfumato-ai/tela/blob/v0.5.25/docs/cli.md)
