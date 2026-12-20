[English](MAINTENANCE.md) | **[繁體中文](MAINTENANCE.zh-TW.md)**

# 安裝、更新與遠端儲存

UI 流程請見[使用說明](USER_GUIDE.zh-TW.md)，完整命令範例請見 [CLI 指南](CLI.zh-TW.md)。

## 程式維護

「機器設定」提供「安裝 Tela」、「更新 Tela」、「檢查與安裝模型」與「更新 Tela Hub」。
檢查確切版本或模型清單後，確認即可直接加入機器佇列，不會建立草稿或顯示提示詞編輯器。
維護會在目前整組工作完成後執行，並保存完整 log。

CLI 使用相同流程：

```sh
tela-hub call maintenance.prepare '{"kind":"install_tela","machine":"local","options":{"version":"latest","cuda":"cu128"}}'
tela-hub call maintenance.prepare '{"kind":"update_tela","machine":"gb10","options":{"version":"v0.5.19"}}'
tela-hub call models.check '{"machine":"local"}'
tela-hub call maintenance.prepare '{"kind":"update_hub","machine":"local"}'

# 檢查回傳的版本／清單後，使用該 id：
tela-hub call maintenance.enqueue '{"id":"INSPECTION_ID"}'
```

檢查會固定 release／commit、模型 revision 與校驗值，12 小時後失效；
若機器設定有變更，也必須重新檢查。同一份檢查結果確認兩次，仍回傳同一個已排程批次。

Tela 安裝在 `<machine.engine_home>/releases/<version>/<platform-variant>`，既有執行檔保留。
版本／安裝檢查成功後，新建立的工作改用新執行檔；已排隊／已派送工作仍使用記錄的版本。
安裝失敗不改變機器 profile。Windows／Linux x86_64 使用官方壓縮套件；
ARM64／GB10 使用 CMake／Ninja 與已安裝的 CUDA toolkit，從官方 release 原始碼建置。
ARM64 原始碼 commit 會與檢查過的 tag 比對。不同 CUDA 套件有獨立安裝識別，
巢狀執行檔路徑會保存供可靠重試，啟用紀錄則以不可分割的檔案寫入保存。

## 模型

安裝模型時先重用 Tela 模型目錄中的既有權重，再到該機器的 ComfyUI models 搜尋相同檔名。
已有權重會複製；缺少的專用權重則從固定官方 Hugging Face revision 下載並驗證 SHA-256。
大型檔案串流寫入可續傳的 `.partial`，驗證成功後才發布正式檔案。
每檔案的鎖定可避免同時寫入，已有衝突檔案會保留。

通用安裝目錄包含 H3 Image、FL2VA、Ref2VA 基底、Viggle Swap／Edit、
pi-H3 DWD／AnyFlow adapter、RelayVSR／SeedVR2 及其 VAE。
通用候選權重可能依 GPU 能力選擇，與機器的實際生成策略分開。
本專案已設定的本機與 GB10 透過 `model_policy`，把標準 H3 工作固定為 Sulphur INT8，
Video VAE 編解碼共用 INT8 權重；沒有 NVFP4 主模型回退，也不額外疊加 LightX2V。
Viggle 保留專用架構，pi-H3 與 AnyFlow 保留必要 adapter。
自訂 Heretic text encoder 需在本機可取得，不會替換成其他 encoder。
詳見[模型設定](FEATURES.zh-TW.md)。

檢查視窗會顯示已安裝／可複製／需下載狀態、所需與可用空間，可選擇子集。
CLI 的 `models.check` 接受 `models` ID 陣列。成功安裝後更新未來工作的 profiles，
已固定的工作保留原設定。檢查階段驗證檔頭與大小；安裝階段驗證 hash，
或在檔案大小與修改時間仍相符時重用既有驗證紀錄。
Hub 不載入 GPU／模型套件，複製、下載與模型工作都在外部 worker 執行。

原始碼安裝的 Hub 更新要求 checkout 沒有未提交變更，並能 fast-forward 到 `origin/main`。
合併前先編譯檢查新 Python 檔，不會 hard reset 或丟棄修改。
wheel 安裝可從 GitHub 套件更新。成功後只重啟 Hub 網頁／調度器程序，獨立 worker 繼續執行。
重大升級前請備份 SQLite 資料庫；Hub 不會自動降級資料庫 schema。

## 結果存放位置

目標機器上：

```text
<machine.root>/.hub/
  jobs/<job-id>/
    output.mp4 / output.png / output.wav / output.safetensors
    comparison.mp4              # 需要影片來源比較時
    output.work/                # 分段生成中間檔
    status.json, config.json
    run.log, runner.log
  blobs/                        # 共用的內容定址輸入快取
  bin/<bundle-hash>/            # 固定版本的 worker 程式
```

Hub 下載並校驗最終輸出，直接放在 `<hub_data>/results/`：
`<job-id>.mp4`、`<job-id>_compare.mp4`、`<job-id>.png`、`<job-id>.wav` 或
`<job-id>.safetensors`。舊的逐工作結果資料夾會自動遷移；若內容不同，會保留兩份並回報衝突。
原邏輯媒體 URL 與 CLI `jobs results <id>` 仍相容。完整 log 位於
`<hub_data>/logs/<job-id>.log`；VLM 結果以 revision 寫入 SQLite。

