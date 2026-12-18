# Cotcher — 开发文档

面向维护者的工程参考：架构、运行时行为、配置、打包方法，以及测试网络。算法与设计理由见 [design.md](design.md) 或 [design.zh.md](design.zh.md)；安装与使用请参阅 [README](../README.md)。

English version: [development.md](development.md).

## 目录

- [1. 架构与模块分层](#1-架构与模块分层)
- [2. 运行时执行模型](#2-运行时执行模型)
  - [2.1 输入路径：监听与触发](#21-输入路径监听与触发)
  - [2.2 剪贴板监视与自我复制抑制](#22-剪贴板监视与自我复制抑制)
  - [2.3 自动粘贴](#23-自动粘贴)
  - [2.4 窗口与控件](#24-窗口与控件)
    - [2.4.1 参考文件](#241-参考文件)
    - [2.4.2 参数行](#242-参数行)
    - [2.4.3 输入与结果](#243-输入与结果)
    - [2.4.4 状态栏](#244-状态栏)
- [3. 配置参考](#3-配置参考)
  - [3.1 匹配器调参文件](#31-匹配器调参文件)
- [4. 打包方法](#4-打包方法)
- [5. 测试](#5-测试)

## 1. 架构与模块分层

源码分为不依赖 Qt 的**算法核心**（`cotcher_core`，静态库）和 **Qt Widgets 图形界面外壳**（`cotcher`）。依赖是单向的：界面外壳（`main_window`、`clipboard_monitor`、`flow_layout`、`paste`）依赖核心；`controller` 只依赖 `matcher` 的数据类型；`matcher`、`text`、`encoding`、`params`、`config`、`paths`、`logging` 均不引入 Qt。`packaging` 同样不依赖 Qt，既被测试套件使用，也被 CPack 安装阶段的 `cotcher_pack` CLI 使用。算法本身及其设计理由单独记录在 [design.md](design.md)。

核心通过 `paths::resolve_asset_path` 解析资源：从源码运行时锚定仓库根目录（编译时写入 `COTCHER_ASSET_DIR`）；部署后的版本则查找可执行文件旁的 `config/defaults.toml`，或在 macOS `.app` 的 `Contents/Resources` 中查找，并以该目录为准（`paths::is_deployed`）。可执行文件路径分别来自 `GetModuleFileNameW`（Windows）、`_NSGetExecutablePath`（macOS）和 `readlink("/proc/self/exe")`（Linux）。因此发布后的应用无需重新构建，修改可执行文件旁的文件即可重新调参。

## 2. 运行时执行模型

- 搜索在**线程池**中运行（单个串行 worker）；GUI 线程只分派请求并渲染结果，因此较长的文本 B 不会冻结窗口
- 结果通过信号回到 GUI 线程并在那里渲染——高亮、写剪贴板与粘贴注入都发生在主线程
- `controller.cpp` 决定命中与否、是否复制、是否粘贴以及写入哪条状态文本；该模块不依赖 Qt，两个副作用（写剪贴板、注入粘贴）都随调用传入，窗口只渲染其返回值。控制器不持有窗口引用——把窗口方法绑定进去会形成 `窗口 → 控制器 → 窗口` 的循环，并改变 Qt 销毁窗口的时机
- 同一时刻只运行一次匹配：运行途中到达的文本 B **只保留最新的一条**，较早的结果连同其副作用一并丢弃，因此连续编辑不会堆积队列
- 关闭窗口会等待进行中的匹配，等待上限由该匹配自身的超时阈值决定；关闭顺序为 `shutting_down` → `disconnect` → `pool.clear()` → `waitForDone()`

搜索本身是算法层的数据流，见 [design.zh.md §3](design.zh.md#3-算法流程)；运行时在其外层包裹输入获取与结果副作用。

### 2.1 输入路径：监听与触发

```mermaid
flowchart TD
    START(["启动 Cotcher"]) --> PICK["选择参考文本文件"]
    PICK --> LOAD["文本 A = 文件全部内容"]
    LOAD --> POLL[/"每 500 ms 轮询剪贴板"/]
    POLL --> CHANGED{"内容是否变化？"}
    CHANGED -- 否 --> POLL
    CHANGED -- 是 --> SELF{"变化是否由本程序写入？"}
    SELF -- 是 --> POLL
    SELF -- 否 --> BLANK{"内容是否全为空白？"}
    BLANK -- 是 --> POLL
    BLANK -- 否 --> FEED["填入输入文本并重置 500 ms 防抖"]
    FEED --> FIRE{"防抖结束或点击立即匹配"}
    FIRE --> TEXTB(["文本 B = 输入面板内容"])
```

- 内容未变、本程序写入、全为空白这三种情况都会回到轮询，不触发匹配
- 每次填入都会重启 500 ms 防抖；只有防抖到期或手动点击「立即匹配」才真正进入匹配

### 2.2 剪贴板监视与自我复制抑制

- 监视在主线程由 QTimer 轮询，默认 500 ms（下限 50 ms）；内容变化会填入输入面板并启动 500 ms 匹配防抖
- 空文本永不触发匹配
- 当程序自己写入剪贴板（自动复制结果）时，会登记一条抑制项：时长为 `max(1.0, 轮询间隔 / 1000 + 0.2)` 秒，一次性消费，仅吞掉紧接着对相同内容的那次检测，避免把结果当成下一个文本 B
- 停止监视或关闭窗口会清除抑制状态

### 2.3 自动粘贴

结果写入剪贴板后，若启用自动粘贴，会向活动窗口注入粘贴快捷键：

| 平台    | 实现方式                                |
| ------- | --------------------------------------- |
| Windows | Win32 `keybd_event` 注入 Ctrl+V         |
| macOS   | `osascript` 让 System Events 发送 Cmd+V |
| Linux   | 不支持；状态栏报告自动粘贴失败／不支持  |

当 Cotcher 自身是活动窗口时，自动粘贴会被抑制——否则在输入面板打字或点击「立即匹配」触发的匹配会把结果粘回自己的只读面板。只有剪贴板监视路径（焦点留在外应用中）真正注入快捷键；其他路径仍复制结果并报告「Auto-copied to clipboard」。

### 2.4 窗口与控件

窗口以 500 × 750 打开（最小 380 × 550），停靠屏幕右侧边缘并垂直居中，使用 Fusion 样式，图标为 `assets/icon.svg`。

#### 2.4.1 参考文件

- 标签显示所选文件名；未选择时显示 `Reference Text: No file selected`
- 文件对话框默认打开上次使用的目录，无记录时打开程序目录；过滤 `*.txt` 与 `*.md`
- 目录存入 QSettings（组织 `Cotcher`，应用 `TextMatcher`，键 `last_directory`）
- 解码容忍编辑器产生的各类文件：`encoding::read_text_file` 先尝试 UTF-8 并剥离 BOM，再尝试 GB18030，然后是本地编码，开头另有 UTF-16 BOM 检查，最后以有损 UTF-8 兜底，因此含少量坏字节的参考文件仍可打开

#### 2.4.2 参数行

| 控件     | 范围                      | 默认值 | 作用              |
| -------- | ------------------------- | ------ | ----------------- |
| 相似度   | 1 ~ 100 %                 | 80 %   | 相似度阈值        |
| 超时     | 1 ~ 60 s                  | 20 s   | 匹配时间上限      |
| 分块     | 50 ~ 2000 字符（步长 50） | 100    | 文本 B 的分块大小 |
| Win%     | 50 ~ 200 %（步长 10）     | 100 %  | 候选窗口宽度缩放  |
| 窗口置顶 | 勾选状态                  | 勾选   | 窗口保持置顶      |
| 自动粘贴 | 勾选状态                  | 未勾选 | 匹配后自动粘贴    |

默认值列取自 `config.toml` 的启动值。参数行采用流式布局，窗口变窄时自动换行。

#### 2.4.3 输入与结果

可上下拖动的分隔条：

- 上方：可编辑的「输入文本」面板（右上角实时字符数 `Length: N`）与「立即匹配」按钮
- 下方：只读的「匹配结果」面板与「复制结果」按钮

#### 2.4.4 状态栏

左侧为状态文本，覆盖等待输入、文件加载成功或失败、匹配成功（含自动复制与自动粘贴的三种结果）、未匹配，以及已复制到剪贴板；匹配后会追加窗口诊断信息：

```text
Window length before expansion: X~Y, after expansion: A~B, chunks: N, coarse candidates: C, refined windows: R
```

`chunks: N` 仅在本次运行使用了多块时出现。

右侧为监视指示器：

- `● Auto-monitoring clipboard`（绿色）——轮询中
- `● Clipboard monitor stopped`（灰色）——已停止

## 3. 配置参考

项目里有三处形似「配置」的入口，值得区分清楚：根目录的 **`config.toml`** 存放用户可编辑的 13 个启动键；**`config.cpp`** 模块负责加载该文件、钳制每个值，并持有 `default_app_config()` 回退；**`config/`** 目录存放算法调参 TOML（`defaults.toml` 基线 + `matcher.toml` 覆盖），由 `params.cpp` 加载。三者名字相似但用途不同——用户修改启动行为只需动 `config.toml`；维护者重新调校匹配器只需动 `config/` 目录。记住界面几何的 `QSettings` 是第四个独立存储。

`config.toml` 是启动默认值的**唯一外部来源**，随包发布，包含 13 个键。查找顺序：

1. 可执行文件旁的 `config.toml`——打包后放在 exe 旁边即可改参数，无需重新构建
2. CMake 安装到可执行文件旁的副本（`install(FILES config.toml DESTINATION .)`）
3. 从源码运行时的仓库根目录（`paths::resolve_asset_path`，锚定 `COTCHER_ASSET_DIR`）

三者都未命中时，使用 `config.cpp` 内置的 `default_app_config()`。键缺失、拼写错误或超出范围时会回退到同名默认值，不会抛出异常。界面中修改的参数仅对当前运行生效，**绝不会写回**该文件。

| 键                             | 表      | 范围        | 默认值 | 说明                                            |
| ------------------------------ | ------- | ----------- | ------ | ----------------------------------------------- |
| similarity_threshold           | matcher | 0.01 ~ 1.00 | 0.8    | 相似度阈值，比例值（界面显示百分比，0.8 = 80%） |
| time_threshold                 | matcher | 1 ~ 60      | 20.0   | 搜索超时，秒                                    |
| chunk_size                     | matcher | 50 ~ 2000   | 100    | 文本 B 的分块阈值，字符                         |
| candidate_window_width_percent | matcher | 50 ~ 200    | 100    | 候选窗口宽度缩放，整数百分比；100 表示不缩放    |
| auto_paste_enabled             | ui      | boolean     | false  | 启动时是否勾选自动粘贴                          |
| always_on_top                  | ui      | boolean     | true   | 启动时是否勾选窗口置顶                          |
| width                          | window  | 200 ~ 10000 | 500    | 窗口初始宽度，像素                              |
| height                         | window  | 200 ~ 10000 | 750    | 窗口初始高度，像素                              |
| min_width                      | window  | 100 ~ 10000 | 380    | 最小窗口宽度；更大时退化为 `width`              |
| min_height                     | window  | 100 ~ 10000 | 550    | 最小窗口高度；更大时退化为 `height`             |
| right_margin                   | window  | 0 ~ 500     | 24     | 距屏幕右边缘的距离，像素                        |
| clipboard_poll_interval        | runtime | 50 ~ 60000  | 500    | 剪贴板轮询间隔，毫秒                            |
| match_debounce                 | runtime | 1 ~ 60000   | 500    | 匹配防抖延迟，毫秒                              |

`similarity_threshold` 是比例而非百分比：`0.8` 对应界面的 `80%`，而 `80` 会被钳制为 `1.00` 并写日志，不会静默转换。`min_width` / `min_height` 是退化而非钳制：大于 `width` / `height` 的值由后者胜出。布尔键严格按 TOML 类型读取——整数不能代替布尔值。

`config.toml` 与 `config.cpp` 中的 `default_app_config()` 是两处并行的默认值来源，必须保持一致——有测试断言两者相等。

### 3.1 匹配器调参文件

算法的数值旋钮（窗口比例、步长、门控、权重、标点集合等）放在 **`config/`** 下的两个 TOML 文件中，通过 `params.cpp` 暴露；后者以同名大写标识符对外提供每个值，使 `matcher.cpp` 及其调用方无需改动：

- `config/defaults.toml`——加载器构建 `default_params()` 的**基线**。这些数字不再在 C++ 中内联，因此该文件被视为必备基础设施：缺失或格式错误时，`params.cpp` 会记录失败并抛出异常，而不是让应用在不完整数值下匹配。忘记打包它的构建必须显式失败。
- `config/matcher.toml`——叠加在基线之上的**覆盖项**。发布时为空（无覆盖）。要调某个旋钮，只需在此添加对应 section 和键；合法取值以基线为准。

覆盖项的查找方式与 `config.toml` 相同：部署版本中 `<exe>/config/` 下的副本优先（因此发布后的应用无需重新构建即可重新调参），否则使用由 `paths::resolve_asset_path` 解析出的仓库 `config/`。若覆盖文件缺失、格式错误或某个值类型不对，该键回退到基线值，拒绝原因写入 `cotcher.log`；覆盖项永不抛异常。

合并刻意保持严格：只有形状与基线相同的覆盖才会被接受，`bool` 绝不代替 `int` 或 `float`，基线为 `float` 时整数会提升为 `float`，单字符列表值（撇号形式）拒绝空条目或多字符条目。`tests/test_params.cpp` 固定了这些行为，并断言 `config/defaults.toml` 是 `default_params()` 的来源，以及发布时的覆盖文件不引入未知键。

## 4. 打包方法

打包由 CMake 的 `package` 目标驱动：CPack 负责生成归档，并在安装阶段调用 `windeployqt`／`macdeployqt` 部署 Qt 运行时。

Windows（MSYS2 UCRT64 shell）：

```bash
pacman -S mingw-w64-ucrt-x86_64-{gcc,cmake,ninja,qt6-base,tomlplusplus,catch}
cmake --preset windows-ucrt64
cmake --build --preset windows-ucrt64 --target package
```

macOS（Homebrew）：

```bash
brew install cmake ninja qt tomlplusplus catch2
cmake --preset macos-arm64
cmake --build --preset macos-arm64 --target package
```

CMake 构建三个目标：`cotcher_core`（不依赖 Qt 的算法静态库）、`cotcher`（Qt Widgets 可执行文件）和 `cotcher_pack`（承载可测试打包逻辑的小型 CLI）。`package` 目标的安装规则依次：

1. 安装 `cotcher`、`config.toml` 以及 `config/` 和 `assets/` 目录；macOS 上放入 `cotcher.app/Contents/Resources`，其他平台放在可执行文件旁
2. 运行 `windeployqt`／`macdeployqt` 部署 Qt 运行时；Windows 还需从编译器 bin 目录复制 MinGW 运行时 DLL
3. 裁剪 ICU 数据 DLL（仅 Windows）
4. 写入作者签名（macOS plist）；Windows 代码签名默认关闭，需显式启用
5. 运行 `cotcher_pack clean-dist` 冗余检查与 `cotcher_pack analyze` 体积报告

任一步失败都会以非零状态退出。

产物位于 `build/<platform>/dist/`：

| 平台 | 产物 | 生成器 |
| --- | --- | --- |
| Windows | `cotcher-windows.zip` | CPack ZIP |
| macOS | `cotcher-macos.dmg` | CPack DragNDrop |
| Linux | `cotcher-linux.tar.gz` | CPack TGZ |

`rapidfuzz-cpp` 由 CMake 通过 `FetchContent` 拉取并固定在 v3.4.0，无需单独安装。

## 5. 测试

每一层都有位于 `tests/` 下的回归测试，使用 Catch2 3：

```bash
ctest --preset windows-ucrt64
```

共 140 个用例，全部通过。不依赖 Qt 的核心套件只链接 `cotcher_core`：

| 套件                  | 用例数 | 覆盖内容                                                                                     |
| --------------------- | ------ | -------------------------------------------------------------------------------------------- |
| `test_config.cpp`     | 32     | 默认值、范围钳制、类型回退、日志输出、配置／日志查找顺序                                     |
| `test_params.cpp`     | 31     | 匹配器调参加载：基线来源、逐键覆盖合并、范围守卫与回退                                       |
| `test_matcher.cpp`    | 32     | 分块匹配位置推进、重复内容、窗口计划与搜索位置断言                                           |
| `test_controller.cpp` | 8      | 结果判定与四条状态栏分支                                                                     |
| `test_encoding.cpp`   | 6      | 参考文件解码阶梯：UTF-8 BOM、GB18030、UTF-16、有损回退                                       |
| `test_smoke.cpp`      | 3      | 文本工具与高亮词元提取                                                                       |
| `test_contract.cpp`   | 1      | 跨语言基准：由 C++ 夹具生成器重新生成的 38 个匹配器用例                                      |
| `test_packaging.cpp`  | 22     | 分发辅助函数（体积统计、冗余清理）、环境变量开关、shell 守卫、签名门控、ICU 白名单与 PE 截取 |

`test_clipboard.cpp`（5 个用例）是例外：剪贴板抑制状态机需要 Qt（`QObject`/`QTimer`）但不需要 `QApplication`，因此单独构建为链接 `Qt6::Widgets` 的 `cotcher_ui_tests` 可执行文件。它无需显示器也能运行。

核心套件完全不需要 Qt——`cotcher_core` 是不依赖 Qt 的普通静态库，因此可在未安装 Qt 的主机上运行。

- `test_config.cpp` 覆盖默认值、范围钳制、类型回退、日志输出，以及 `config.toml` / `cotcher.log` 的查找顺序（可执行文件旁 → 资源目录 → 内置默认值）
- `test_params.cpp` 覆盖匹配器调参加载：`config/defaults.toml` 是 `default_params()` 的来源，基线文件缺失或格式错误时加载器抛异常；`config/matcher.toml` 覆盖逐键合并，整文件／整节／逐键回退到基线，`bool` 不能代替数值键，基线为 `float` 时 `int` 会提升，发布时的覆盖不引入未知键，部署后优先查找 `<exe>/config/` 下的副本
- `test_encoding.cpp` 覆盖参考文件解码阶梯：带与不带 BOM 的 UTF-8、GB18030、带 BOM 的 UTF-16，以及针对不可解码字节的有损兜底。每种支持的编码都解码为相同文本，因此中文 Windows 编辑器写出的文件仍能作为文本 A 加载
- `test_clipboard.cpp` 覆盖自我复制抑制状态机（一次性消费、超时清除、内容不匹配时保持待命）与轮询间隔下限
- `test_matcher.cpp` 覆盖分块匹配位置推进与重复内容场景，包括均匀重复场景：精确子串快速路径返回最早出现位置，因此遍历从开头开始，后续分块保留搜索空间。该套件同时保留黑盒层与白盒层（窗口计划与搜索位置断言）
- `test_controller.cpp` 覆盖结果判定与四条状态栏分支（自动粘贴成功、失败、未启用、未命中）。`MatchController` 以可调用对象接收两个副作用，测试可替换为记录器；另有一条断言固定控制器不携带实例状态
- `test_packaging.cpp` 覆盖分发辅助函数（体积统计与冗余清理）、环境变量解析、图标查找、签名门控，以及 ICU 裁剪逻辑（白名单保留／丢弃判定、删除列表的补集、合成 PE 截取解析器）。辅助函数接受可注入钩子（平台、环境、工具发现、删除、子进程执行），因此测试只固定所需部分，并把清理指向临时目录
- `test_contract.cpp` 回放一份 38 用例基准（`tests/fixtures/contract.toml`），由 `src/gen_contract_fixtures.cpp` 从 C++ `TextMatcher` 重新生成，将算法的数值输出锁定到原始 Python 实现

分块诊断有个值得注意的陷阱：`CHUNK_SIZES` 必须全部小于 `len(TARGET)`，否则测试会退化为单块并悄悄停止覆盖分块路径；断言状态栏报告中出现 `chunks:` 是分块真正运行的唯一可观察证据。

供 GUI 手动运行的是一组配对夹具：`tests/fixtures/reference.txt`（2 186 字符、七段）和 `tests/fixtures/input.txt`（1 861 字符，约为文本 A 的 85%）——即首段之后的六段，其中四处短语经过编辑。把前者加载为参考文本、后者粘贴为文本 B；在默认设置（80%、分块 100）下，运行报告约 97% 相似度、跨 19 个分块，并恢复出从偏移 301 开始的片段。这些编辑是刻意的：逐字复制会高亮每个词，无法检验高亮器。尽管仓库全局忽略 `*.txt`，这两个文件仍被纳入版本控制。
