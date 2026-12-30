[English](CLI.md) | **[繁體中文](CLI.zh-TW.md)**

# CLI 與 AI agent 操作指南

## Tela 0.6.1

新建 Long Video 預設使用 Latent 逐段續接。故事庫匯入改用 `batches.plan` 的 `prompts` 與選填的 `prompt_seconds`，舊版 `stories.start` 保留相容性。Long Video 可用 `--no-latent-chain` 或 `options.latent_chain=false` 切回原生視窗。`stories.start` 使用 `continuous=true` 搭配 `latent_chain=false` 選原生視窗，使用 `continuous=false` 選每段獨立生成。已知低於 0.6.1 的工作機保留原預設。

以下範例建立草稿，請沿用既有的全域 `--data` 和 `--port`。最後的 JSON 供 `tela-hub call stories.start --file story.json` 使用。請代換機器、素材及故事 ID。

```powershell
tela-hub batches plan --kind native_long_video --machine local --seconds 20 --target-segments 4 --latent-chain --keep-latent --prefix-noise-aug 0.1 --prompt-file story.txt
tela-hub batches plan --kind extend --machine local --video clip.mp4 --anchor-side tail --anchor-frames 39 --keep-latent
tela-hub batches plan --kind extend --machine local --latent prev.safetensors --anchor-audio --anchor-frames 39 --keep-latent
tela-hub batches plan --kind latent_decode --machine local --latent a.safetensors --latent b.safetensors --decode-overlap 39 --decode-format mp4
tela-hub batches plan --kind image --machine local --prompt-file image.txt --megapixels 1.2 --latent-upscaler "model.safetensors:6+2:x2" --spark-warmup 0.15
```

兩階段放大的 `--megapixels` 限制最終成品像素。`:x2` 會把第一階段的寬、高約減半，再放大到目標尺寸。自訂 `:size=寬x高` 也受此上限限制。

```json
{"machine":"local","ids":["STORY_A","STORY_B"],"continuous":true,"latent_chain":true,"keep_latent":true,"prefix_noise_aug":0.1,"auto":false}
```

API 路徑使用 `files.latents`，已有素材使用 `sources` 和 `ref_latents`。若需指定每個接點，請重複 `--join-overlap` 或傳入 `options.decode_overlaps`，長度須為片段數減一。以 `--decode-format safetensors` 只合併。長影片用 `--initial-latent-id`，Story 用 `initial_latent_id`。自行選取故事時，可透過 `cut_before` 列出需另起新場景的故事 ID。結果另存時，使用 `jobs.import_result` 指定 `artifact: "output.safetensors"` 與 `category: "ref_latents"`。詳見[操作指南](USER_GUIDE.zh-TW.md)。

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

### 角色包、物件包與單張圖片

`ref_char` 是角色包，`ref_objects` 是物件包。場景與單張人物照仍歸在 `ref_pics`。其他分類有 `ref_vids`、`ref_voice`、`ref_masks` 和 `ref_mods`。

每包至少要有一張圖片。可一次指定多個檔案，也能指定一個只放該包材料的資料夾。匯入不會走訪子資料夾。照片、聲音及文件可同時匯入，原檔名需互不重複。建議使用 `headshot.png`、`turnaround.png`、`voice.wav`、`profile.txt`、`line.txt`。簡介會作為初始描述，台詞只供查閱。

~~~powershell
tela-hub assets import "D:\cast\小林" --category ref_char --name 小林
tela-hub assets pack car.jpg side.jpg note.txt --category ref_objects --name 紅車
tela-hub assets read PACK_ID --output 小林.zip
tela-hub assets copy PACK_ID --revision 1 --name 小林副本
tela-hub batches plan --machine local --kind reference_video --image-id PACK_ID
~~~

