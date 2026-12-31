# TakeMiner · 废片回收

**别整镜重抽，先把废片里的好几秒挖出来。**

同一个镜头拍了三条，第一条中间失焦，第二条后半段过曝，第三条结尾冻结。把它们一起交给 TakeMiner，沿时间轴检查问题，锁定想保留的表演，再比较连续取用和跨条拼接的效果。

[快速开始](#快速开始) · [命令行](#命令行快速开始) · [分镜与导出](#分镜估算与导出) · [测试](#运行测试) · [更新记录](CHANGELOG.md) · [MIT 许可](LICENSE)

![海边缆车演示的三条素材时间轴，T2 展开后显示连续区间和疑似冻结原因](docs/screenshots/timeline.png)

### English summary

TakeMiner is a local video editing tool for recovering usable moments from multiple takes of the same shot. Inspect time-slice scores, lock or exclude ranges, and compare up to three cuts. Use the Chinese browser interface or the CLI to export MP4, EDL, FCPXML, JSON and CSV. Video processing runs locally without an API key, cloud uploads or telemetry.

**Batch CLI for agents.** Run `takeminer analyze <folder> --json --recursive --target-seconds 6 --output report.json`. The default scan is non-recursive. Each entry in `files` has a path, status, SHA-256 hash when readable and a cache-hit flag. Successful entries add duration, resolution, merged issue ranges, usable seconds and the best cut from that file. Inspect `errors` for failures and `takes` for full timelines. Use `--cache-dir` to move the local cache or `--no-cache` to bypass it. Changing only the target reuses scores.

**SRT alignment.** Pass `--srt path/to/captions.srt` to analyze, assemble or export. Each cue is compared with the scored timeline of every source take. Ratios use actual overlap time. Any overlap with a broken slice flags the cue for review. The JSON report lists skipped blocks and uncovered time separately.

**Reference matching.** Upload one local image in the timeline or run `takeminer analyze <folder> --reference frame.png --json`. Each take reports the first-frame score and best sampled time and score. This visual heuristic uses color, grayscale structure and edges without semantic recognition. Ranking stays unchanged by default. To include similarity in candidate selection, use `takeminer assemble report.json --target 6 --reference-weight 0.35`.

**Reshoot guidance.** The CLI and JSON exports include `reshoot_suggestions`. The app compares takes at the same source time within each shot, flags gaps that overlap subtitles or affect every candidate, and reports any remaining duration shortfall. Copy a Chinese prompt from the Web panel and fill in the scene details. The guidance is heuristic.

## 功能与演示

| 工作步骤 | 可用功能 |
| --- | --- |
| 查找问题 | 读取视频与音轨信息，按时间片标记曝光、模糊、疑似冻结、画面突变、运动及音量异常，给出中文原因 |
| 选择片段 | 查看缩略图与分数，展开连续区间，锁定或排除片段，调整时间片和可用线 |
| 比较拼镜 | 按时长、分数、切点连续性和片段数生成最多三个候选，渲染带音轨的本地预览 |
| 整理分镜 | 导入中英文表头的 CSV 或 JSON，按文件名匹配镜号，也可手动归组 |
| 交付与复核 | 按候选时长估算积分节省，输出 MP4、EDL、FCPXML、JSON 或 CSV |

下图是原创合成样片的 6 秒拼镜结果。方案 A 依次取用 T1 的 2–3 秒、4.5–8 秒和 T2 的 0–1.5 秒。

![海边缆车的 6 秒拼镜演示](docs/demo.gif)

源码包只附 GIF。按下方命令可在本机生成同一示例的短视频 `demo/exports/S01.mp4`、三条测试素材、示例字幕和预埋时段清单。**演示素材有刻意削波的测试音，请先调低音量。**

## 快速开始

在解压后的项目根目录执行命令。以下示例使用 Linux 或 macOS 的 Shell。验证环境为 Linux、Python 3.13.5、FFmpeg 和 ffprobe 7.1.6。

1. 准备 Python 3.11 或更高版本及带有 `venv` 和 pip 的环境。确保系统命令 `ffmpeg`、`ffprobe` 可用。渲染需要 libx264 和 AAC 编码器，生成 WebM 演示还需要 libvpx-vp9。
2. **仅在新解压且没有项目环境时**创建虚拟环境并安装本地包。已有可用的 `.venv` 和命令入口时可直接跳到启动步骤。安装依赖可能需要访问软件包源，也可预先准备本地 wheel。

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -e .
.venv/bin/python -m takeminer --help
ffmpeg -version
ffprobe -version
```

依赖由 [pyproject.toml](pyproject.toml) 声明，包括 NumPy、opencv-python-headless、FastAPI 和 Uvicorn。示例用 Python 3.13 创建环境，可替换为其他满足版本要求的解释器。

3. 启动本地剪辑台。

```bash
./run.sh
```

打开 [http://127.0.0.1:8765](http://127.0.0.1:8765)。可用 `./run.sh 9000` 或 `PORT=9000 ./run.sh` 改端口。按 Ctrl+C 停止。若解压工具没有保留执行权限，使用 `sh run.sh`。启动脚本固定使用项目内的 Python 并监听本机回环地址。

### 在剪辑台中工作

1. 首次打开自动载入海边缆车演示，随后会在同一浏览器恢复上一次项目。点击「导入视频」，多选或拖入一组 MP4、MOV、WebM。单条上限 256 MiB 和 10 分钟，单组上限 12 条、1 GiB。文件复制到项目内的 `.takeminer/<项目编号>/`，重启服务后仍保留。工作组替换不会删除旧目录，请留意长期占用。
2. 绿、黄、红分别表示可用、勉强、崩坏。悬停查看原因，单击定位，按 Shift 再点同一行的另一片可连选。点击缩略图或均分展开连续区间、音轨和检测提示。锁定、排除或清除标记均作用于当前选区。
3. 输入目标秒数并点击「生成方案」。点方案卡可切换真实 MP4 预览，播放时白色指针指示源片位置。默认静音，演示中有故意削波的测试音。首选方案由系统在分析后自动渲染。
4. 「分析设置」允许调整时间片和可用线。改变时间片长度会重建选区，单独调整可用线会保留标记。可用线只改变分类和合并区间，拼镜仍使用原始分数。分析参数相同时复用已保存的报告。

截图均在 Chromium 中截取。受测试环境端口限制，截图时通过本地文件载入原版前端、实际 API 响应快照、缩略图及渲染的 MP4。

## 命令行快速开始

在项目根目录执行以下命令。演示目录中同名样片会被替换。MOV 含刻意削波的测试音，播放前请调低音量。

```bash
.venv/bin/python -m takeminer.demo demo/takes
.venv/bin/takeminer analyze demo/takes --json -o demo/analysis.json
.venv/bin/takeminer assemble demo/analysis.json --target 6 -o demo/plans.json
.venv/bin/takeminer export demo/analysis.json --plans demo/plans.json --candidate 1 --format mp4 -o demo/exports/S01.mp4
```

生成器在 `demo/takes/` 写入 MP4、MOV、WebM、`reference.png`、`coast.srt` 和 `ground-truth.json`。如果没有 console script，可将 `.venv/bin/takeminer` 换为 `.venv/bin/python -m takeminer`。下面的例子锁定 T2 的 0.2–1.1 秒，同时避开 T1 的 6–7 秒。

```bash
.venv/bin/takeminer assemble demo/analysis.json --target 6 --lock T2:0.2:1.1 --exclude T1:6:7 -o demo/constrained.json
```

- `analyze` 接受多个文件或目录。按参数顺序导入，目录内按文件名排序，默认不递归，重复路径去重。编号 T1、T2 等以本次报告为准。MP4、MOV、WebM 已用随附样片验证。
- `--json` 向标准输出写 JSON，`-o 路径` 直接写入 JSON 文件。错误发往标准错误。可以用 `analyze ... --json | .venv/bin/takeminer assemble - --target 6` 串联。
- 区间均为源视频时间，按秒计，含起点、不含终点。锁定区间必须完整保留，排除区间不会被使用，两种参数都可多次指定。锁定和排除重叠、锁定总长超过目标或编号不存在时返回错误。
- `--step 0.25` 调整每片秒数。可将 `{"step":0.5,"blur_variance":45,"usable_score":75,"join_penalty":6}` 保存为 JSON，用 `--config 路径` 覆盖 [默认参数](takeminer/config.py)。命令行的 step 优先。修改评分参数后要重新分析，拼镜参数可以在 assemble 阶段单独覆盖。

### Agent CLI 批量分析

默认只扫描当前层，也可显式写 `--no-recursive`。加 `-r` 或 `--recursive` 时先处理当前目录，再按名称进入子目录，不跟随子目录符号链接。目录筛选扩展名 MP4、MOV、M4V、WebM、MKV、AVI，不区分大小写。

```bash
.venv/bin/takeminer analyze demo/takes --json
.venv/bin/takeminer analyze demo/takes --recursive --target-seconds 4 --cache-dir demo/batch-cache --json --output demo/batch-first.json
.venv/bin/takeminer analyze demo/takes --recursive --target-seconds 6 --cache-dir demo/batch-cache --json --output demo/batch-repeat.json
.venv/bin/takeminer analyze demo/takes --no-cache --json
```

| JSON 字段 | 含义 |
| --- | --- |
| `summary` | total、succeeded、failed、cache_hits 均按路径计数 |
| `files[]` | 每项有绝对路径 path、status、hash 和 cache_hit。无法读取内容时 hash 为 null |
| `files[].duration`、`resolution` | 成功项的时长（秒）及宽高（像素） |
| `files[].problem_intervals` | 按问题标签合并相邻时间片，区间含 start、不含 end。检测降级另见 takes 中的 warnings |
| `files[].usable_seconds` | 达到可用分界的时间片时长总和 |
| `files[].best_candidate` | 单文件最佳方案，含 score、duration、shortfall 和 clips。目标默认 6 秒，可含跳剪和低于可用线的片段 |
| `takes[]` | 成功项的完整评分时间轴，用 id 与 files 对应，可继续交给 assemble 或 export |
| `errors[]`、`warnings[]` | 失败项包含 path 和 error，缓存写入失败等批次提示见 warnings |

每次流式计算文件内容的 SHA-256。默认缓存位于工作目录下的 `.takeminer-cache/`，不保存视频副本。相同内容在不同路径下保留独立记录，批内复用和跨次读取均标记 `cache_hit: true`。缓存区分评分配置、缓存版本、OpenCV 版本和级联可用状态。改变 `--target-seconds` 会重新选段，仍可复用评分。使用 `--no-cache` 时不读写缓存，也不复用批内评分，仍提供哈希。

至少一条成功时退出码为 0，自动化任务应检查 `summary.failed`。找到视频但全部失败时仍输出报告，退出码为 2。只有无效路径、空目录或参数错误时，命令向标准错误报告原因并返回 2。跨文件拼镜请另用 `assemble`，并确认不同路径的重复素材是否应同时参与。

## 首帧与参考图匹配

想让下一条素材接近某个构图，可以从原片挑一帧作参考。每次导入一张 PNG、JPEG 或 WebP，最大 8 MiB、2400 万像素。相似分为 0–100 分，越高表示画面外观越接近。**这是本地启发式比较，不具备语义或人物身份识别能力。** 裁切、横竖比变化和调色都可能影响结果，黑帧也能和全黑参考图高度匹配。

**Web**　载入视频后，在「素材时间轴」点「导入参考图」。本机项目只保存 96×54 的匹配缩略图、文件名和结果。每条 take 都显示首帧分、最佳时间和匹配分。点该条摘要定位时间片，悬停或点选色块可看代表帧时间与分数。勾选「拼镜时参考匹配占 35%」后点「生成方案」。更换或移除参考图会更新分析编号并使旧方案失效，调整时间片后会重新匹配。

**CLI**　演示生成器从已编码的 T1 取 5.25 秒画面写入 `reference.png`。以下命令使用同一份报告，对照默认和加权排序。

```bash
.venv/bin/python -m takeminer.demo demo/takes
.venv/bin/takeminer analyze demo/takes --reference demo/takes/reference.png --json --cache-dir demo/batch-cache -o demo/reference-analysis.json
.venv/bin/takeminer assemble demo/reference-analysis.json --target 0.5 -o demo/reference-plans-0.json
.venv/bin/takeminer assemble demo/reference-analysis.json --target 0.5 --reference-weight 0.35 -o demo/reference-plans-0.35.json
.venv/bin/takeminer export demo/reference-analysis.json --plans demo/reference-plans-0.35.json --format json -o demo/exports/reference.json
```

- **匹配范围**　用颜色直方图交集（50%）、灰度结构（30%）和边缘方向与强度（20%）比较缩略图。每条视频单独比较首帧和每片中间的采样帧，偶数个采样时取靠后的中间帧。最佳时间为这些采样点中最高分首次出现的源时间，精度受采样间隔限制。CLI 命中质量缓存时，仍会为当前参考图重新解码采样，匹配分不写入质量缓存。
- **分析 JSON**　`reference` 记录文件名和方法。`takes[].reference` 与成功的 `files[].reference` 给出 `first_frame_score`、`best_time`（秒）、`best_score` 和从 0 开始的 `best_index`。`timeline[]` 新增 `reference_time` 和 `reference_score`。示例 T1 的首帧为黑帧，首帧 0 分，最佳为 5.25 秒、100 分。
- **加权**　`--reference-weight` 取 0–1，每次命令默认 0，原排序不变。设为 w 时，搜索候选使用 `(1−w) × 时间片质量分 + w × 代表帧匹配分`，仍按取用时长累计，保留原有转场、片段数和时长惩罚。首帧分单独展示。候选的 `quality` 和 `reference_score` 分别保留按时长计算的两项均分，`score` 为最终综合分。分析时加权只影响单文件候选摘要，跨 take 拼镜需在 assemble 或重新规划的 export 中指定权重。使用 `--plans` 时直接沿用方案。

## SRT 字幕对齐

同一份 SRT 从每条源视频的第 0 秒起分别对齐。适合同一句台词拍了多条、需要逐条检查画面的情况。字幕对齐只提供复核信息，不改变评分、候选或视频内容，也不会把字幕时间改成拼镜后的播放时间。

**Web**　点击「载入演示」会带入海边缆车的四条示例字幕。也可在「素材时间轴」点「导入 SRT」替换。色块上方蓝线表示有字幕覆盖，悬停或选择时间片即可读到字幕和重叠时长。展开字幕摘要，点击对应 take 的结果可选中覆盖的完整时间片。列表同时显示跳过的坏块和补拍提示。切换分镜只显示当前组的 take，重新分析后按新时间轴计算。点「移除当前字幕」清除本机项目的字幕数据。

**CLI**　使用 `--srt` 或 `--subtitles`。首次生成演示时会在 `demo/takes/` 写入 `coast.srt`。以下命令使用默认 0.5 秒时间片。

```bash
.venv/bin/python -m takeminer.demo demo/takes
.venv/bin/takeminer analyze demo/takes --srt demo/takes/coast.srt --json --cache-dir demo/batch-cache --output demo/subtitle-analysis.json
.venv/bin/takeminer assemble demo/subtitle-analysis.json --target 6 -o demo/subtitle-plans.json
.venv/bin/takeminer export demo/subtitle-analysis.json --plans demo/subtitle-plans.json --format json --output demo/exports/S01-subtitles.json
```

可在 assemble 或 export 时提供新字幕，复用现有评分。优先使用当前命令的字幕，其次取已有方案中的字幕，最后取分析报告中的字幕。解析支持 UTF-8（含 BOM）和带 BOM 的 UTF-16。每块用空行分隔，序号可省略，正文可多行。接受逗号或小数点、小数秒或整秒、省略小时以及 `-->`、`->`、`→`。无效时间、倒序、空正文等跳过并报告块号。全坏时有效条目为空。

| JSON 字段 | 含义 |
| --- | --- |
| `subtitles.source`、`errors` | 字幕文件名，以及跳过的原始块号（从 1 起）和原因 |
| `subtitles.entries[]` | block、可空的原序号 number、start、end、保留换行的 text 以及各 take 对齐结果 |
| `entries[].takes.T1.segments[]` | 覆盖片的零基 index、源片起止时间、状态、分数和该片的 overlap_seconds |
| `entries[].takes.T1.overlap_seconds`、`uncovered_seconds` | 在已评分范围中的总重叠秒数和未覆盖秒数 |
| `entries[].takes.T1.ratios` | usable、review、broken 各状态重叠秒数除以总重叠秒数，完全未覆盖时三项为 0 |
| `entries[].takes.T1.needs_reshoot` | 与任一崩坏片有正时长重叠即为 true，建议补拍或换 take。仅端点相接不触发 |

例如，示例第 1 条字幕从 0.25 到 1.75 秒。在 T1 上分别覆盖 0.25、0.5、0.5、0.25 秒，合计 1.5 秒。其中可用 16.67%、勉强 33.33%、崩坏 50%，触发复核。JSON 含字幕正文，分享前请检查。

## 补拍建议与提示词

Web 生成方案后，在导出区上方查看「补拍建议」。面板显示优先级、建议时长、原因和涉及的方案。点「复制提示词」，再填写画面、动作、光线、构图。浏览器拒绝剪贴板写入时会选中文本，方便手动复制。

**判断规则为启发式。** 同镜各 take 从 0 秒同步比较，未分镜的素材视为同组。只有覆盖同一时段的所有已评分素材都崩坏，才合并为源片缺口。只要还有可用或勉强的替代片，就先考虑换 take。若各条表演起点不同，或有锁定、排除限制，请人工确认能否替换。

- **高优先级**包括与字幕重叠的缺口、所有候选都取用的缺口。若最长候选仍短于目标，另列成片时长差额，先核对区间限制。
- **中优先级**表示仅在保留原时序时才需要补拍。能跳过这段的方案可直接复核使用。
- 建议秒数取缺口长度，不含额外拍摄余量。源片与成片使用不同时间轴，两者可能互相弥补，请勿直接累加。

CLI 的 analyze、assemble 和 JSON 导出都返回顶层 `reshoot_suggestions`，无缺口时为 `[]`。分析阶段按镜号列出源片缺口，拼镜和导出阶段再核对所有候选。每项含镜号 `shot_id`、时间轴 `timeline`（source 或 output）、起止秒 `start/end`、`suggested_seconds`、`priority`、`reasons`、适用条件 `scope`、`take_ids`、字幕块号 `subtitle_blocks`、从 1 起的候选序号 `affected_candidates`、`heuristic` 和中文 `prompt`。

```bash
.venv/bin/takeminer analyze demo/takes --json --cache-dir demo/batch-cache --srt demo/takes/coast.srt --storyboard examples/coast.json -o demo/reshoot-analysis.json
.venv/bin/takeminer assemble demo/reshoot-analysis.json --shot S02 -o demo/reshoot-plans.json
.venv/bin/takeminer export demo/reshoot-analysis.json --plans demo/reshoot-plans.json --format json -o demo/exports/reshoot.json
```

## 分镜、估算与导出

### 分镜表

![分镜 S01 的目标时长、台词、人物、备注与手动归组](docs/screenshots/storyboard.png)

Web 端先导入素材，再点「导入分镜表」。表格使用 UTF-8，可带 BOM。选择镜号后只显示对应 take，自动带入目标时长。展开「手动归组」可重分配素材并应用。选择「全部素材」会允许跨镜号拼接。API 的 assemble 请求可增加 `"shot":"S01"`，不传 target 时取表内时长。

| 中文列名 | 英文列名 | 用途 |
| --- | --- | --- |
| 镜号 | shot_id 或 shot | 必填，按文本匹配，不能重复 |
| 目标时长 | target_duration 或 duration | 必填，单位为秒 |
| 台词 | dialogue | 可选 |
| 人物 | characters | 可选 |
| 备注 | notes | 可选 |
| 素材 | takes | 可选，完整文件名，CSV 用竖线分隔，JSON 可传数组 |

JSON 接受对象数组或含 shots 数组的对象。按独立镜号匹配文件名，忽略大小写，例如 `S01_take2.mp4` 和 `外景-S01-3.mov`。手动指定优先于表内文件名，再按镜号自动匹配。多个匹配或没有匹配时留在未归组。示例 [中文 CSV](examples/coast.csv) 把演示三条素材归为一镜，[英文 JSON](examples/coast.json) 则分成两镜。

```bash
.venv/bin/takeminer assemble demo/analysis.json --storyboard examples/coast.csv --shot S01 --cost 12 --generation-seconds 5 -o demo/shot-plans.json
for fmt in mp4 edl fcpxml json csv; do
  .venv/bin/takeminer export demo/analysis.json --plans demo/shot-plans.json --candidate 1 --format "$fmt" --fps 25 --cost 12 --generation-seconds 5 -o "demo/exports/S01.$fmt"
done
.venv/bin/takeminer export demo/analysis.json --storyboard examples/coast.json --shot S02 --assign T2=S02 --format edl -o demo/S02.edl
```

analyze、assemble 和 export 均接受 `--storyboard` 及可重复的 `--assign T1=S01`。多镜表在拼镜和导出时用 `--shot` 选镜。`--plans` 使用已生成的候选，否则按分镜或 `--target` 重新拼镜。CLI 的 `--candidate 1` 对应页面方案 A，API 的 index 从 0 开始。

### 成本节省估算

**结果仅为估算。** 假定按整次生成计费，且所选片段都能交付。实际节省以使用情况和账单为准。

| 指标 | 计算公式 |
| --- | --- |
| 回收秒数 | 所选方案各片段的时长之和，含手动锁定片段 |
| 避免重生成次数 | 向上取整（回收秒数 ÷ 单次生成秒数） |
| 估算节省积分 | 避免重生成次数 × 单次成本（积分） |

例如，回收 6 秒、5 秒一次、每次 12 积分，估算可避免 2 次并节省 24 积分。Web 默认填入这组示例值，可按实际情况修改。CLI 未指定成本参数时先沿用已有方案值，没有记录时使用 0 积分和 5 秒。

### 导出格式

![选中方案 B 后的预览、估算公式和五种导出格式](docs/screenshots/export.png)

选中方案后，在时间轴下方输入成本、时长和帧率，再点击所需格式下载。

- MP4 使用 FFmpeg 从源视频拼接，统一为 1280×720，等比缩放补边，H.264 视频、AAC 立体声，保留首轨，无声段补静音。最多 48 段。整数帧率默认 25，范围 1–60。
- EDL 为 CMX3600 风格视频硬切事件，非丢帧，reel 用 take 编号，注释附文件名。以媒体首帧为零点，源入出点就近取整到帧，时间线累加各段帧数。
- FCPXML 1.10 提供资产、源片段起点和时长、时间线偏移。保留分数秒，引用本地源文件 URI。移动项目后可能需要重连媒体。仅验证了 XML 解析和字段，不保证特定剪辑软件的导入效果。
- JSON 含所选镜的分析、候选、选中方案与成本估算。CSV 使用 UTF-8 BOM，每个时间片一行，覆盖该镜全部素材。FCPXML 和 CLI 报告可能含绝对路径，分享前请检查。

## 读懂报告

`takes[].metadata` 记录 ffprobe 读出的尺寸、旋转角、时长、帧率和音轨。默认每 0.5 秒采样 4 帧，分析长边至多 320 像素。时间轴 `timeline` 的每个元素含起止时间、百分制分数、标签、中文原因及 `metrics` 原始指标。`intervals` 合并相邻同状态片段。默认 70 分起可用（usable），低于 45 分为崩坏（broken），其余待复核（review）。

- 图像检查包括亮度、黑白像素占比、拉普拉斯方差、帧差、亮度直方图、通道均值和相位相关位移。硬切、色彩和亮度变化计在变化之后的片上。静物可能被判冻结，快速摇镜也可能被判硬切。抽样会漏掉很短的事件。
- 第一条音轨由 ffmpeg 解码为 48 kHz 单声道浮点样本。按片计算 RMS dBFS、峰值、接近满幅比例和覆盖率。响度用 RMS 近似，爆音用削波风险提示。无音轨时跳过。
- 默认尝试 OpenCV 正脸级联。每片只检查中间采样帧，比较最大脸框的相对面积与归一化中心。未做身份跟踪。查看 `face_status` 与 `warnings` 区分不可用（unavailable）、全片未检出（no_faces）、有检出（detected）。接口或 XML 缺失时不会联网下载。

## 拼镜与 Python 接口

`candidates[].clips` 按播放顺序给出源片编号及起止秒数。连续单条按分数分段积分查找最佳窗口。跨 take 以导入顺序和各自的源时间顺序做近似搜索，按累计时长分桶，每组保留两条路径。不会自动对齐动作或口型。约束边界会拆分时间片，仍沿用原片评分。

目标是时长上限，优先列出足时长方案。综合分按目标时长归一化，计入画质与声音评分、时长缺口、切点数以及相邻片的颜色、亮度、脸框位置和音量差异。可行时各保留一个连续单条和跨源方案，最多列出三个不同候选。约束过严或素材短时查看 `warnings` 和 `shortfall`。崩坏标签会降低分数，明确禁止使用的片段请通过 `--exclude` 指定。

```python
from takeminer.analysis import analyze
from takeminer.assembly import assemble
from takeminer.config import Settings

report = analyze(["demo/takes"], Settings(step=0.5))
plans = assemble(report, 6, locks=[("T2", 0.2, 1.1)], excludes=[("T1", 6, 7)])
```

可给 `analyze` 传入 `detector=函数`，函数接收灰度 NumPy 数组，返回像素坐标的 (x, y, 宽, 高) 框列表。两个接口均返回可序列化字典。命令行与 Web 端复用同一套分析和拼镜实现。

### Web API

所有路径相对本机服务。除文件字节流外，请求和响应均为 JSON。错误说明在 `detail`。使用 `POST /api/demo` 创建演示项目，或用 `POST /api/projects` 创建空项目。两者均返回 `id`。下表路径均带前缀 `/api/projects/{id}`。

| 请求 | 请求内容 | 结果 |
| --- | --- | --- |
| PUT /takes?name=文件名 | 单文件原始字节流，文件名 URL 编码，每条发送一次 | 文件名和累计数量 |
| POST /analyze | `{"step":0.5,"usable_score":70}` | analysis_id、含 thumbnail 的 takes、params |
| POST /assemble | `{"analysis_id":"上一步返回的编号","target":6,"reference_weight":0,"locks":[["T2",0.2,1.1]],"excludes":[["T1",6,7]]}` | plan_id、候选、警告、reshoot_suggestions |
| POST /preview | `{"plan_id":"上一步返回的编号","index":0}` | 预览 url，序号从 0 开始 |
| PUT /reference?name=frame.png | 分析后发送参考图原始字节，最多 8 MiB、2400 万像素 | source、method，再调 analyze 读取更新的时间轴和 analysis_id |
| DELETE /reference | 删除缩略图和匹配分 | cleared，再调 analyze 获取新编号 |
| PUT /subtitles?name=coast.srt | 分析后发送 SRT 原始字节，最多 1 MiB | source、entries、errors，替换项目字幕 |
| DELETE /subtitles | 移除项目字幕 | cleared |
| PUT /storyboard?name=shots.csv | 分析后发送 CSV 或 JSON 文件原始字节，最多 1 MiB | shots、groups |
| POST /assign | `{"T1":"S01","T2":""}`，空串表示未归组 | 更新后的分镜与归组，旧方案失效 |
| POST /estimate | `{"plan_id":"方案编号","index":0,"cost":12,"generation_seconds":5}` | 所选方案的积分估算与公式 |
| POST /export | 在估算请求中增加 `"format":"mp4","fps":25` | 附件字节流，响应结束清理临时文件 |
| GET /media/{文件名} | 直接访问 thumbnail 或 url，支持 Range | JPEG、参考图 PNG 或 MP4 |

Web 时间片为 0.1–5 秒，可用线 46–100 分，目标为 0.1–180 秒。预览最多 48 段，统一为 960×540、30 fps、H.264/AAC，等比缩放补黑边，取首条音轨，无声片段补静音。按源时间硬切，切点受帧精度限制。浏览器需要支持 H.264。成片下载采用下方的独立导出设置。

## 隐私与本地文件

- 运行时无需 API Key。网页、脚本、图标和样片生成器随项目提供。应用不上传云端、不收集遥测、不自动下载检测模型。
- 浏览器把文件发送到本机服务，副本和分析缓存保存在 `.takeminer/`，最近项目编号和部分编辑参数保存在浏览器本地存储。停止服务或替换项目不会自动清除旧文件。
- 在清理本地项目之前，保留需要的素材和导出结果。FCPXML 引用本机路径，删除源片会影响后续重连。分享报告前检查文件路径、分镜台词和人物等信息。

## 已知限制与人脸检测降级

- **人脸检测可降级。** 验证环境的 OpenCV 缺少 `CascadeClassifier` 和级联 XML，样片均报告 `unavailable`。用注入框测试了人脸数量、大小、位置变化和消失逻辑。尚未验证真人级联效果。几何乘客仅作视觉占位，自动方案可能包含乘客消失时段。
- 本次验证使用自制合成素材。亮度、清晰度、运动及声音评分依赖启发式阈值。静止构图可能被标记成冻结，短暂异常也可能落在采样间隙。请在交付前观看所选方案。
- 拼镜按导入顺序近似搜索，无动作或口型自动对齐。首轨音量使用 RMS dBFS 近似。视频硬切有帧级取整，导出固定为 720p。
- 实测涵盖进程内 API 和离线浏览器界面。测试环境禁止监听端口，未在该环境验证浏览器直连 Uvicorn 下载。EDL 与 FCPXML 尚未通过商业剪辑软件导入验证。

## 运行测试

从项目根目录运行标准库 unittest，无需额外测试框架。测试会在临时目录中生成样片并执行真实 FFmpeg 编解码。

```bash
.venv/bin/python -m unittest discover -v
```

随附的 53 项测试覆盖补拍缺口与提示词、参考图匹配与加权、SRT 解析与对齐、批量扫描、缓存复用、错误隔离、评分、区间、约束、拼镜候选、CLI、分镜与成本、导出文件、FastAPI 请求、下载及异常处理。可用以下命令检查短视频格式和时长。

```bash
ffprobe -v error -show_entries stream=codec_name,width,height,avg_frame_rate,duration -of compact demo/exports/S01.mp4
```

## 项目结构

| 路径 | 内容 |
| --- | --- |
| `takeminer/reference.py` | 参考图校验、外观特征与逐片匹配 |
| `takeminer/reshoot.py` | 跨 take 缺口、补拍优先级与中文提示词 |
| `takeminer/subtitles.py` | SRT 解析、逐时间片重叠与补拍提示 |
| `takeminer/batch.py` | CLI 目录扫描、内容哈希缓存、逐文件摘要与失败项 |
| `takeminer/analysis.py`、`media.py`、`scoring.py`、`config.py` | 媒体读取、时间轴分析及阈值 |
| `takeminer/assembly.py`、`storyboard.py` | 候选搜索、约束与分镜归组 |
| `takeminer/render.py`、`export.py` | 预览、文件导出与成本估算 |
| `takeminer/cli.py`、`web.py`、`static/` | 命令行、本地 API 和浏览器前端 |
| `takeminer/demo.py`、`examples/` | 合成演示生成器和配套分镜表 |
| `tests/` | 核心、集成、Web 和导出测试 |
| `docs/screenshots/`、`docs/demo.gif` | 真实界面截图和剪辑结果动图 |
| `pyproject.toml`、`run.sh` | 包配置和本地启动入口 |

源码采用 [MIT 许可证](LICENSE)。FFmpeg、OpenCV 等依赖遵循各自的许可条款。
