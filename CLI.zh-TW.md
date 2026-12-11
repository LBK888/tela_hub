[English](CLI.md) | **[繁體中文](CLI.zh-TW.md)**

# CLI 與 AI agent 操作指南

AI agent 的操作指引請見 [SKILL.md（英文）](SKILL.md)。另可參考
[功能對照](FEATURES.zh-TW.md)與[維護說明](MAINTENANCE.zh-TW.md)。

CLI、HTML UI 與具驗證的本機 API 使用**相同的 Service 操作**、驗證規則、
功能目錄與持久化佇列。CLI 本身不載入 GPU 模型。需要時，指令會啟動背景 Hub。
請沿用 UI 的 `--data` 與 `--port`；全域參數必須放在**子命令之前**。

```powershell
tela-hub --data G:\tela\tela_hub\hub_data --port 8765 start
tela-hub capabilities
tela-hub catalog
```

`capabilities` 回傳 JSON，列出所有操作的必要／選用參數、是否修改資料，以及目前的
工作目錄。工作定義包含 `label_en`、`help_en`、素材角色的 `categories`／`min`／`max`、
適用的 `form.fields`、提示詞模板與預設值。請使用工作**鍵值**，不要使用翻譯後的顯示名稱。
目前目錄包含 23 種生成／VLM 工作與 4 種維護工作。

一般指令以 stdout 輸出 JSON。錯誤以 stderr 輸出 `{"error":"message"}`，並以退出碼 1 結束；
使用者中斷 CLI 時退出碼為 130。`--help` 為純文字，`jobs logs --follow` 直接串流輸出 log。
停止 CLI 程序或關閉瀏覽器，不會取消已提交的工作。

## 避免 shell 引號問題

建議使用 UTF-8 JSON 檔，尤其是在 PowerShell 中：

```powershell
tela-hub batches plan --file .\plan.json
tela-hub call batches.plan --file .\plan.json
tela-hub call batches.plan '@.\plan.json'
Get-Content -Raw -Encoding UTF8 .\plan.json | tela-hub call batches.plan '@-'
```

`capabilities.operations` 中的每個操作都能用 `call OP` 呼叫。位置參數可為 JSON 物件、
`@FILE` 或代表 stdin 的 `@-`。新工作型態也能直接呼叫，不必等待專用 CLI 子命令。
JSON 中的匯入路徑是 **Windows Hub 主機**的路徑，不是遠端 GPU 機器的路徑；
Hub 會自動傳送已選素材。

## UI／CLI 功能對照

| UI 功能 | CLI |
|---|---|
| 所有生成工作與排列組合批次 | `catalog`、`batches plan --file` |
| 機器設定、連線檢查、暫停派單 | `machines save --file`、`check ID`、`pause ID [--resume]` |
| 匯入／掃描／篩選素材 | `assets import PATH --category CATEGORY [--name NAME]`、`scan --root PATH`、`list` |
| 編輯／改名／刪除素材 | `assets edit ID --revision N --description-file FILE [--scene-file FILE]`、`rename`、`delete` |
| 為已選圖片生成提示詞 | `batches.plan` 使用 `character_prompt` 或 `motion_prompt` |
| 補齊所有缺少的提示詞 | `assets fill-prompts --machine ID [--cpu]` |
| 查看草稿、排程、中斷、調順序 | `batches get`、`enqueue`、`cancel`、`delete`、`reorder` |
| 修改個別最終 prompt／seed | `jobs edit ID --revision N --prompt-file FILE --seed N` |
| 編輯個別分鏡 | `jobs edit ID --revision N --shots-file FILE` |
| 進度、耗時秒數、增量 log | `jobs get`、`batches get`、`jobs logs [--follow]` |
| 最終輸出與比較影片 | `jobs results ID` |
| 將任意成品／RefMod 命名入庫 | `jobs import-result ID --name NAME [--category CATEGORY] [--artifact FILE]` |
| 最近結果分頁 | `batches list --status succeeded --newest --offset 0 --limit 12` |
| 清除已完成紀錄、保留成品 | `batches clear-completed` |
| 安裝或更新 Tela／Hub | `maintenance prepare KIND --machine ID [--file OPTIONS.json]`，再執行 `maintenance enqueue PREVIEW_ID` |
| 模型檢查／安裝 | `models check --machine ID [--model MODEL_ID ...]`，再執行 `maintenance enqueue PREVIEW_ID` |
| Windows 登入啟動 | `autostart enable`、`disable`、`status` |