`assets.pack` 接受 `category`、`name` 和絕對路徑陣列 `paths`。用 `assets.read` 取得 `info.pack.members` 清單與整包下載網址 `media_path`。複製、改名、刪除與批次移除均用包 ID 和最新 revision。複製後新包有獨立 ID，底層共用不可變檔案。刪除整包只會移出素材庫，已建立的工作和副本仍可使用。

FaceFix / Pro 優先用大頭照。I2V + Audio、Multi-Reference 和 Long Video 優先用七視圖，Talking Head 優先用大頭照。若未提供指定視圖，會用包的主圖。生成音訊且沒有另選音檔時，這四種有聲任務會帶入包內第一個聲音作為音色參考。可用 `--no-pack-voice` 或 JSON 的 `pack_voice: false` 關閉。多角色批次會逐一配對，不會交叉套用其他角色的聲音。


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

Motion Control 的新任務預設啟用分段續接。可用 `--no-motion-tail` 關閉，JSON 欄位為 `motion_tail`。搭配 `--enhance --chunk-seconds 13 --overlap-seconds 1.5` 逐段分析，總重疊由接縫兩側平分。所有強化和素材庫描述均使用 Muse-Glimmer-1.5。以 `--enhance-machine local` 或 `--enhance-machine gb10` 指定強化機器。舊的 Motion 參數 `--route muse` 仍可用。模型只在需要新分析時載入。更換來源或分段長度後請重新強化。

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
| `inpaint` | `options.canvas_id` 或 `options.canvas_ids`，搭配手動遮罩或 SAM3.1 關鍵字 |
| `facefix_pro` | 主角參考圖 × 影片，分鏡追蹤、局部遮罩及修復，可先只跑追蹤 |
| `facefix` | `images` 人臉圖 × `sources` 影片，人臉圖可省略；SAM3.1 自動或手動遮罩 |
| `upscale` | 每張圖片或每部影片各一項，例如 `options.upscaler: "relayvsr:x2"` |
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

有檔案輸入的工作加上 `--task-only`（API `task_only: true`）可讓新素材不出現在素材庫，磁碟仍保留輸入副本。Inpainting 可用 `--mask-prompt` 啟用 SAM3.1（API 設定 `options.auto_mask="sam3"` 與 `options.mask_prompt`），以英文指定畫面中一個既有物件，不能同時指定手動遮罩。

```powershell
tela-hub batches plan --machine local --kind facefix --image face.png --video a.mp4 --video b.mp4 --task-only
tela-hub batches plan --machine local --kind inpaint --canvas a.png --canvas b.mp4 --mask-prompt "red shirt" --prompt "Change the shirt to blue." --task-only
tela-hub batches plan --machine local --kind upscale --image a.png --video b.mp4 --task-only
```

### 新草稿的 VRAM 上限與 Character Designer

```powershell
tela-hub machines set-default-vram local --vram-gb 29
tela-hub machines set-default-vram local --unlimited-vram
tela-hub batches plan --machine local --kind character_designer --image lady.png
tela-hub batches plan --machine local --kind character_designer --image lady.png --secondary-image hat.png --options-file sheet.json
```

第一行只改變之後建立的草稿，第二行恢復自動分配。單次任務的 `--vram-gb`、`--unlimited-vram` 或 `options.vram_budget` 優先。已有草稿、排程、ComfyUI 工作及 VLM 都不受影響。

`sheet.json` 範例

```json
{"designer":{"style":"photo","use_layout_image":true,"state":{"views":["face_front","body_front","body_back"],"reference_roles":{"reference_image_1":"head","reference_image_2":"same_character","reference_image_3":"same_character"}}}}
```

主圖為 Picture 1。選用版面引導圖時佔 Picture 2，再依序放最多三張部位參考圖。以 `state.expression_sheet=true` 製作六格表情。在 `catalog.tasks.character_designer.designer` 查詢預設、視圖 ID 與可用角色。呼叫 `designer.preview` 時傳入相同的 `designer` 與部位參考張數 `references`，可預覽尺寸、版面及提示詞。尺寸選項放在 `state.size`，手動寬高使用 32 的倍數。

