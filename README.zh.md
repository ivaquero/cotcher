# Cotcher

Cotcher（Copy-and-Matcher）是一款由剪贴板驱动的文本匹配工具。它监视系统剪贴板，在参考文本文件中找出与你复制的内容最相近的段落，并以高亮显示两者共有的词语。

项目使用 C++20 与 Qt 6 Widgets（界面）、rapidfuzz-cpp（模糊匹配）和 tomlplusplus（配置）构建；CMake 负责构建，CPack 配合 `windeployqt`／`macdeployqt` 完成打包。

**第一次使用 Cotcher？** 请从[快速开始](#快速开始)和[使用 Cotcher](#使用-cotcher)读起。想了解内部实现，请参阅[设计说明](docs/design.md)（英文）和[开发文档](docs/development.md)（英文）。

[English README](README.md)

## 它能做什么

- 在任意应用中复制文本即可，无需手动粘贴；Cotcher 会监视剪贴板并自动搜索
- 两阶段搜索（粗筛 + 精修）在参考文本中定位最佳匹配段落
- 共有的英文单词以红色粗体高亮显示，相似度与耗时实时展示
- 低于阈值、超时或输入为空时给出明确的未匹配提示，绝不返回误导性结果
- 匹配成功后将结果写回剪贴板；启用**自动粘贴**后可向活动窗口注入 Ctrl/Cmd+V
- 相似度、超时时间、分块大小与候选窗口宽度均可在界面中调整

## 快速开始

### 安装

```powershell
# 已安装 Scoop 可跳过此行
irm get.scoop.sh | iex

scoop bucket add extras-cn https://github.com/Scoopforge/Extras-Plus
scoop install clouck
```

### 构建与运行

算法核心是不依赖 Qt 的 C++ 代码；图形界面外壳基于 Qt 6 Widgets。依赖由各平台包管理器提供——Windows 使用 MSYS2（UCRT64），macOS 使用 Homebrew——构建由 CMake 驱动。

Windows（MSYS2 UCRT64 shell）：

```bash
pacman -S mingw-w64-ucrt-x86_64-{gcc,cmake,ninja,qt6-base,tomlplusplus,catch}
cmake --preset windows-ucrt64
cmake --build --preset windows-ucrt64
./build/windows/cotcher.exe
```

macOS（Homebrew）：

```bash
brew install cmake ninja qt tomlplusplus catch2
cmake --preset macos-arm64
cmake --build --preset macos-arm64
open build/macos/cotcher.app
```

`rapidfuzz-cpp` 由 CMake 通过 `FetchContent` 拉取并固定在 v3.4.0，无需单独安装。如需构建独立安装包，请参阅[打包](#打包)。

## 使用 Cotcher

1. **选择参考文件。** 点击参考文件一栏，选择一个 `.txt` 或 `.md` 文件。其全部内容即文本 A。程序会记住上次使用的目录。
2. **在任意应用中复制文本。** 剪贴板监视器将复制到的内容作为文本 B，经短暂防抖后触发匹配。你也可以把文本粘贴到「输入文本」面板，然后点击**立即匹配**。
3. **查看结果。** 「匹配结果」面板显示文本 C，其中共有的英文单词以红色粗体标出。匹配成功时还会显示相似度百分比与耗时；否则面板显示 `No sufficiently similar match found`。
4. **粘贴结果。** 匹配成功后，文本 C 会被写入剪贴板。若启用了**自动粘贴**且当前活动窗口不是 Cotcher，程序会自动向该窗口注入 Ctrl/Cmd+V；若 Cotcher 自身拥有焦点，则只写入剪贴板。

窗口默认停靠在屏幕右侧边缘。**窗口置顶**、参数行，以及输入区与结果区之间可拖动的分隔条均可在界面中直接调整。界面中修改的匹配参数仅对当前运行生效，不会保存。

进程内的完整流程（剪贴板轮询、防抖、分块与结果判定）见[执行模型](docs/design.md#2-execution-model)（英文）。

## 配置

启动默认值来自项目根目录的 `config.toml`，这是唯一面向用户的默认值来源。该文件包含 13 个配置项，覆盖相似度阈值、超时时间、分块大小、窗口宽度系数、窗口几何、剪贴板轮询间隔与匹配防抖。

若要在不重新打包的情况下修改参数，可将 `config.toml` 放在可执行文件旁边，它会覆盖包内附带的副本。配置项缺失、拼写错误或超出范围时会回退到内置默认值并写入日志，不会抛出异常。

算法层面的调参独立于上述文件，位于 `config/` 目录（`defaults.toml` 为基线，可选的 `matcher.toml` 用于覆盖）。完整的配置项表格及取值范围、三组名称相近的配置入口，以及 `cotcher.log` 日志说明，见[配置参考](docs/development.md#1-configuration-reference)（英文）与[日志](docs/development.md#2-logging)（英文）。

## 打包

```bash
cmake --build --preset windows-ucrt64 --target package   # Windows
cmake --build --preset macos-arm64 --target package      # macOS
```

CPack 会安装可执行文件、`config.toml`、`config/` 与 `assets/` 目录，调用 `windeployqt`／`macdeployqt` 打包 Qt 运行时，写入作者签名与可选的 Windows 代码签名，然后执行分发目录冗余检查与体积报告。产物位于 `build/<平台>/dist/` 下，分别为 `cotcher-windows.zip`、`cotcher-macos.dmg` 或 `cotcher-linux.tar.gz`。签名变量、图标处理与 CI 流程见[打包、签名与发布](docs/development.md#3-packaging-signing-and-release)（英文）。

## 测试

```bash
ctest --preset windows-ucrt64
```

核心与界面两套测试共有 140 个 Catch2 用例，全部通过，覆盖配置层、匹配器调参加载、文本解码、匹配算法、结果判定、剪贴板自我复制抑制状态机、打包辅助函数，以及一份跨语言契约基准。核心测试不需要 Qt；用例分解与单独运行方式见[测试](docs/development.md#4-tests)（英文）。

## 文档

- [README.md](README.md) —— 项目功能、运行与使用方式（英文）
- [README.zh.md](README.zh.md) —— 本文件
- [docs/design.md](docs/design.md) —— 模块分层、执行模型、匹配算法、剪贴板状态机、自动粘贴与界面内部实现（英文）
- [docs/development.md](docs/development.md) —— 配置参考、日志、打包／发布流程与测试网络（英文）

## 许可证

GNU General Public License v3.0，完整文本见 `LICENSE`。