素材分類為 `ref_char`、`ref_pics`、`ref_vids`、`ref_voice`、`ref_masks`、`ref_mods`。
列表維持 JSON 陣列格式，可加入以下篩選條件：

```powershell
tela-hub assets list --category ref_pics --search teacher --offset 0 --limit 20
tela-hub batches list --machine gb10 --status failed --newest --limit 12
```

`--limit 0` 回傳空陣列；省略 limit 則回傳所有符合項目。每頁 12 筆與 UI 相同。
若需要總數，請在分頁前先取得並計算符合條件的紀錄。

## 建立草稿 → 檢查 → 編輯 → 排程

以下範例建立場景圖 × 動作影片的所有組合（2 × 2 = 4）。
請將 ID 換成 `assets list` 與 `machines list` 的實際值：

```json
{
  "kind": "motion",
  "machine": "local",
  "name": "Motion tests",
  "images": ["IMAGE_A", "IMAGE_B"],
  "sources": ["VIDEO_A", "VIDEO_B"],
  "megapixels": 1.2,
  "aspect_ratio": "9:16",
  "chunk_seconds": 10,
  "overlap_seconds": 3,
  "pose_priority": true,
  "seed": null
}
```

`seed: null` 會為每個輸出抽取並固定各自的隨機 seed；整數則讓所有輸出使用同一個固定值。
輸出會裁切而不拉伸。`aspect_ratio: "original"` 保留來源比例，Lip Sync 則取人物圖比例。
草稿會列出實際的原生／最終尺寸、展開後的提示詞與 seed。提示詞可自由編寫，不要求六段格式。
Motion／Swap 需有素材的角色描述，或提供明確的 `prompt`。

```powershell
tela-hub batches get BATCH_ID
tela-hub jobs get JOB_ID
tela-hub jobs edit JOB_ID --revision 1 --prompt-file .\final-prompt.txt --seed 42
tela-hub batches enqueue BATCH_ID
tela-hub jobs logs JOB_ID --follow
tela-hub jobs results JOB_ID
```

編輯素材或工作前先讀取目前 revision。過期 revision 會被拒絕，避免覆寫較新的修改。
工作只在派送前可編輯；已派送工作重試時，會保留固定設定、引擎與 helper bundle。
`jobs get` 提供 `remote.progress` 與 `elapsed_seconds`，執行耗時不含排程等待。
舊紀錄的估計值以 `elapsed_estimated` 標示。

## 其他批次配方

將以下設定與 `machine`、`name` 及適用的解析度／seed 欄位組合。
各模式接受的選項不同，請先讀取工作目錄中的表單定義與預設值。

| 工作鍵值 | 素材與選項配置 |
|---|---|
| `swap` | ref_char 的 `images` × ref_vids 的 `sources` |
| `lip` | ref_pics 的 `images` × ref_voice 的 `sources`，長音訊分段處理 |
| `reference_video`、`talking_video` | `images` × `voices`；`options.audio: "selected"` 鎖定各自的原音軌 |
| `keyframe_video`、`pi_video` | `options.first_frame_ids` × `options.last_frame_ids`，可省略其中一側 |
| `multi_reference`、`native_long_video`、`reference_cache`、`flow_sampler`、`anyflow_video` | 已選 `images`、`sources`、`voices` 共同引導同一個輸出 |
| `image` | 可選參考 `images` 與提示詞，不使用長度或分段欄位 |
| `viggle_swap`、`viggle_edit` | 角色／編輯圖片及恰好一部來源影片 |
| `refmod_build` | 圖片／影片／音訊合計最多 256 個；`options.name` 命名自動入庫的 RefMod |
| `refmod_render` | `options.refmods: ["asset:REFMOD_ID"]`，可另選素材參考 |
| `storyboard` | `options.shots` 為陣列或含 shots 陣列的物件，可另選共用參考素材 |
| `inpaint` | `options.canvas_id` 與 `options.mask_id`，可另選身份參考 |
| `facefix` | `sources` 選一部影片，`images` 可選臉部參考；SAM3.1 自動或手動遮罩 |
| `upscale` | 一張圖片或一部影片，例如 `options.upscaler: "relayvsr:x2"` |
| `character_prompt`、`motion_prompt` | `images` 分別取自 ref_char 或 ref_pics；一批共用一次 VLM 載入 |