### FaceFix Pro

```powershell
tela-hub batches plan --machine local --kind facefix_pro --image face.png --video a.mp4 --preview-only
tela-hub batches plan --machine local --kind facefix_pro --image face.png --video a.mp4 --tracking-id <預覽工作ID>
```

兩個指令都先建立草稿，需各自排入佇列。預覽不執行 H3，黃色方框表示追蹤範圍，紅色區域表示修復遮罩。完成後可下載黑白 `mask.mp4`。沿用同一機器的工作 ID（非批次 ID）時，若影片、參考圖、畫面尺寸及追蹤設定相符且快取完整，會沿用裁切與遮罩，否則重新追蹤。無可靠遮罩的影格保留原畫面，全片找不到目標會停止。

預設依參考圖比對人臉。無參考圖請指定 `--face-target center` 或 `--face-target largest`。預設 24 fps、原尺寸、保留原音訊，局部約 1 MP，裁切為臉部的 2 倍。只修小臉可用 `--max-face-px 320`，在輸出畫面中臉高 240 至 320 px 逐漸降低合成比例，達 320 px 保留原臉。預設 200 px，0 不限。可用 `--crop-mp`、`--crop-scale`、`--blend-px`、`--mask-prompt`、`--no-split-scenes` 調整。用 `--options-file` 設定 `{"steps":8,"denoise":0.4,"sam3_threshold":0.5}`。Beta 排程會把重繪強度換算為起始噪聲，因此 log 中的 denoise 數字不同。

機器需設定 ComfyUI 根目錄與外部 Python，具備 OpenCV、NumPy、InsightFace、ONNX Runtime、SAM3.1 及 `models/insightface/models/antelopev2/scrfd_10g_bnkps.onnx`，參考匹配另需同目錄的 `glintr100.onnx`。修復需 H3 及 FP16 Video VAE，或選用 `--face-vae machine`。預設啟用 `--vosr2`，未安裝時可加 `--no-vosr2` 關閉。啟用時需 ComfyUI-VOSR2 節點與 `models/vosr2/VOSR2` 權重。外部節點與人臉模型需另行安裝。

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

## VRAM 預算與逐項佇列操作（0.6）

草稿確認頁有「VRAM 上限（GB）」欄位。留空代表不指定上限，由 Tela 自動管理。
可套用到待執行項目，或直接送入排程並自動保存輸入值；逐項 prompt 編輯器也能設定不同上限。
Upscale 有資源編輯入口；VLM、維護與 RefMod 烘焙不顯示不支援的欄位。
執行中的工作保持派送時的設定。

這是 Tela 生成引擎的預算，不是整個程序的 GPU 記憶體硬限制；
FaceFix 的 SAM3 前處理有自己的記憶體使用量。

```powershell
tela-hub batches resources BATCH_ID --vram-gb 16
tela-hub batches resources BATCH_ID --unlimited-vram
tela-hub jobs edit JOB_ID --revision 1 --vram-gb 12.5
tela-hub jobs edit JOB_ID --revision 2 --unlimited-vram
tela-hub jobs skip JOB_ID --revision 3
tela-hub jobs cancel RUNNING_JOB_ID --revision 1
```

`batches.resources` 只修改尚未派送、未跳過的工作。`jobs.edit` 接受 `vram_gb`：
正數代表上限，null 代表自動管理，省略則保留目前設定。`batches.plan` 也接受相同的頂層欄位。
`catalog.tasks[KIND].vram_budget_supported` 表示該工作是否適用。

派送前可按「跳過此項」，執行中可按「中斷此項」，都保留紀錄並讓其他項目繼續排程。
跳過的項目為 `status: cancelled` 加上 `skipped: 1`；「恢復此項」／`jobs retry`
可恢復尚未派送項目，不會呼叫 renderer。剩餘項目成功時整組仍可完成；全部跳過則整組為已中斷。
中斷已派送項目時，已提交的部分成品仍保留供查看。

