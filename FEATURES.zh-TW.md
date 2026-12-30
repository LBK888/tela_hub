[English](FEATURES.md) | **[繁體中文](FEATURES.zh-TW.md)**

# 官方生成功能對照

Tela 0.6.1 新增 Latent 長影片（可從故事庫匯入多則提示詞續接）、Latent Decode、片尾鎖定、銜接噪聲與第二階段 Spark 預熱。[操作說明](USER_GUIDE.zh-TW.md)

請參閱 [CLI 指南](CLI.zh-TW.md)取得請求範例與自動化用法；
安裝、更新與檔案儲存請見[維護說明](MAINTENANCE.zh-TW.md)。

工作目錄對照[上游展示頁](https://github.com/sfumato-ai/tela#visual-showcase)的十二個編號章節。
這些章節包含生成模式與可重用的設定，Hub 都提供對應配方。
每種配方使用相同的佇列、固定 seed／提示詞、log 與結果收集機制。

| 編號 | Hub 工作 | 素材／專用權重 |
|---|---|---|
| 1 | Motion control、Character Swap | 角色／場景圖 × 動作影片，使用既有 Ref2VA preset |
| 2 | Multi-Reference | 依順序提供圖片、最多 16 部影片與 16 個聲音參考，合併生成同一個輸出 |
| 3 | Native Long Video | 長度、視窗幀數／重疊、average／pin／warmup 混合，與舊分段工作分開 |
| 4 | H3 Image、I2V + Audio | 靜圖與參考影片套用標準 H3 模型策略；通用安裝也可使用專用 H3-Image 權重 |
| 5 | Talking Head、pi-H3 DWD、Lip Sync | 逐字對白或錄音；pi 需相容基底與 DWD adapter |
| 6 | FL2VA 首尾幀 | 首幀 × 尾幀，使用 Sulphur 策略或相容 FL2VA checkpoint |
| 7 | Reference Cache | `ref_cache: auto/off/dna`，不可與原生視窗生成並用 |
| 8 | Viggle Swap、Viggle Edit | 各自匹配的 swap／edit checkpoint，可選 pins／knots |
| 9 | RefMod Build／Render、Storyboard | 烘焙 `.safetensors` 參考，套用有序 RefMod 或 JSON 分鏡 |
| 10 | Inpainting、FaceFix | Canvas 與灰階遮罩；白色重繪、黑色保留。SAM3.1 可追蹤人臉或關鍵字目標，也可手動提供遮罩 |
| 11 | Flow Samplers | 十種採樣器；提供採樣器列表可用同一組 seed／素材建立比較工作 |
| 12 | AnyFlow 2.0 | 相容基底與 AnyFlow adapter，Euler／CFG1，通常為 4 steps |
| 額外 | Upscale | RelayVSR 或 SeedVR2 及其專用權重，輸出 PNG／MP4 |

另保留兩種 VLM 提示詞工作。生成工作選單在兩種 UI 語言中都有簡短說明。
原生多參考配方把所選素材組成同一組有序參考；Motion／Swap／Lip 展開圖片 × 來源，
I2V + Audio／Talking Head 展開圖片 × 音訊，FL2VA／pi 展開首幀 × 尾幀。

每種工作都宣告適用的控制項與素材角色。靜圖不顯示音訊、長度或分段設定。
FL2VA／pi 使用專用首尾幀選區。Canvas 編輯沿用原始素材的時間軸；
Canvas 與遮罩在原生編輯前使用相同的填滿裁切與補邊，因此改變輸出比例不會使遮罩偏移。
Upscale 可多選圖片與影片，逐檔放大，保留其 FPS／音軌。
素材可先預覽再選取，不會自動播放，也不會預先下載整個音檔。

## 模型設定

在「機器設定 → 檢查與安裝模型」檢查並安裝專用權重。
本專案的標準 H3 影片與單幀生成使用指定的 Sulphur INT8，包括首尾幀條件控制。
Viggle Remake 為不同架構，保留其專用 checkpoint。
已融合的 Sulphur 模型不額外疊加 LightX2V／Turbo Fusion LoRA。

可在每項工作的進階原生選項，或機器的模型 profiles 設定，例如：

```json
{
  "image": {"checkpoint": "Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors", "image_vae": "none"},
  "fl2va": {"checkpoint": "Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors"},
  "pi": {"checkpoint": "Sulphur3_10ErosMax_SingularityV2_TriPRISM_TurboFusion_realism_int8_convrot.safetensors", "dwd_adapter": "pi_h3_1_5_4step_dwd_adapter_int8_convrot.safetensors"},
  "viggle_swap": {"checkpoint": "viggle_remake_swap_pruned_int8_convrot.safetensors"},
  "viggle_edit": {"checkpoint": "viggle_remake_edit_pruned_int8_convrot.safetensors"}
}
```

明確指定的模型路徑可以是目標機器本地路徑。只填檔名時，會搜尋該機器的 Tela models
與 ComfyUI models。缺少權重會列出檔名，不會靜默改用不相關的 checkpoint。
Hub 不會在未另外要求下載的情況下自行下載大型權重。

設定依序合併：工作目錄預設值 → 機器 profile → 明確指定的工作選項。
啟用的機器 `model_policy` 最後固定標準 H3 checkpoint 與兩個 Video VAE 路徑，
本專案為 Sulphur 與編解碼共用的 INT8 VAE，並移除額外 LightX2V／Turbo Fusion adapter。
AnyFlow 與 pi 保留必要的專用 adapter。

合併後的設定在派送前驗證並固定。鎖定音軌只傳送一次；AnyFlow 只載入一個匹配 adapter，
不會又載入 preset 中的副本。不適用的參數會在派送前報錯。
Storyboard 編輯的是逐鏡 prompt／seed，而不是未使用的外層 prompt。

舊 Tela 0.5.4 沒有 AnyFlow 與較新的採樣器；0.5.16 支援 AnyFlow，但沒有 `res_2s`
與新的放大器。Tela 0.5.19 支援目前工作目錄。版本檢查會在派送前拒絕已知不支援的組合。
CLI 能建立工作、權重存在且相容，以及 GPU 實際生成，是分開驗證的事項。

## CLI 範例

```sh
tela-hub call catalog
tela-hub batches plan --file plan.json
```

靜圖的 `plan.json`：

```json
{"kind":"image","machine":"local","images":["IMAGE_ID"],"megapixels":1.2,"aspect_ratio":"9:16","seed":42,"options":{"image_vae":"none"}}
```

局部編輯：

```json
{"kind":"inpaint","machine":"local","prompt":"Redraw the masked region to match the reference, preserving the surrounding scene.","options":{"canvas_id":"VIDEO_ID","mask_id":"MASK_ID","denoise":1,"mask_feather":16}}
```

採樣器比較：

```json
{"kind":"flow_sampler","machine":"local","images":["IMAGE_ID"],"seed":42,"options":{"samplers":["euler","er_sde","dpmpp_2m"]}}
```

分鏡的 `options.shots` 可為陣列或 `{"shots":[...]}`。素材使用 `asset:ID`，
後方可附參考尺寸設定。每鏡需要自己的 prompt，frames／seconds 不可同時指定。
adapter 省略外層 CLI prompt，並為每鏡固定各自的 seed。

原生配方重試時重新執行該原生操作；已提交且校驗通過的輸出可重用，
但原生去噪中途沒有分段 checkpoint。舊分段配方仍保有逐段影格的續跑能力。

驗證包含工作／素材契約、直接維護排程、模型續傳與校驗、安裝後 wheel，
以及 RTX 5090 搭配 Tela 0.5.19 的真實 GPU 輸出。
這不代表各採樣器品質相同，也不代表每台機器都完成效能測試；GB10 活躍工作保留原固定版本。

## 自動臉部遮罩與成品重用

FaceFix 預設 SAM3.1 自動臉部追蹤並保留來源音訊，也可選手動遮罩。
無聲 Canvas 維持無聲，靜圖 Canvas 不顯示音訊設定。
SAM3 worker 在獨立程序匯入目標機器既有的 ComfyUI 核心節點，釋放 GPU 記憶體後才執行 Tela。

已提交的圖片、影片、音訊與 RefMod 都能透過 `jobs.import_result` 命名並複製入素材庫，
封存的成品保持原樣。新工作回應包含 `elapsed_seconds` 與 `elapsed_estimated`，UI 顯示相同欄位。
匯入素材同時支援選檔與拖曳。


草稿確認頁支援 VRAM 上限（預設自動、不指定上限），逐項列表可跳過或中斷單一項目。CLI 可直接傳入素材庫外的檔案路徑，自動匯入並建立草稿；詳見 [CLI 指南](CLI.zh-TW.md)。
