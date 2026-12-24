# video-forge

**跨平台、多语言（中文原生适配）、可插拔 ASR 的 Agent 视频剪辑工具链与 Skill。**

[English README](./README.md) | [安装指南](./INSTALL.md) | [Agent 技能规范 (`SKILL.md`)](./SKILL.md) | [致谢与差异说明 (`NOTICE.md`)](./NOTICE.md)

> **致谢与来源声明：** 本项目深受 [browser-use/video-use](https://github.com/browser-use/video-use)（MIT License）启发并在此理念基础上重构。`video-forge` 保留了其核心的双层感知范式（词级压缩文稿 + 按需胶片/波形图），同时针对 **Windows/macOS/Linux 跨平台兼容**、**中文/CJK 字幕与排版**、**本地与多云可插拔 ASR** 以及 **工程稳定性** 做了全面重构与增强。

---

## 核心特性

- **真正跨平台（Windows / macOS / Linux）**
  - 彻底修复 Windows 下 FFmpeg `subtitles` 滤镜盘符转义（`C:\...` -> `C\:/...`）、`concat` 列表路径以及 `signalstats metadata` 路径问题。
  - 自动探测各平台中英文字体（Windows 微软雅黑 / macOS 苹方 / Linux Noto CJK）。
- **插件化多后端 ASR（统一词级 JSON Schema）**
  - `faster-whisper`：100% 本地离线转写，支持 VAD 与词级时间戳（`uv sync --extra local-asr`）。
  - `openai`：兼容所有 OpenAI Speech-to-Text 接口（**OpenAI**、**Groq**、**硅基流动 SiliconFlow**、本地 Whisper 服务）。
  - `elevenlabs`：保留 ElevenLabs Scribe 支持（说话人分离 + 笑声/掌声等音频事件标记）。
  - `srt`：直接导入已有 `.srt` / `.vtt` 字幕，零费用离线工作流。
- **中文 / 多语言原生字幕引擎**
  - 自动识别中英文：中文采用按字符宽度的自然断句（不再强制 `UPPERCASE` 和英文 2 词切分）；英文保持快节奏 `bold-overlay`。
  - **横竖屏安全区自适应**：竖屏（`9:16`）默认 `MarginV=85`（避开抖音/Shorts/Reels 底部 UI）；横屏（`16:9`）默认 `MarginV=28`。
- **工业级渲染与自检闭环**
  - 自动 HDR (PQ/HLG) -> Rec.709 SDR 色调映射；自动识别手机旋转元数据；统一有理帧率（如 `30000/1001`）。
  - **统一画布防混剪报错**：支持 `--resolution` / EDL `resolution`，混剪 16:9、9:16、4:3 与 4K 素材时自动等比缩放补黑边并归一化 SAR，保证无损 `concat -c copy` 稳定通过。
  - 修复 OBS 多音轨（`--audio-track N`）场景下转写、渲染与字幕匹配不一致的问题；兼容无音轨素材自动补静音轨。
  - **BGM 侧链自动闪避（Auto-Ducking）**：在 `edl.json` 中配置 `music` 即可在人声说话时自动压低背景音乐、首尾淡入淡出，并接入两遍 `-14 LUFS` 响度归一化。
  - **Agent 提效与可视化质检**：内置 `vf init`（一键盘点素材与初始化 `project.md`）、`vf scan`（中英文口头禅与长静音预扫描）、`vf timeline --edl`（全片时间轴总览图），以及 `vf eval`（自动生成切点帧波形图、`eval_report.json` 与暗色主题 **`eval_report.html`** 可视化质检报告）。
- **极简核心依赖**
  - 核心包仅依赖 `numpy`、`pillow`、`requests`（移除原版未实际使用的重依赖 `librosa` 和 `matplotlib`）。

## 快速开始

```powershell
# 1. 克隆并安装
git clone https://github.com/childeluoxuan/video-forge
cd video-forge
uv sync                         # 仅核心 + 云 API / SRT
# uv sync --extra local-asr     # 如需本地离线 faster-whisper
uv tool install -e .            # 全局注册 `video-forge` 与 `vf` 命令

# 2. 检查环境（FFmpeg、字体、ASR 状态）
vf doctor

# 3. 典型工作流
vf transcribe .\raw_videos --provider faster-whisper --language zh
vf pack .\raw_videos\edit
vf timeline --edl .\raw_videos\edit\edl.json
vf render .\raw_videos\edit\edl.json -o .\raw_videos\edit\final.mp4 --build-subtitles
vf eval .\raw_videos\edit\final.mp4 --edl .\raw_videos\edit\edl.json
```

## 字幕与素材匹配

生成字幕时优先使用片段指定的 `audio_track`，其次使用 EDL 全局设置，默认使用第 0 轨。找不到对应转写时会提示并跳过该片段的字幕，后续字幕时间不变。

同目录下的 `clip.mov` 和 `clip.mp4` 分别使用 `clip.mov.json` 和 `clip.mp4.json` 缓存，其他音轨会在 `.json` 前加上 `.trackN`。导入字幕时优先读取 `clip.mov.srt` 和 `clip.mp4.srt`，找不到时才读取共用的 `clip.srt`。曾共用缓存的素材需重新运行 `vf transcribe`。不同目录的文件如果连扩展名也相同，请分别指定 `--edit-dir`。

## 开源协议

MIT License — 详见 [LICENSE](./LICENSE) 与 [NOTICE.md](./NOTICE.md)。