## 使用素材庫以外的檔案

檔案不必預先存在素材庫。0.7 版可使用下方的旗標或 `files` 物件直接傳入路徑；
若要明確管理素材紀錄，仍可沿用 `assets import` 的兩步流程。
匯入會建立去重的受管理副本，因此之後移動原始檔不會破壞已固定的工作。
派送到 SSH 機器時，Hub 上傳的是這些副本。

```powershell
$telaPicture = tela-hub assets import 'D:\incoming\person.png' --category ref_pics | ConvertFrom-Json
$telaVideo = tela-hub assets import 'D:\incoming\motion.mp4' --category ref_vids | ConvertFrom-Json
@{
  kind = 'motion'
  machine = 'local'
  images = @($telaPicture.id)
  sources = @($telaVideo.id)
  prompt = 'Animate the reference person following the source video pose and timing.'
  vram_gb = $null
} | ConvertTo-Json -Depth 10 | Set-Content -Encoding UTF8 .\external-plan.json
tela-hub batches plan --file .\external-plan.json
```

要使用 GB10，將 `local` 換成查詢得到的 SSH 機器 ID。讀取回傳批次／逐項設定後，再送入排程。
匯入會讀取角色／場景描述 sidecar，也可如上提供明確 prompt。
`lip` 的音訊匯入分類是 `ref_voice`，ID 放在 `sources`；原生 Talking Head 則使用 `voices`。

`images`／`sources`／`voices` 陣列仍放素材 ID；外部路徑請放 CLI 旗標或 `files`。
只存在 GPU 機器的檔案，需先讓 Hub 主機能讀取；HTTP URL 不會自動下載。
使用自訂資料目錄／連接埠時，每個命令都需加上相同的 `--data`／`--port`。
AI agent 流程請見 [SKILL.md（英文）](SKILL.md)。


## 直接傳入外部路徑（0.7）

不必先執行匯入指令或查素材 ID：

```powershell
tela-hub batches plan --kind motion --machine gb10 --image "D:\incoming\person.png" --video "D:\incoming\motion.mp4" --prompt "Follow the source pose and timing." --vram-gb 16
tela-hub batches plan --kind lip --machine local --image "D:\incoming\speaker.png" --audio "D:\incoming\long speech.wav" --prompt "Speak in sync with the supplied audio."
tela-hub batches plan --kind talking_video --machine local --image "D:\incoming\speaker.png" --audio "D:\incoming\speech.wav" --audio-mode selected --seconds 10 --prompt "One speaker facing the camera."
tela-hub batches plan --kind keyframe_video --machine local --first-frame "D:\incoming\start.png" --last-frame "D:\incoming\end.png" --seconds 5
```

預設會自動匯入並回傳**草稿**；加上 `--enqueue` 可在同一次呼叫提交排程。
若草稿建立後提交失敗，JSON 錯誤會包含 `batch_id` 與 `phase: "enqueue"`；
請檢查該批次，不要重跑規劃而建立重複工作。

| 旗標 | 自動匯入位置 |
|---|---|
| `--image PATH` | Swap／角色 VLM 使用 ref_char，其餘使用 ref_pics |
| `--video PATH` | 影片來源，或 Inpainting 的 Canvas |
| `--audio PATH` | Lip Sync 的說話來源，其餘適用模式的聲音參考 |
| `--first-frame PATH`、`--last-frame PATH` | FL2VA／pi-H3 首尾幀 |
| `--canvas PATH`、`--mask PATH` | Inpainting 可重複指定原始圖片或影片，手動遮罩共用一份 |

圖片、影片、音訊及首尾幀旗標可重複，仍依原本規則展開排列組合。
各工作接受哪些素材，由工作目錄定義決定。`--audio-mode selected` 保留原音軌，
`generate` 則把聲音作為生成條件。Motion／Swap 需要圖片描述、sidecar，或明確的
`--prompt`／`--prompt-file`；VLM 提示詞工作也接受圖片路徑。