首尾幀排列組合範例（4 個輸出）：

```json
{
  "kind": "keyframe_video", "machine": "local", "seconds": 5,
  "megapixels": 1.2, "aspect_ratio": "9:16", "seed": null,
  "options": {"first_frame_ids": ["A", "B"], "last_frame_ids": ["C", "D"], "audio": "none"}
}
```

圖片 × 鎖定音訊範例：

```json
{
  "kind": "talking_video", "machine": "gb10", "seconds": 10,
  "images": ["IMAGE_A", "IMAGE_B"], "voices": ["AUDIO_A", "AUDIO_B"],
  "options": {"audio": "selected"}
}
```

要生成與長音檔等長、分段後拼接的說話影片，選 `lip` 並將音訊 ID 放在 `sources`。
原生 Talking Head／I2V 依 `seconds` 生成指定長度。`options.audio: "generate"` 表示生成音訊。
Talking Head 與 I2V 必須有音訊；Lip Sync 使用既有音軌。

自動 FaceFix 範例：

```json
{
  "kind": "facefix", "machine": "local",
  "images": ["FACE_REFERENCE_ID"], "sources": ["TARGET_VIDEO_ID"],
  "megapixels": 1.2, "aspect_ratio": "original",
  "options": {"auto_mask": "sam3", "mask_prompt": "face", "sam3_threshold": 0.5, "audio": "forced"}
}
```

手動遮罩請設定 `options.auto_mask: "manual"` 與 `options.mask_id`。
舊的 `options.canvas_id` 仍可用。分鏡與 RefMod 選項中的素材使用 `asset:ASSET_ID`，
不是 GPU 機器的私人檔案路徑。

## 結果、中斷與清理

```powershell
tela-hub jobs import-result JOB_ID --name "My finished video" --category ref_vids
tela-hub jobs import-result JOB_ID --name "Comparison" --artifact comparison.mp4
tela-hub assets rename ASSET_ID --revision 1 --name "New name"
tela-hub assets delete ASSET_ID --revision 2
tela-hub batches cancel BATCH_ID
tela-hub jobs retry JOB_ID
tela-hub batches reorder BATCH_ID_2 BATCH_ID_1
tela-hub batches clear-completed
```

刪除執行中工作會請求中斷，保留可見的「已中斷」紀錄及部分成品。
刪除已結束的紀錄會清除 log 與中間檔；最終輸出仍平放於 `results/ID.ext` 與
`results/ID_compare.mp4`。成功紀錄可整批清除，素材庫匯入的獨立副本仍會保留。
刪除素材會使它無法被新任務選取，但保留舊工作的固定輸入；重新匯入同內容／同分類可恢復。
缺少的成品不會被靜默重新生成。

## 確認版本後的維護

```powershell
tela-hub maintenance prepare update_tela --machine gb10
tela-hub maintenance prepare update_hub --machine local
tela-hub models check --machine local
# 查看回應中的版本／模型與預覽 id，再將該預覽加入排程：
tela-hub maintenance enqueue PREVIEW_ID
```

`maintenance prepare` 的 `--file` 讀取的是**選項物件**，例如
`{"version":"v0.5.19","cuda":"cu128"}`。模型子集 ID 取自檢查結果的 `models.items[].id`。
檢查結果在 12 小時後或機器設定改變後失效。維護工作使用一般機器佇列，不需要提示詞草稿。

## HTTP 客戶端

伺服器只綁定 loopback。從本機 `/api/bootstrap` 取得 token，再以 `X-Hub-Token`
傳送 `POST /api/call`，內容為 `{"op":"batches.plan","args":{...}}`。
成功回傳 `{"result":...}`；錯誤回傳 `{"error":"message"}` 與非 2xx 狀態。
請勿將 token 或 Hub 連接埠暴露到區網；Windows Hub 透過 SSH 連接 GPU 機器。
