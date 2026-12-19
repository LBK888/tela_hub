# Tela v0.5.25 與 Tela Hub 功能對照

比對基準為 [官方 v0.5.25](https://github.com/sfumato-ai/tela/releases/tag/v0.5.25)（864dd152）、[官方 CLI](https://github.com/sfumato-ai/tela/blob/v0.5.25/docs/cli.md)、[模型與範例](https://github.com/sfumato-ai/tela/blob/v0.5.25/README.md) 及 Hub 的 catalog.py、native_job.py、model_catalog.py 和建立任務頁。下列「缺少」表示 Hub 未提供完整設定與執行路徑，部分功能仍可直接用外部 CLI 或自訂 preset。此表涵蓋目前差異，並非每項都在 v0.5.25 才加入。

## 新增的工作與剩餘差異

| 官方能力 | Hub 現況與差異 |
|---|---|
| Ideogram 4.6 dev | 已加入文字生圖、多圖編輯、排版模板、背景鎖定和 INT8 模型套件。BF16 可自行指定相容權重。 |
| ControlNet | 已加入 H3 結構控制、強度與採樣起訖比例。需提供已處理的深度圖、骨架或 Canny 影像。 |
| 配音與續接 | 已加入 Dub 與 Extend。Extend 使用一個開頭片段，尚未提供多段錨點或自訂定位。 |
| FastH3 Omni | 缺少獨立模型配置與自動選擇相容採樣方式的工作。影片模型覆寫也會影響手動選擇。 |
| TaoMate-RefVSR、SelfLift | 原生工作未串接 `--latent-upscaler`、兩階段採樣或生成後直接放大。ComfyUI 的工作流設定與此分開。 |

## 已有部分支援

| 項目 | 差異 |
|---|---|
| 像素放大 | 已有 RelayVSR 2×、4× 與 SeedVR2 3B、7B Sharp 放大。7B 使用 FP16 權重並由引擎即時量化。RelayVSR 4× 需要另備相符的權重及 VAE。 |
| H3 與模型設定 | 圖片工作已獨立使用 H3 Image。影片的共用模型設定仍會覆寫 FL2VA、pi-H3、AnyFlow 等主權重。選單有該模式不保證所選基底與 adapter 相容。 |
| 算力與速度 | 已有 Spectral Tracing（標準與加速）、VRAM、Spark、ref_cache、部分量化與 CUDA Graph。缺少自訂頻譜排程、step-cache、主記憶體上限、溢寫目錄及 Plato Key 小型文字編碼器配置。 |
| 素材與提示詞 | 已有多圖、多影片、分鏡、遮罩與 RefMod。缺少每個參考的時間視窗、前景遮罩、負向提示詞、Dials、組合式 Guidance 與 SLG 控制。 |
| 輸出與工具 | 缺少原生生成中預覽、影片編碼器與 CRF 的通用介面。Hub 目前使用獨立執行程序，未整合官方常駐服務、量化校正及效能測試工具。 |

## 安裝與回復

Windows 目前為 v0.5.25，保留的上一個本機安裝為 v0.5.22。GB10 為 v0.5.19，應依該機器實際版本檢查新旗標支援度。更新後只會清理 Hub 可辨識的舊安裝，保留目前版本、前一版和仍被工作引用的版本。回復時可在機器設定中指定保留版本的執行檔。既有工作保存原始設定。