可依工作使用 `--name`、`--seed`、`--megapixels`、`--aspect-ratio`、`--seconds`、
`--chunk-seconds`、`--overlap-seconds`、`--vram-gb`／`--unlimited-vram` 與
`--options-file OPTIONS.json`。旗標覆寫 `--file` 中的對應值，額外檔案旗標則附加到原檔案清單。
options 檔是原生選項物件，不是完整 plan。

共用的 `batches.plan` API 也接受 `files`：

```json
{
  "kind": "talking_video",
  "machine": "local",
  "seconds": 10,
  "files": {
    "images": ["./speaker.png", "./second speaker.png"],
    "audio": ["./speech.wav"]
  },
  "options": {"audio": "selected"}
}
```

```powershell
tela-hub batches plan --file .\incoming\plan.json --enqueue
tela-hub call batches.plan --file .\incoming\plan.json
```

CLI 旗標路徑以目前目錄解析。JSON 檔的 `files` 相對路徑以該 JSON 所在目錄解析，
通用 `call` 亦同；行內 JSON／stdin 則以目前目錄解析。
直接 HTTP／API 呼叫必須提供 **Hub 主機**上的絕對路徑。
各 `files` 欄位可為單一路徑或清單；Inpainting 可指定多個 `canvas`，手動 `mask` 限一份。
合法欄位為 `images`、`videos`、`audio`、`first_frames`、`last_frames`、`canvas`、`mask`。
可與既有 ID 陣列混用，原有 ID 會排在新匯入參考之前。

匯入前會先檢查所有路徑與素材角色。之後若媒體解碼或工作驗證失敗，成功匯入的去重素材可保留供重用，
但不會建立批次或派送工作。匯入不覆寫既有人工描述，固定工作使用受管理副本，SSH 派送也上傳這些副本。
AI agent 可讀取 `capabilities.external_files` 取得這份契約。

## 一次規劃、起始姿勢一致與提示詞強化

```powershell
tela-hub batches plan --kind motion --machine local --image person.png --video guide.mp4 --align-pose --pose-method ideogram --enhance --enqueue
tela-hub batches plan --kind image --machine local --prompt "霧中的港口" --enhance --brief-file style.txt
tela-hub batches plan --file plan.json --enhance --enhance-machine local --route auto
```

- `--align-pose` 只適用於 Motion Control。先生成一張對齊影片起始姿勢的圖片，方法可選 `ideogram`（預設）、`outline`、`controlnet`、`h3`，可加 `--pose-hint`。預設的 `--pose-priority` 僅加入文字指示，`--no-pose-priority` 可關閉。用 `--performer` 指定內建提示詞中的表演者。
- 所有 `catalog.tasks[KIND].story_routes` 非空的任務支援 `--enhance`，可搭配 `--route`、`--brief` 或 `--brief-file`。強化需要已設定的 VLM。Character Designer 只強化外觀補充，保留版面。放大、烘焙、素材辨識及維護沒有可強化的生成提示詞。
- 前置工作會立即排隊。兩者併用時，對齊成功後才強化。加上 `--enqueue` 才會在全部成功套用且版本未變更時自動排入渲染。回傳的 `id` 是原草稿，`preparation.batch_id` 是第一組前置工作。用 `batches get 原草稿ID` 追蹤。失敗若有 `batch_id`，先查原草稿，避免重送。
- `batches plan --file` 也接受頂層布林值 `align_pose`、`enhance`，以及 `pose_method`、`pose_hint`、`enhance_machine`、`route`、`brief`。自動渲染仍需命令列的 `--enqueue`。直接使用 HTTP 或 `call` 時，依序呼叫 `batches.plan` 和 `batches.align_pose`（可帶 `enhance: true`）或 `batches.enhance`。

## Long Video 逐窗提示詞

