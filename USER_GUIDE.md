# Tela Hub 使用說明

在 Windows 雙擊 `G:\tela\tela_hub\tela_hub.bat`，或在 PowerShell 執行：

```powershell
cd G:\tela
.\tela_hub.bat
```

會開啟 <http://127.0.0.1:8765>。這是有後端的本機 HTML 應用，請用啟動檔開啟，不要直接雙擊 index.html。關閉瀏覽器不會停止工作。後端需要 Python 3.11 以上，使用 Python 標準庫、SQLite 與原生 JavaScript；不需要 npm、Node、Flask、PyTorch 或常駐模型服務。VLM 與 Tela 只在執行對應任務時由子程序載入。

## 工作方式

1. 新安裝的「機器設定」先建立本機；可新增 `user@192.168.1.100` 等 SSH 主機。從既有資料庫升級會保留原機器。按「檢查 Tela／VLM」可檢查原生 Tela、FFmpeg、Python、VLM runtime 與 GPU。檢查不會載入模型。其他 Linux 機器也可透過 SSH 新增；需先完成金鑰登入與 known_hosts。
2. 「素材與提示詞」可上傳檔案，或按「匯入既有 ref_* 資料夾」掃描 `tela-windows-works`。角色圖放 ref_char；含人物與背景的圖放 ref_pics；動作影片放 ref_vids；長音訊放 ref_voice。重複內容會去重，不重複複製。
3. 勾選圖片後按「為已選圖片重新生成提示詞」，選擇本機或 GB10 的本地 VLM，建立草稿再排程。「補上所有缺的提示詞」會掃描全部角色圖與場景圖：角色圖需要角色描述，場景圖需要角色描述與場景描述；只填補空白欄位，保留已有人工文字。也可直接編輯描述。一批圖片只載入一次 VLM。重新生成時若使用者又手動改了描述，人工修改優先；VLM 結果保留為可查看、修改與套用的提案。
4. 「建立任務」包含官方十二節功能與兩種 VLM 工作，選單附簡短中文說明。Motion control、Character Swap、人物圖＋長音訊會展開圖片 × 來源的所有組合；VLM 是一批多圖。其他原生模式會將勾選素材組成同一項任務，依選取順序編號；首尾幀、遮罩、RefMod、分鏡與模型參數在「原生選項」設定。完整對照與 JSON 範例見 [FEATURES.md](FEATURES.md)。
5. 先「建立草稿」，每部影片都會列出圖片、來源、解析度、seed 與完整六段最終 prompt。可以逐部修改，確定後再「送入排程」。排隊中但尚未派送的個別工作也可修改；一經派送即固定。隨機 seed 在建立草稿時抽取，重開、重試與分段續跑都沿用原值。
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
| `results/<job-id>` | 本機可觀看的 output.mp4、comparison.mp4 |
| `server.log`、`bootstrap.log` | 調度器與啟動錯誤 |

目標機器的 `<工作資料夾>/.hub` 保存遠端素材快取、固定工具 bundle、job 狀態與分段檔。移除排程只隱藏／取消工作，保留素材、log 與結果。這些資料可能很大，需自行備份／規劃磁碟空間；不要在活躍工作中清理 `.hub` 或 hub_data。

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
.\tela_hub.bat assets import 'G:\素材\新圖.png' --category ref_pics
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
  "name": "舞蹈測試 2 × 5",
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

可用 operations：`state`、`machines.list/save/check/pause`、`assets.list/get/import/scan/edit/plan_missing_prompts`、`batches.list/plan/get/enqueue/reorder/cancel/delete`、`jobs.get/edit/retry/logs/results`、`autostart`。`assets.plan_missing_prompts` 接受 machine（可選 cpu），回傳按角色／場景分組的補缺草稿。所有修改的 asset/job 請傳目前 revision，避免覆寫別人的修改。`batches.reorder` 需傳所有未隱藏 batch ID 的完整順序，執行中組保持優先直到整組完成。

