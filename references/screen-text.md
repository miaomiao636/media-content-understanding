# 背景音乐与画面字幕视频

画面烧录文字通过 OCR 获取，语音通过 ASR 获取。无有效转写时自动运行本地 OCR；有歌词或错误语音结果但正文主要位于画面时，使用 `analyze --screen-text`。

默认每秒取一帧，最多 240 帧，长视频等距覆盖全片并记录实际间隔。该上限保障处理有界，不证明字幕完整；快速字幕和动画逐字出现可能被遗漏。必要时使用原媒体和更密集的宿主抽帧补查。无需占用鼠标或前台窗口。

macOS 使用系统 Vision（需 Swift 工具链），其他系统可选安装 Tesseract 和 `chi_sim`、`eng` 语言包。没有后端或识别失败仍保留帧图和失败报告，交由宿主 Agent 复核，不调用付费模型补偿。

产物：`screen-text/screen-text.md`、`screen-text/report.json`、`screen-text/frames/`。相邻重复文字合并时间范围，空白后的再次出现保留。报告记录计划帧数、实际识别数、间隔和失败；`complete_sampling` 仅表示计划采样执行完成，不表示文字准确或完整。

Agent 必须对照全时间范围帧图校订文字、补充画面含义，再根据 OCR 内容重写摘要并引用证据。确认覆盖足够后设置 manifest 的 `content.screen_text_review` 为 `completed`，随后运行 `finalize`。OCR 文件缺失或未复核不能完成；对于完全没有画面文字的作品，应在该文件记录实际视觉检查范围与结果，不能用一张代表图证明全片没有文字。

修改 Markdown 后 `finalize` 会重生成 HTML。最终交付 Markdown、HTML 和画面文字文件，并说明采样限制。

所有 Agent 优先使用 `python3 <skill_dir>/scripts/run_mcu.py ...`，它选择该 Skill 的 `.venv`。环境缺失时在 Skill 目录执行 `uv sync --python 3.12 --extra all`；不要默默换系统 Python。
