# Cotcher

Cotcher（Copy-and-Matcher）是一个剪切板驱动的文本匹配工具：监听系统剪切板，在指定的参考文本文件中检索与剪切板内容最相似的片段，并展示与高亮结果。

界面基于 PySide6，模糊匹配基于 rapidfuzz，打包使用 PyInstaller。

## 功能概览

- 监听系统剪切板，把新复制的文本自动送入匹配，无需手动粘贴
- 在参考文本内做两阶段检索（粗筛 + 精筛），返回最佳匹配片段
- 实时显示相似度百分比与匹配耗时；超时或低于阈值时明确报告无匹配
- 结果区以红色加粗高亮与输入文本相同的英文单词
- 匹配结果自动回写剪切板，可选自动粘贴（注入 Ctrl/Cmd+V）
- 相似度阈值、超时、分块大小、窗口宽度系数均可在界面上调整
- 记忆上次打开参考文件的目录

## 工作流程

1. 选择参考文本文件，其全部内容即为文本A（参考文本）
2. 在任意程序中复制文本，监听器把剪切板内容作为文本B
3. 在文本A中检索与文本B最相似的片段，作为文本C
4. 按相似度阈值判定：
   - 相似度 ≥ 阈值：显示文本C，红色加粗高亮与文本B相同的英文单词，并显示相似度与耗时
   - 相似度 < 阈值：结果区显示 `No sufficiently similar match found`
5. 匹配成功时把文本C写入剪切板；若已启用 Auto paste，再向当前活动窗口注入粘贴快捷键

检索超时（耗时超过时间阈值）、文本B为空、或找不到任何候选起点时，一律返回 `found == False` 的结果。有无命中由该标记决定，不再靠比较返回文本是否等于某个哨兵字符串——那条哨兵串与真实内容无法区分，空文本与超时也走同一个分支。

上述流程在程序内部的执行路径如下，按「监听触发」与「检索输出」两段分列两图。

### 监听与触发

```mermaid
flowchart TD
    START(["启动 Cotcher"]) --> PICK["选择参考文本文件"]
    PICK --> LOAD["文本A = 文件全文"]
    LOAD --> POLL[/"轮询剪切板，间隔 500 ms"/]
    POLL --> CHANGED{"内容有变化?"}
    CHANGED -- 否 --> POLL
    CHANGED -- 是 --> SELF{"变化来自程序自身的写入?"}
    SELF -- 是 --> POLL
    SELF -- 否 --> BLANK{"内容为纯空白?"}
    BLANK -- 是 --> POLL
    BLANK -- 否 --> FEED["填入 Input Text 并重置 500 ms 防抖"]
    FEED --> FIRE{"防抖到期或点击 Match Now"}
    FIRE --> TEXTB(["文本B = 输入区内容"])
```

- 内容无变化、变化来自程序自身写入、或内容为纯空白时都直接回到轮询，不触发匹配
- 每次填入输入区都重置 500 ms 防抖计时，只有计时到期或手动点击 Match Now 才真正进入匹配

### 检索与输出

```mermaid
flowchart TD
    TEXTB(["文本B = 输入区内容"]) --> CHUNK{"文本B 长度超过 Chunk?"}
    CHUNK -- 否 --> SINGLE["单块检索"]
    CHUNK -- 是 --> MULTI["切块逐块向后检索<br/>任一块未命中即整体失败"]
    SINGLE --> SCORE["两阶段检索，再作边界恢复与评分"]
    MULTI --> SCORE
    SCORE --> FOUND{"超时或未找到候选?"}
    FOUND -- 是 --> FAIL["结果区显示 No sufficiently similar match found<br/>状态栏记 No match found 与最佳相似度"]
    FOUND -- 否 --> PASS{"相似度 ≥ 阈值?"}
    PASS -- 否 --> WEAK["结果区同上一分支<br/>状态栏记 Match successful 与相似度"]
    PASS -- 是 --> SHOW["显示文本C<br/>红色加粗高亮相同的英文单词"]
    SHOW --> COPY["文本C 写入剪切板"]
    COPY --> AUTO{"Auto paste 已勾选?"}
    AUTO -- 否 --> DONE(["结束"])
    AUTO -- 是 --> PASTE["向活动窗口注入 Ctrl/Cmd+V"]
    PASTE --> DONE
    FAIL --> DONE
    WEAK --> DONE
```