「機器設定」提供「安裝 Tela」、「更新 Tela」及「更新 Tela Hub」，先建立可檢查的維護草稿，再送入該機器排程。模型權重需另外準備；專用模型缺少時會明確報錯。安裝、升級、ARM64 原始碼建置與遠端檔案清理規則見 [MAINTENANCE.md](MAINTENANCE.md)。

遠端 Hub 生成結果位於機器設定的 `<root>/.hub/jobs/<job-id>/`。UI 顯示成功且本機 `hub_data/results/<job-id>` 檔案已下載後，可刪除該筆已完成工作的遠端副本。請保留執行中工作、共用 `.hub/blobs`、`.hub/bin` 及本機資料庫。

HTTP 僅綁 127.0.0.1，寫入請求需 `X-Hub-Token`。同一使用者的本機程式可從 `GET /api/bootstrap` 取得 token；請勿將服務反向代理到公開網路。影片支援 HEAD／Range，觀看不需把整檔載入記憶體。瀏覽器沒有 autoplay；背景分頁暫停 polling。

自訂資料夾／port 的全域參數放在子命令之前：

```powershell
python .\tools\hub.py --data G:\my_hub_data --port 8766 open
```

## 驗證範圍

`python -m unittest discover -s tools -p test_tela_hub.py -v` 涵蓋 Cartesian 展開、隨機 seed 保存、逐項 prompt CAS、queue 競態／排序／取消、斷線保留 slot、VLM revision 衝突、agent 重複啟動、PID 重用、HTTP 權限與 Range，以及 CPU 測試引擎的分段中斷續跑和真實影片比較輸出。這些測試不會載入模型。

已另測本機／GB10 runtime check、GB10 獨立 CPU adapter 的上傳／斷線重連／重複 launch／log 回收，以及真實瀏覽器的 2×5 草稿、個別 prompt/seed 編輯、重新整理保存、上傳與三種視窗寬度。21 項 Hub 測試均通過。GPU 渲染與 VLM 使用既有 long_render／vlm_prompts；本次 UI 驗證期間 GPU 有既有工作，未插入新的正式生成工作。

介面採 True-black flat（seed 1424358451），以實際參考圖 × 動作影片組合作為主要工作元素。四個畫面分別回答：下一組在哪台機器跑、這次要產生哪些組合、圖片描述是否足夠、目標機器能否執行。所有數量均讀取實際資料，沒有示意完成紀錄。字型隨程式離線提供，授權見 static/Inter-LICENSE.txt。

版面檢查：1440／768／390px 無 FAIL、無 console error、無橫向溢出。保留的 tiny-text 提醒來自 12px 檔名／時間／狀態副文字；主要內容與欄位使用 13–14px，以保持佇列密度。背景調度器閒置實測約 32.2 MiB、10 秒取樣 CPU 約 0%（不含瀏覽器與生成子程序）。

2026-12-11 UI 修正：縮圖／探測、SSH 輪詢、本機代理與新工作 bundle 的巢狀程序均套用 Windows 隱藏視窗政策。原本手動 CLI 的 helper 檔案保持原位元組，避免改變舊 batch 的 resume hash；舊 frozen bundle 仍可部署。逐項任務可點整列或按 Enter／空白選取，不再提供「查看」按鈕。27 項 Hub 回歸測試通過（21 項原測試＋`test_hub_ui_revision.py` 的 6 項）；另驗證 74 張角色圖、整列選取、MP／比例、補缺草稿、手機不溢出與執行中 GB10 代理 PID 保持一致。建立任務畫面的 tiny-text 提醒主要是密集素材網格的檔名／狀態副文字，主表單仍為 13–14px。

獨立套件與官方模式驗證：共 63 項測試（2 項依平台跳過），涵蓋十二節模式的命令建構、無效組合、分鏡素材路徑、採樣器相同 seed、CLI 列出圖片／音訊／RefMod 結果、刪除已回收遠端結果及安裝封存檔路徑檢查。另驗證 wheel 在 checkout 外載入、23 個中文生成選單、維護草稿與手機版面。本機原生 Tela 已驗證為 0.5.19；GB10 既有工作保留原 0.5.16。這些驗證不代表已執行所有專用模型的 GPU 生成。