原生 `native_long_video` 可用 `tela-hub batches plan --kind native_long_video --machine local --seconds 20 --prompt-file story.txt --enhance`。把完整故事放進 `story.txt`，強化時會按各窗新增的時間分配動作與對白，再逐窗寫提示詞。可用 `<d>[Chinese]逐字台詞</d>` 鎖定原文。先查看草稿各項的 `window_plan`，其中 `frames` 是扣除重疊後的各段幀數，`shared: true` 表示仍在共用提示詞。加上 `--enqueue` 會在全批強化套用成功後排程。

若只給一段且未強化就送出，所有視窗將重播同一份指示，適合固定場景。想精確安排劇情，也可直接編寫下列 10 秒的 `timeline.txt`。

```text
固定中景，穿藍外套的女子在木桌左側，窗光從右邊照進來。
[Chunk 1]
她用右手把鑰匙放在桌上，鬆開手指，鑰匙輕響一聲。
[Chunk 2]
鑰匙已在桌上。她收回右手，抬頭望向門口。
```

每窗都會帶入標題前的共用文字。從 1 連續編號，台詞與一次性聲音只寫在所屬段落。草稿會轉為 Tela 的 `||` 格式。手寫多段時依照劇本段數分配，若無法容納則保留原文並回報錯誤。

在支援提示詞的工作流，`batches.plan` 可用 `prompts` 字串陣列取代 `prompt`，每則依序共用素材並展開為同一批草稿。原生 Long Video 可再傳 `prompt_seconds`，每則一個秒數，依序續接成一部影片。此時省略總秒數、幀數、目標段數與手動視窗大小。

單篇故事可加 `--target-segments 5`（JSON 用 `target_segments`）要求約五段。留空時以每段約五秒為起點，按片長、解析度、參考素材與目標機器的顯存預算，選擇較平均的視窗與重疊。檢查 `jobs[].window_plan` 的 `count`、`frames`、`window_frames`、`window_overlap` 與 `adjusted`。強化採用實際時間與段數。顯存是估值，未取得機器容量時使用指定預算或 12 GiB。可用 `machines check ID` 重新偵測。

手動設定 `options.window_frames` 或 `options.window_overlap` 會停用自動規劃，不可同時指定目標段數。原生 Long Video 預設使用 `window_blend: auto`。舊版 API `stories.start` 可用 `continuous: true` 讓同一幕使用固定重疊的 `pin` 模式。

## 草稿提示詞強化

```powershell
tela-hub catalog
tela-hub batches enhance DRAFT_ID --route auto --machine local --brief-file story.txt
tela-hub batches get DRAFT_ID
```

預設自動將成功的提示詞寫回未變更的草稿。等強化完成後，逐項檢查 `enhancement.applied` 及 `config` 再送入生成排程。若需手動確認，在 `batches enhance` 加上 `--review-only`（API `auto_apply: false`），審閱後再執行 `batches apply-enhancements DRAFT_ID --job JOB_ID`。

全程使用原草稿 ID。若 motion、swap 或 lip 的圖片尚無描述，預設先套用通用文字，素材庫的描述維持空白。`batches enhance` 會另外回傳一組已排程的 VLM 工作。兩個指令皆可重複指定 `--job` 限定逐項任務，省略則處理全部符合條件的項目。可用 `--brief` 或 UTF-8 `--brief-file` 補充故事。未指定 VLM 機器時沿用原草稿機器。依 `catalog.tasks[KIND].story_routes` 選擇路線，例如參考影片可選 `drama15`、`comedy18`、`pov20` 或 `scene`。

API 為 `batches.enhance` 與 `batches.apply_enhancements`，接受 `id` 與可選的 `ids`（草稿逐項 ID 陣列）。前者也接受 `machine`、`route`、`brief`。從原草稿的 `jobs[].enhancement` 取得工作狀態、強化批次、是否過期與 `result` 中的素材觀察、故事及各鏡提示詞。部分失敗時只選成功項目套用。整次套用會一起成功或一起回復，保留 seed、分鏡與資源設定。預設需另外送入生成排程。