中斷執行中的整組工作，會將它保留在最近結果並顯示「已中斷」。
即使製作比較影片時被中斷，已完成配對與已提交的主影片仍可查看。
中斷不會自動清掉供明確重試使用的中間檔。

「清除已完成」／`tela-hub batches clear-completed` 只清理成功的整組工作。
失敗／已中斷工作可用個別的「清除紀錄」（`batches delete <id>`），清除後也無法續跑。
清理會先驗證本機成品、確認遠端程序全部結束，再移除該組的 log 與工作目錄；
平放的最終輸出仍會保留。清理紀錄可跨重啟保存，機器離線或成品衝突時，
該筆紀錄仍可見並顯示等待重試狀態。共用 blobs、模型與 bundles 不會清除。
清理不會啟動生成，也不允許已清除工作再重試。

UI 顯示「已完成」且本機檔案已存在後，可刪除該筆已完成工作的遠端副本，
不影響本機播放，但會失去遠端分段續跑／復原資料。
不要刪除執行中／排隊中的工作目錄、共用 blobs 或使用中的 bundles。
只刪遠端不會刪本機；刪本機副本是另一個動作。

若收集時遠端狀態消失，Hub 會驗證已回收副本或回報缺少成品，不會靜默重做已知完成的工作。
活躍遠端工作消失會被回報為失敗，需要明確復原／重試。
即使清理媒體快取，也請保留資料庫。

## 遷移舊的未完成工作

舊 renderer 的工作識別含絕對路徑，實際搬移後只靠 junction 無法維持。
一次性遷移必須備份並驗證每個受影響的 manifest 與輸入，不可改動 seed、prompt 或影格排程。

對於已遷移的舊 `.work` 目錄，請使用已記錄工作的入口，不要建立新的排列組合 batch ID：

```sh
python tools/resume_legacy.py path/to/job.work --dry-run
python tools/resume_legacy.py path/to/job.work
```

此流程驗證指紋、原生版本與確切影格計畫，再使用原 renderer 及共用 GPU 鎖執行，
不會放寬 hash 檢查。

## VLM

手寫與素材組合可跳過整節。VLM 用於圖片描述與提示詞強化，和 Tela 的影片生成文字編碼器分開安裝。它在選定機器的 Python 子程序執行，不會啟動常駐伺服器。

1. 在執行機器選用獨立 Python 環境或沿用 ComfyUI Python。使用該環境的 `python -m pip install Pillow psutil` 安裝相依套件。依 [JamePeng 版 llama-cpp-python 發行頁](https://github.com/JamePeng/llama-cpp-python/releases) 安裝支援該機器 CUDA 的版本。此機測試版本為 0.3.46，須提供 Qwen35ChatHandler、reasoning_budget、reasoning_start_in_prompt 和 GPU offload。請勿覆蓋已可用的套件。
2. 從[固定版本模型頁面](https://huggingface.co/llmfan46/Qwen3.8-27B-Uncensored-Heretic-Native-MTP-Preserved-GGUF/tree/e27227bf3855c461e939f1bfa4a5ff422048152e)下載下列兩個檔案，合計約 23.7 GB，放入執行機器的 `<ComfyUI 位置>/models/LLM/Qwen3.8/`。沒有安裝 ComfyUI 也可自行建立同樣的資料夾結構。

   - `Qwen3.8-27B-Ultra-Uncensored-Heretic-Native-MTP-Preserved-Q6_K.gguf`
   - `Qwen3.8-27B-Ultra-Uncensored-Heretic-Native-MTP-Preserved-mmproj-BF16.gguf`

3. 在「機器設定 → 編輯設定」勾選啟用 VLM，填入 VLM Python 執行檔與 ComfyUI 根目錄（不含 models），儲存後按「檢查 Tela／VLM」。變更路徑或升級後請重新檢查。兩檔大小、GGUF 標頭、Python 匯入與 FFmpeg 檢查通過後才開放強化。執行時另需 GPU 0 可用 26 GiB 顯存，GB10 需可用 28 GiB 共用記憶體。
4. 若不使用，取消勾選並儲存。缺少 VLM 不會讓 Tela 的檢查失敗。CLI 用 `machines check ID` 確認 `vlm_ready`。遠端機器必須自行備妥上述檔案與環境。

3D 分鏡影片作為運鏡或動作參考時，請在 Multi-Reference 原稿或強化指引註明「3D 預演」或「灰模」，分別指定人物圖、動作影片、音色與目標場景。每句對白使用獨立 `<d>…</d>`。一般多圖參考不需要加此標記。

Windows 請在發行頁選符合 Python、Windows x64 與 CUDA 的 wheel，Linux ARM64 需選相符架構或依專案說明編譯。以下命令使用你選定環境的 Python，最後一行請替換為下載檔的實際路徑。不要用 pip 預設的同名套件覆蓋此版本。

```sh
python -m pip install Pillow psutil
python -m pip install "/path/to/downloaded/llama_cpp_python.whl"
```
