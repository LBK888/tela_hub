# Kyoto FPV • 20 s

在全新安裝的「機器設定」先安裝 Tela，再檢查並安裝下列五個模型。這組預設使用約 53.5 GB 的模型空間。請另行安裝 FFmpeg 和 FFprobe。

Install Tela in Machine settings, then install these five models for the default preset. Allow 53.5 GB for weights, plus space for the engine and output. FFmpeg and FFprobe must be on PATH.

- starter_ref2va — minimax_h3_ref2va_pruned_int8_convrot.safetensors
- starter_pika — pika_h3_flex_ref2va_v1_bf16.safetensors
- starter_text — qwen3vl_32b_minimax_h3_int8_convrot.safetensors
- video_vae_decode — minimax_h3_video_vae_int8_convrot.safetensors
- audio_vae — minimax_h3_audio_vae_fp32.safetensors

在模型清單按「只選 京都範例」。安裝完成後，使用下列 CLI 指令匯入三個素材與提示詞，再到任務佇列檢查草稿並排隊。

In the model dialog choose **Select only Kyoto example**. After installation, import the inputs and prompt with the CLI, then review the draft in the queue before submitting it.

```powershell
tela-hub call batches.kyoto '{"machine":"local"}'
```

範例草稿會讀取 my_asset/prompt.txt、lady.png、kyoto_fpv.mp4、lady_voice.wav。全新本機使用 kyoto-pika.txt 的 Pika 六步設定。已設定自訂模型策略或使用遠端機器時，沿用該機器的設定，避免重複套用加速 LoRA。

The stock local example uses a dedicated six-step Pika preset. Remote machines and machines with a custom model policy keep their own settings. To create this draft from the checkout root on Windows, run

```powershell
.\.venv\Scripts\tela-hub.exe call batches.kyoto '{"machine":"local"}'
```

範例固定使用 seed 1727147083，草稿可改。Windows RTX 5090、Tela v0.5.25 實測輸出 704 × 396、481 格、24 fps，含 AAC 音軌。影片是運鏡參考，語音是音色參考。生成的動作與發音會有差異，請先檢查成片。

The editable seed is 1727147083. Tested on Windows with an RTX 5090 and Tela v0.5.25 at 704 × 396, 481 frames, 24 fps with AAC audio. Motion and voice references guide generation. Check gestures and pronunciation before using the result.