整批強化可使用 `tela-hub batches enhance DRAFT_ID --auto-enqueue` 或 API 的 `auto_enqueue: true`。需啟用自動套用，且涵蓋整批可用草稿。所有強化結果成功套用且仍符合版本才會排隊。

## 批次校正與 LoRA

從 batches.get 取得 Motion 草稿的批次 ID 及各項 revision。以 batches.align_pose 提交下列 JSON，revisions 僅填這次要處理的項目。預設僅校正。enhance 和 auto_enqueue 預設為 false，兩者都為 true 時會先校正，再強化並自動套用，最後只將指定項目送入佇列。

```json
{"id":"BATCH_ID","revisions":{"JOB_ID":1},"method":"ideogram","enhance":true,"route":"auto","auto_enqueue":true}
```

method 可選 ideogram（骨架）、outline（輪廓）、controlnet（實驗）或 h3。hint 是共用姿勢補充。machines.loras 接受機器 id，回傳名稱、路徑與檔案內的架構資訊。支援的工作可用 options.lora 字串陣列，例如 `["example.safetensors:0.6:fold"]`。

## Agent 讀取及新增素材

`capabilities.asset_categories` 列出每個分類支援的副檔名。角色使用 `ref_char`，場景與人物使用 `ref_pics`，動作影片使用 `ref_vids`，語音使用 `ref_voice`，遮罩使用 `ref_masks`，RefMod 使用 `ref_mods`。

~~~text
tela-hub assets list --category ref_pics --search portrait --limit 20
tela-hub assets read ASSET_ID --output review.png
tela-hub assets add portrait.png --category ref_pics --description-file portrait.txt --scene "Window light"
tela-hub assets usage ASSET_ID
tela-hub batches plan --kind image_edit --machine local --image-id PRIMARY_ID --secondary-id STYLE_ID --prompt-file edit.txt
~~~

`assets list --search` 可搜尋檔名、ID、描述、場景、標籤及收藏集。`assets read` 回傳描述、標籤、雜湊與相對於本機 Hub 的 `media_path`。加上 `--output` 會複製原始檔並驗證 SHA-256，目標檔案已存在時會拒絕覆寫。

`assets add` 與 `assets import` 都使用 `assets.import`。可指定 `--description`、`--scene` 或對應的 `--description-file`、`--scene-file`。同分類重複匯入會沿用 ID 與舊描述。修改既有描述請先讀取最新 revision 再執行 `assets edit`。既有影片與 Lip 音訊用 `--source-id`，語音參考用 `--voice-id`。將生成結果加入素材庫可用 `jobs import-result`。

## 新工作與姿勢校正指令

~~~text
tela-hub machines loras local
tela-hub machines h3-models local
tela-hub machines profile-models local
tela-hub batches plan --machine local --kind ideogram --prompt "A red cup on a glass table" --enhance --route magic
tela-hub batches plan --machine local --kind ideogram_edit --image base.png --secondary-image style.png --prompt "Restyle the first image using the second image" --enhance --route magic
tela-hub models check --machine local
tela-hub batches plan --machine local --kind ideogram_edit --image base.png --secondary-image style.png --image-count 2 --prompt-file edit.txt
tela-hub batches plan --machine local --kind controlnet --control-image guide.png --image person.png --control-strength 0.8 --prompt-file motion.txt
tela-hub batches plan --machine local --kind extend --video start.mp4 --anchor-frames 39 --seconds 8 --prompt-file continuation.txt
tela-hub batches plan --machine local --kind upscale --video clip.mp4 --upscaler seedvr2-7b:x2
tela-hub batches align-pose BATCH_ID --job JOB_ID:3 --method outline --enhance
tela-hub jobs pose-image JOB_ID --revision 5 --choice original
tela-hub jobs regenerate COMPLETED_JOB_ID
~~~