- 分块分支仅在文本B长度超过 Chunk 设置时启用；检索本身分为粗筛与精筛两个阶段
- 只有相似度达标才会显示文本C并写回剪切板，Auto paste 是这之后的独立开关

### 执行模型

- 检索在**线程池**中执行（单线程串行），GUI 线程只负责派发请求与渲染结果，长文本B不再冻结窗口
- 结果经信号回到 GUI 线程后统一渲染——高亮、写剪切板、注入粘贴都只在主线程发生
- 「判为命中还是未命中、要不要复制、要不要粘贴、状态栏写哪一句」由 `controller.py` 决定；该模块不依赖 Qt，两个副作用（写剪切板、注入粘贴）随调用传入，因此窗口只负责渲染它返回的结果
- 同一时刻只跑一个匹配：运行期间到达的新文本B**只保留最新一个**，先前结果连同其副作用一并丢弃，因此连续编辑不会积压成队列
- 关闭窗口时等待在途匹配收敛，等待上限即该次匹配自身的时间阈值

## 匹配算法

### 检索参数

以下取值由文本B长度与界面参数推导得出。

| 参数           | 代码                                | 取值                                  |
| -------------- | ----------------------------------- | ------------------------------------- |
| 窗口长度基准比 | `base_min_ratio` / `base_max_ratio` | 0.90 ~ 1.35 × len(B)                  |
| 窗口宽度系数   | `candidate_window_width_scale`      | Win% / 100（界面 0.5 ~ 2.0）          |
| 上下文扩展长度 | `extra_length`                      | max(4, 8% × len(B))，窗口前后各扩一次 |
| 粗筛步长       | `coarse_stride`                     | max(1, core_mid // 6)                 |
| 精筛半径       | `refine_radius`                     | max(2, coarse_stride × 3)             |

窗口长度区间的中心固定为 1.125，Win% 按比例缩放其半宽，下限钳制在 0.55。

### 两阶段检索

1. 粗筛：以 core_mid 长度、按 `coarse_stride` 沿文本A滑窗，用 `fuzz.WRatio` 评分，保留得分最高的若干起点（上限 48）；同时强制纳入当前位置起点与文本A末端起点。
2. 精筛：对每个粗筛起点在 `±refine_radius` 内以半步长细化，逐个评估候选长度集合（长度跨度 ≤ 14 时全枚举，否则按 `length_step` 取样）。
3. 相似度达到 1.0 时立即返回。

### 相似度评分

精筛阶段对单个窗口评分时，先用 `fuzz.WRatio` 做快速判别：若低于 `max(最佳得分 × 100 − 10, 阈值 × 100 − 20, 30)`，直接返回该 WRatio 值，跳过后续计算；否则返回加权组合：

```text
ratio × 0.50 + WRatio × 0.35 + partial_ratio × 0.15
```

### 分块匹配

文本B长于 Chunk 时按块切分（界面默认 100 字符），逐块顺序向后检索：

- 每块从上一次命中的位置继续，并向前回退 `max(4, 块长 / 8)` 字符，避免跨句跳过
- 任一块找不到匹配，或剩余时间不足，整体判定无匹配（**有意为之**：拼接部分命中的结果无法保证连贯，与其给出半段匹配，不如明确判定无匹配）
- 全部块命中后，在「各块结果直接拼接」与「连续区间（最小起点 → 最大终点，经边界恢复）」之间择优；最终相似度取「各块相似度均值」与「合并结果相似度」的较大者

界面默认 100 字符：分块越小，单次精筛的字符串越短，总耗时反而下降（实测 600 字文本B：100 字符/块 0.61 s、200 字符/块 0.75 s；8 000 字：100 字符/块 7.7 s、500 字符/块 18.3 s，后者已逼近默认 20 s 超时）。

候选起点按位置升序精筛，评分并列时归给最早的位置——同分若判给靠后的出现位置，指针会一次推到文本末尾，使后续块失去搜索空间。

合并阶段的整体评分采用另一组权重：`ratio × 0.55 + WRatio × 0.35 + partial_ratio × 0.10`，比精筛阶段更弱化 partial 匹配的偏置。

### 边界恢复

以 `fuzz.partial_ratio_alignment` 的对齐结果作锚点，去除窗口噪音并补回头尾缺失字符，再做两步收尾：

- 词边界吸附：ASCII 单词与缩写（`it's`、`don't`）不被切断
- 句尾标点补齐：最多向后吃 8 个 `.,!?;:)]}"`

若恢复后的 ratio 与 WRatio 同时比原窗口低 1 分以上，放弃恢复、保留原窗口。

### 位置推进

命中后搜索位置推进到**恢复后的匹配末端**；若窗口 core 末端更靠前，则取 core 末端，并且不会回退到本次搜索起点之前。下一次匹配默认从该位置继续，形成顺序推进的匹配序列。

## 界面说明

窗口初始 500 × 750（最小 380 × 550），启动时停靠屏幕右侧、垂直居中，使用 Fusion 样式，窗口图标取 `assets/icon.svg`。

### 参考文件

- 标签显示已选文件名；未选择时为 `Reference Text: No file selected`
- 文件对话框默认目录为上次使用目录，无记录时用程序所在目录，过滤 `*.txt` 与 `*.md`
- 目录写入 QSettings（组织 `Cotcher`，应用 `TextMatcher`，键 `last_directory`）

### 参数行

| 控件          | 范围                      | 默认   | 作用             |
| ------------- | ------------------------- | ------ | ---------------- |
| Similarity    | 1 ~ 100 %                 | 80 %   | 相似度阈值       |
| Timeout       | 1 ~ 60 秒                 | 20 秒  | 匹配时间上限     |
| Chunk         | 50 ~ 2000 字符（步长 50） | 200    | 文本B分块大小    |
| Win%          | 50 ~ 200 %（步长 10）     | 100 %  | 候选窗口宽度系数 |
| Always on top | 勾选状态                  | 已勾选 | 窗口置顶         |
| Auto paste    | 勾选状态                  | 未勾选 | 匹配后自动粘贴   |

参数行采用流式布局，窗口变窄时自动换行。

### 输入与结果

纵向可拖拽分割：

- 上半：Input Text 可编辑区（右上角实时显示字符数 `Length: N`）与 Match Now 按钮
- 下半：Match Result 只读区与 Copy Result 按钮

### 状态栏

左侧为状态文本，覆盖等待输入、文件加载成功/失败、匹配成功（含自动复制与自动粘贴的三种结果）、无匹配、复制到剪切板等状态；匹配结束后追加窗口诊断信息：

```text
Window length before expansion: X~Y, after expansion: A~B, chunks: N, coarse candidates: C, refined windows: R
```

右侧为监听状态指示：

- `● Auto-monitoring clipboard`（绿色）— 轮询进行中
- `● Clipboard monitor stopped`（灰色）— 已停止

## 剪切板监听与自复制抑制

- 监听在主线程用 QTimer 轮询，默认间隔 500 ms（下限 50 ms）；内容变化即填入输入区并触发 500 ms 防抖匹配
- 空文本不触发匹配
- 程序自身写入剪切板（自动复制结果）时登记抑制项：抑制窗口 `max(1.0, 间隔 / 1000 + 0.2)` 秒，且只消费一次，仅吞掉紧随其后的同内容检测，避免结果被当成下一次文本B
- 停止监听或关闭窗口时清除抑制状态

## 自动粘贴

结果写入剪切板后，若 Auto paste 已勾选，则向当前活动窗口注入粘贴快捷键：

| 平台    | 实现                                             |
| ------- | ------------------------------------------------ |
| Windows | `ctypes` 直接注入 `keybd_event` 的 Ctrl+V        |
| macOS   | `osascript` 让 System Events 发送 Cmd+V          |
| Linux   | 不支持，状态栏提示 auto-paste failed/unsupported |

## 安装与运行

### 环境要求

- Python ≥ 3.14
- 运行依赖：`pyside6-essentials`、`rapidfuzz`
- 打包依赖：`pyinstaller`

工程用 uv 管理，依赖声明见 `pyproject.toml`，锁定版本见 `uv.lock`。

### 安装

```bash
uv sync
```

### 运行

```bash
uv run python main.py
```

激活 `.venv` 后也可直接 `python main.py`。

## 启动配置（config.toml）

`config.toml` 是启动默认值的**唯一外部来源**，随包分发，共 13 个键。查找顺序：

1. 可执行文件同级的 `config.toml`——打包后把它放在 exe 旁边即可改参数，无需重新打包
2. 包内内置的副本（由 `build.py` 的 `--add-data=config.toml:.` 写入；onefile 下解包到临时目录，退出即删）
3. 源码运行时的仓库根目录

三级都取不到时回退到 `config.py` 内置的 `DEFAULT_APP_CONFIG`。键缺失、拼写错误或取值越界都会回退同名默认值并记入日志文件（见「日志」一节），不会抛异常；界面上的改动只对当前运行生效，**不会写回**本文件。

| 键                             | 表      | 范围        | 默认  | 说明                                          |
| ------------------------------ | ------- | ----------- | ----- | --------------------------------------------- |
| similarity_threshold           | matcher | 0.01 ~ 1.00 | 0.8   | 相似度阈值，比值（界面显示百分比，0.8 = 80%） |
| time_threshold                 | matcher | 1 ~ 60      | 20.0  | 检索超时，秒                                  |
| chunk_size                     | matcher | 50 ~ 2000   | 100   | 文本B 分块阈值，字符                          |
| candidate_window_width_percent | matcher | 50 ~ 200    | 100   | 候选窗口宽度系数，整数百分比；100 不缩放      |
| auto_paste_enabled             | ui      | 布尔        | false | 启动时 Auto paste 是否勾选                    |
| always_on_top                  | ui      | 布尔        | true  | 启动时 Always on top 是否勾选                 |
| width                          | window  | 200 ~ 10000 | 500   | 初始窗口宽度，像素                            |
| height                         | window  | 200 ~ 10000 | 750   | 初始窗口高度，像素                            |
| min_width                      | window  | 100 ~ 10000 | 380   | 最小窗口宽度；大于 width 时折叠为 width       |
| min_height                     | window  | 100 ~ 10000 | 550   | 最小窗口高度；大于 height 时折叠为 height     |
| right_margin                   | window  | 0 ~ 500     | 24    | 窗口距屏幕右边缘的距离，像素                  |
| clipboard_poll_interval        | runtime | 50 ~ 60000  | 500   | 剪切板轮询间隔，毫秒                          |
| match_debounce                 | runtime | 1 ~ 60000   | 500   | 匹配防抖延迟，毫秒                            |

`similarity_threshold` 用比值而非百分数：`0.8` 对应界面的 `80%`；写成 `80` 会被钳制为 `1.00`，只打印提示、不做静默换算。`min_width` / `min_height` 是折叠而非钳制：取值大于 `width` / `height` 时按后者生效。

`config.toml` 与 `config.py` 的 `DEFAULT_APP_CONFIG` 是并列的两份默认值来源，必须保持同步——测试会断言二者相等。

## 日志

诊断写入可执行文件同级的 `cotcher.log`，源码运行时为仓库根目录。文件按 512 KiB 轮转，保留 3 份历史文件。

打包产物用 `--windowed`，PyInstaller 在该模式下把 `sys.stdout` / `sys.stderr` 置为 `None`，内建 `print()` 会静默丢弃——这份文件因此是 GUI 版本唯一的事后线索。记录内容：

- `config.toml` 读取失败，以及每个键的越界钳制与类型回退
- 剪切板轮询异常、自动粘贴失败
- 匹配过程异常与结果渲染异常（含堆栈）

每行格式为 `时间 级别 记录器: 消息`。日志路径不可写时（例如只读安装目录）记录会被丢弃，程序照常启动。

## 打包

```bash
uv run python build.py
```

流程为：清理 `build/` `dist/` `__pycache__/` → PyInstaller 打包 → 注入作者签名 → 可选 Windows 代码签名 → 检查 `dist/` 冗余文件 → 输出体积分析 → 生成平台安装包。任一步骤失败即以非零码退出。

冗余文件检查默认**只报告不删除**：逐一列出命中的文件，删除需显式设置 `COTCHER_CLEAN_DIST=1`。按文件名模式批量删除对冻结产物不安全——`--onedir` 包的可执行文件旁边就是 `*.pyd` / `*.so` / `*.dylib`，删掉它们会损坏产物而构建仍报成功。真要瘦身请用 PyInstaller 的 `--exclude-module`。

### 产物

| 平台    | 产物                                                      |
| ------- | --------------------------------------------------------- |
| Windows | `cotcher-windows.zip`（内含 `dist/cotcher.exe`）          |
| macOS   | `cotcher-macos.dmg`（UDZO 格式，内含 `dist/cotcher.app`） |
| Linux   | `cotcher-linux.tar.gz`（内含 `dist/cotcher`）             |

Linux 产物不由 Release 自动产出：`release.yml` 只在 Windows 与 macOS 上构建；需要时在 Linux 主机执行 `uv run python build.py` 自行生成。

### PyInstaller 参数

```bash
python -m PyInstaller main.py \
    --name=cotcher --windowed --onefile --clean --noconfirm \
    --strip --optimize=2 --noupx \
    --add-data=assets/icon.svg:assets \
    --add-data=config.toml:.
```

`--add-data` 的分隔符在 Windows 为 `;`，其他平台为 `:`。macOS 额外附加 `--osx-bundle-identifier=com.cotcher.app`，并在可用时附加 `--icon=<生成的 .icns>`；Windows 在 `assets/icon.ico` 存在时附加 `--icon`。

### 图标

| 平台    | 来源                                                                   | 回退                                         |
| ------- | ---------------------------------------------------------------------- | -------------------------------------------- |
| Windows | `assets/icon.ico`                                                      | 缺失则不传 `--icon`，用 PyInstaller 默认图标 |
| macOS   | 由 `assets/icon.svg` 生成 `assets/icon.icns`；`.icns` 已存在时直接使用 | 缺 SVG、缺工具或转换失败则不传 `--icon`      |

macOS 图标生成依赖系统工具 `rsvg-convert` 与 `iconutil`。

### 作者签名

构建后向 `dist/cotcher.app/Contents/Info.plist` 写入 `CotcherAuthorSignature` 与 `NSHumanReadableCopyright`，取值来自 `build.py` 的 `AUTHOR_SIGNATURE`。该步骤失败只告警，不中断构建。

### Windows 代码签名

默认关闭，需显式启用。签名对象为 `dist/cotcher.exe`，使用 SHA256 文件摘要并带时间戳。

| 环境变量                     | 说明                                                    |
| ---------------------------- | ------------------------------------------------------- |
| `COTCHER_WINDOWS_SIGN`       | 置 `1`/`true`/`yes`/`on` 启用签名                       |
| `WINDOWS_SIGN_CERT_FILE`     | 证书文件（.pfx），可选配套 `WINDOWS_SIGN_CERT_PASSWORD` |
| `WINDOWS_SIGN_CERT_SHA1`     | 改用证书指纹，与证书文件二选一                          |
| `WINDOWS_SIGNTOOL_PATH`      | `signtool` 路径，默认取 PATH 中的 `signtool`            |
| `WINDOWS_SIGN_TIMESTAMP_URL` | 时间戳服务，默认 `http://timestamp.digicert.com`        |

已启用但未提供证书、或 `signtool` 返回非零时，构建失败并输出错误信息。

PowerShell 示例：

```powershell
$env:COTCHER_WINDOWS_SIGN = "1"
$env:WINDOWS_SIGN_CERT_FILE = "C:\cert\cotcher.pfx"
$env:WINDOWS_SIGN_CERT_PASSWORD = "your-password"
python .\build.py
```

## 持续集成

| 工作流        | 触发条件                                               | 内容                                                                                                 |
| ------------- | ------------------------------------------------------ | ---------------------------------------------------------------------------------------------------- |
| `ci.yml`      | 推送到 `main`/`develop`（`v*` 标签除外）、PR 到 `main` | 在 windows-latest 与 macos-latest 矩阵上执行 `uv sync --locked`、回归测试与 `uv run python build.py` |
| `release.yml` | 推送 `v*` 标签或手动触发                               | 创建 Release，分别在 Windows 与 macOS 构建并上传 `cotcher-windows.zip` 与 `cotcher-macos.dmg`        |

两个工作流均固定 Python 3.14。

## 测试

配置层、匹配算法、剪切板抑制状态机与打包脚本各有一份回归测试，放在 `tests/`，用标准库 `unittest`，不引入额外依赖：

```bash
uv run python -m unittest discover -s tests -t .
```

`tests/test_config.py` 覆盖默认值、越界钳制、类型回退、日志落盘，以及 `config.toml` 与 `cotcher.log` 的查找顺序（可执行文件同级 → `_MEIPASS` → 内置默认值）。它只 import `config`，**不需要 PySide6**，因此可以直接用系统解释器运行：

```bash
python -m unittest tests.test_config
```

`tests/test_clipboard.py` 覆盖自复制抑制状态机（单次消费、超时清空、内容不匹配时保持待命）与轮询间隔下限；`ClipboardMonitor` 无需 `QApplication` 即可构造，因此这一份同样不依赖 Qt 事件循环。

`tests/test_matcher.py` 覆盖分块匹配的位置推进与重复内容场景。它 import 的是算法层 `matcher`，而 `matcher.py` 不依赖 PySide6，所以这一份除了 rapidfuzz 之外不需要任何 GUI 依赖：

```bash
python -m unittest tests.test_matcher
```

其中一项标记为 `expectedFailure`，记录了一个尚未修复的边界情形：文本A由同一条语句均匀重复时，满分窗口可能先落在尾部，把后续块挤出搜索空间。

`tests/test_controller.py` 覆盖结果判定与四条状态栏文案分支（自动粘贴成功、失败、未启用，以及未命中），同样不依赖 Qt：`MatchController` 的两个副作用以可调用对象注入，测试里换成记录器即可。

```bash
python -m unittest tests.test_controller
```

`tests/test_build.py` 覆盖打包脚本的两个 `dist/` 助手（体积统计与冗余文件清理）：它们接受 `dist_dir` 参数以便指向临时目录，清理默认只报告不删除。

## 项目结构

源码分层且依赖单向：`main` 依赖五个职责模块与 `config` / `paths`；`controller` 只依赖 `matcher` 的数据类型；`clipboard` 与 `paste` 只从 `config` 取日志记录器名；`matcher`、`layout`、`paste` 不 import 本项目的任何模块。

被拆出去的公开名仍由 `main` 重新导出（见其 `__all__`），`from main import TextMatcher` 一直可用。

五个模块一律留在仓库根，不进子包：`resolve_asset_path` 以 `paths.py` 所在目录为基准（打包时替换为 `sys._MEIPASS`），把 `paths.py` 搬进子包会让**源码运行**解析不到 `config.toml` 与 `assets/icon.svg`，而打包版照常工作——这种只在源码运行下暴露的故障极难察觉，因此以「所有模块同处仓库根」为硬约束。

```text
cotcher/
├── main.py                        # 窗口、线程池桥接与入口：MainWindow / MatchSignals / MatchTask / main()
├── matcher.py                     # 匹配算法层，不依赖 Qt：TextMatcher / run_match / MatchResult / MatchOutcome
├── controller.py                  # 结果判定与文案策略，不依赖 Qt：MatchController / MatchPresentation
├── clipboard.py                   # 剪切板轮询与自复制抑制：ClipboardMonitor
├── paste.py                       # 粘贴键注入，按平台分支：auto_paste()
├── layout.py                      # 参数行的流式布局：FlowLayout
├── config.py                      # 配置层：内置默认值、config.toml 读取与钳制
├── paths.py                       # 资源路径解析，源码运行与 onefile 打包通用
├── config.toml                    # 启动默认值的外部来源，随包分发
├── build.py                       # PyInstaller 打包脚本
├── tests/
│   ├── __init__.py                # 包标记，unittest 发现据此递归进 tests/
│   ├── test_config.py             # 配置层回归测试，只依赖标准库
│   ├── test_clipboard.py          # 自复制抑制状态机回归测试，无需 QApplication
│   ├── test_matcher.py            # 分块匹配回归测试，只需算法层，无 Qt 依赖
│   ├── test_controller.py         # 结果判定与文案分支回归测试，只需策略层，无 Qt 依赖
│   └── test_build.py              # 打包脚本 dist/ 助手回归测试
├── pyproject.toml                 # 项目元数据、依赖与 ruff 配置
├── uv.lock                        # uv 锁定文件
├── assets/
│   ├── icon.svg                   # 源图标（窗口图标，兼 macOS .icns 生成源）
│   ├── icon.icns                  # macOS 图标
│   └── icon.ico                   # Windows 图标
├── .github/workflows/
│   ├── ci.yml
│   └── release.yml
├── README.md
└── LICENSE
```

## 许可证

GNU General Public License v3.0，全文见 `LICENSE`。
