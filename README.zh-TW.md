[English](README.md) | **[繁體中文](README.zh-TW.md)**

# Tela Hub

輕量的 HTML 介面與 CLI，可在 Windows 本機或透過 SSH 連接的 Linux／ARM64
機器上，排程執行 Tela 生成工作。使用 Python 3.11 以上、SQLite 與原生
JavaScript；調度器不載入模型，也不需要網頁框架。

![Tela Hub 任務佇列](docs/images/tela-hub-dashboard.png)

介面右上角的 **繁中／English** 可切換語言，瀏覽器會記住選擇。
切換時保留已選素材、設定與尚未送出的提示詞。

## 安裝

```powershell
git clone https://github.com/LBK888/tela_hub.git
cd tela_hub
.\install.bat
.\tela_hub.bat
```

也可執行 `pip install .`，再執行 `tela-hub open`。Linux 請先執行
`./install.sh`，再執行 `.venv/bin/tela-hub open`。
FFmpeg／FFprobe 需另外安裝。在「機器設定」指定 Tela 原生執行檔與模型目錄。
Hub 與 Tela 分開安裝；此套件不包含或上傳模型權重與私人素材。

### 選配的本機提示詞強化

第一次安裝預設關閉 VLM。手寫、組合素材描述、編輯草稿與派單不需要額外模型。需要圖片描述或提示詞強化時，在「機器設定」展開「提示詞強化（選配）」，依[安裝與檢查指南](MAINTENANCE.zh-TW.md#vlm)設定。Hub 直接使用 llama-cpp-python，毋須啟動 ComfyUI、llama-server 或 vLLM 服務。

開啟 <http://127.0.0.1:8765>。關閉瀏覽器不會停止生成。
機器佇列、seed、提示詞與 log 會持續保存，遠端代理也能在 SSH 斷線後繼續執行。

可攜式目錄結構：

```text
workspace/
  tela/                  # 上游 Tela 原始碼與依版本分開的原生執行檔
  tela_hub/              # 本儲存庫
    hub_data/            # 私人資料庫、素材副本與 log；最終輸出平放於 results/
    tela-windows-works/  # 私人舊腳本與參考素材
    my_asset/            # 私人輸入素材
    local_config/        # 私人機器設定與 preset
```

以 wheel 安裝時，預設資料位置為 `%LOCALAPPDATA%/TelaHub` 或
`~/.local/share/tela-hub`；可用 `TELA_HUB_HOME` 或 `--data` 覆寫。

請參閱[使用說明](USER_GUIDE.zh-TW.md)、[功能對照](FEATURES.zh-TW.md)，以及
[安裝、維護與遠端儲存](MAINTENANCE.zh-TW.md)。AI agent 可從
[CLI 指南](CLI.zh-TW.md) 與 `tela-hub capabilities` 取得操作和參數的 JSON 清單。
可將 [SKILL.md（英文）](SKILL.md) 提供給 AI agent 作為操作指引。
所有 UI 操作也能透過 `tela-hub call OP JSON` 與具驗證的本機 API 呼叫。

每種生成工作只顯示適用的素材區與參數。選擇參考素材時可預覽影片或播放音訊。
「機器設定」提供版本確認後的安裝／更新，以及模型檢查／安裝；確認後直接加入佇列。
專用模型可從本機複製，或從固定版本的官方來源下載，與 Hub 套件分開管理。

I2V + Audio 與 Talking Head 會依「圖片 × 聲音」逐組建立工作。
未自訂提示詞時，各項工作會使用自己圖片的描述，並固定各自抽取的隨機 seed
或使用指定的固定 seed。鎖定音訊時，多個已選音檔會分別使用。
Multi-Reference 則將所選素材合併作為同一部影片的參考。

FL2VA 與 pi-H3 的首幀、尾幀各有獨立縮圖選區，支援多選及分別清除。
工作依「首幀 × 尾幀」展開；只選一側時，每張圖片各建立一項工作。
CLI 使用 `options.first_frame_ids`／`options.last_frame_ids`；舊的單張選項
`first_frame_id`／`last_frame_id` 仍受支援。
要批次鎖定音訊，可在 `batches.plan` 提供 `images`、`voices` 陣列，並設定
`options.audio: "selected"`。

## 開發

```sh
python -m unittest discover -s tools -p 'test_*.py'
python -m pip wheel --no-deps . -w dist
```

Hub 遵循本儲存庫的 Apache-2.0 授權。Tela 是另外安裝的上游專案，遵循其自身授權；
本儲存庫不重新散布 Tela 的執行檔、原始碼或模型權重。
隨附的 Inter 字型依其附帶的 OFL 授權提供。


草稿確認頁支援 VRAM 上限（預設自動、不指定上限），逐項列表可跳過或中斷單一項目。CLI 可直接傳入素材庫外的檔案路徑，自動匯入並建立草稿；詳見 [CLI 指南](CLI.zh-TW.md)。

可用內附的人物圖、語音和 Blender 運鏡影片試做 [20 秒京都街景範例](samples/README.md)。