FaceFix 預設沿用每部原影片的尺寸與比例。可分別指定 --megapixels 和 --aspect-ratio，調整像素上限與長寬比。

SeedVR2 3B 和 7B Sharp 可用 1× 或小數倍率，例如 `--upscaler seedvr2-7b:x1.6`。長影片自動分段運算，裁掉重疊影格後接回原音軌。RelayVSR 請用 `relayvsr:x2` 或 `relayvsr-x4` 搭配相應模型。

`catalog` 提供 `pose_methods`、`lora_modes`、`upscalers` 和 `spectral_modes`。一般 `image` 可重複指定 `--image` 逐張生成，`image_edit` 和 `ideogram_edit` 使用一張主圖與依序指定的次要參考。JSON 路徑欄位為 `files.secondary_images` 和 `files.control_image`。ControlNet 引導圖與引導影片擇一。Dub 與 Extend 都用 `--video`。

姿勢校正立即排入輔助工作，可用 `--all`、`--failed` 或重複 `--job ID:REVISION`。單筆也可使用 `jobs align-pose ID --revision REV`。只有明確要求全自動時才加上 `--auto-enqueue`。從原草稿的 `pose_alignment` 檢查個別狀態與骨架失敗原因。退回原圖後，使用新 revision 與 `--choice aligned` 可重新套用。切換會停止該次待執行的自動流程。重新生成預設建立可編輯草稿。

`machines set-comfy-root MACHINE --path DIRECTORY` 設定執行機器上的 ComfyUI 根目錄，`--clear` 清除。機器需閒置。新計畫優先查 Tela，再唯讀共用 ComfyUI。檢查模型的 `status` 和 `location`，只對需下載的項目用 `models check --machine MACHINE --model ID` 建立子集預覽，再用 `maintenance enqueue PREVIEW_ID`。LoRA 使用執行機器上的路徑，例如 `--lora "PATH:0.6:fold"`。

### 京都範例與關閉 Hub

從完整的 GitHub 專案啟動後，用以下 PowerShell 命令建立可編輯草稿。這會匯入範例人物、運鏡和語音，保留已匯入的描述。模型安裝請見[範例說明](samples/README.md)。

```powershell
tela-hub call batches.kyoto '{"machine":"local"}'
```

`assets list` 的 `usage_count` 和 `assets usage ID` 計算仍有有效成品的工作，同一工作重複引用只計一次。刪除的任務、缺檔和已移除的成品不計入。

僅在使用者明確要求關機時執行 `tela-hub call hub.shutdown '{"confirm":true}'`。Hub 立即停止派單，取消排隊工作並要求每台機器停止執行中的工作。草稿、紀錄和已完成檔案保留。若 45 秒內仍無法確認停止，紀錄保留「中斷中」，下次啟動繼續確認。舊版 ComfyUI 若不支援按工作 ID 中斷，會等待該工作完成。可用 `tela-hub status` 查詢離線狀態，其他一般命令會自動啟動 Hub。

### 選配 VLM 派單

新安裝預設停用。依[設定說明](MAINTENANCE.zh-TW.md#vlm)配置並啟用 `vlm_enabled`，儲存設定、安裝或更新 Tela、安裝模型後會自動檢查。需要手動重試時執行 `tela-hub machines check ID`。一般派單看 `ok`，強化與圖片描述另看 `vlm_ready`。若未就緒請使用手寫或組合提示詞，停用姿勢校正後自動強化及故事自動優化。可選擇其他已就緒機器執行強化。

### Ideogram 4.6 Magic Prompt

使用 `--enhance --route magic` 產生結構化 JSON，僅支援 `ideogram`、`ideogram_edit`。執行 `machines check ID` 確認強化機器的 `magic_ready`。可用 `--enhance-machine ID` 指定其他機器。詳見[安裝與操作](STUDIO.zh-TW.md#ideogram-46-magic-prompt)。
