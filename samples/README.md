# Kyoto FPV • 20 s

在全新安裝的「機器設定」先安裝 Tela，再檢查並安裝下列四個模型。這組預設使用約 51.5 GB 的模型空間。請另行安裝 FFmpeg 和 FFprobe。

Install Tela in Machine settings, then install these four models for the default preset. Allow 51.5 GB for weights, plus space for the engine and output. FFmpeg and FFprobe must be on PATH.

- starter_ref2va — minimax_h3_ref2va_pruned_int8_convrot.safetensors
- starter_text — qwen3vl_32b_minimax_h3_int8_convrot.safetensors
- video_vae_decode — minimax_h3_video_vae_int8_convrot.safetensors
- audio_vae — minimax_h3_audio_vae_fp32.safetensors

選擇 Multi-Reference，依序加入 lady.png（人物）、kyoto_fpv.mp4（運鏡）、lady_voice.wav（音色）。貼上 prompt.txt，設定 20 秒、16:9、生成聲音。也可以從專案根目錄執行下列命令建立可編輯草稿。

Use Multi-Reference with the portrait, camera guide and voice sample, then paste prompt.txt. Choose generated audio. To create an editable draft from the checkout root on Windows, run

```powershell
.\.venv\Scripts\tela-hub.exe batches plan --machine local --kind multi_reference --image samples/my_asset/lady.png --video samples/my_asset/kyoto_fpv.mp4 --audio samples/my_asset/lady_voice.wav --audio-mode generate --seconds 20 --aspect-ratio 16:9 --megapixels 0.3 --prompt-file samples/my_asset/prompt.txt
```
