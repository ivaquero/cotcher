# Cotcher

Cotcher（Copy-and-Matcher）是一个文本匹配自动化程序，用于匹配剪切板中的文本。

## 工作流程

1. 指定搜索文本文件，将其内容标记为文本A
2. Ctrl/Cmd+C 触发监听系统剪切板，将剪切板内容标记为文本B
3. 在文本A中搜索与文本B相似度最高的片段，标记为文本C
   - 文本C的长度应为文本B长度的±10%
   - 记录搜索匹配用时，单位秒，用时超过时间阈值，显示“无匹配文本”
4. 比较相似度>相似度阈值
   - 当相似度>=相似度阈值时
     - 显示文本C，并以红色高亮文本C和文本B相同的单词
     - 显示文本C和文本B的相似度（百分比）
   - 当相似度<相似度阈值时， 显示无“无匹配文本”

## 代码要求

- 使用 uv 管理工程
- 只允许使用如下第三方包
  - pyside6-essentials
  - rapidfuzz
- GUI
  - 能选择搜索的目标文本路径（文本A路径）
    - 默认值为 app 所在目录
    - 记忆上一次目录
  - 能调整相似度阈值，默认值为80%
  - 能调整搜索匹配用时间阈值，默认值为5秒
  - 显示搜索匹配用时，单位秒
  - 实时显示系统剪切板文本
- 打包发布
  - 使用 PyInstaller 打包
  - Windows：生成.zip
  - MacOS：生成.dmg
  - Linux：生成.tar.gz 包

## 安装和运行

### 环境设置

```bash
# 使用 uv 创建虚拟环境
uv venv

# 激活虚拟环境
source .venv/bin/activate  # Linux/Mac
# 或者在 Windows 上:
# .venv\Scripts\activate

# 安装依赖
uv pip install -e .
```

### 运行程序

```bash
python main.py
```

## Windows 数字签名（signtool）

构建脚本支持在 Windows 下用 `signtool` 对 `dist/cotcher.exe` 做 Authenticode 签名。

1. 启用签名开关：`COTCHER_WINDOWS_SIGN=1`
2. 指定证书（两种方式任选其一）
   - 证书文件：`WINDOWS_SIGN_CERT_FILE`（可选密码：`WINDOWS_SIGN_CERT_PASSWORD`）
   - 证书指纹：`WINDOWS_SIGN_CERT_SHA1`
3. 可选：`WINDOWS_SIGNTOOL_PATH`（默认使用 `signtool`）
4. 可选：`WINDOWS_SIGN_TIMESTAMP_URL`（默认 `http://timestamp.digicert.com`）

PowerShell 示例：

```powershell
$env:COTCHER_WINDOWS_SIGN = "1"
$env:WINDOWS_SIGN_CERT_FILE = "C:\cert\cotcher.pfx"
$env:WINDOWS_SIGN_CERT_PASSWORD = "your-password"
python .\build.py
```

签名失败时，构建会直接失败并输出 `signtool` 错误信息。

## macOS 应用图标（.app）

`build.py` 会在 macOS 下自动将 `assets/icon.svg` 转换为 `assets/icon.icns`，并通过 PyInstaller 的 `--icon` 参数注入到 `.app`。

依赖系统工具：`rsvg-convert`、`iconutil`。

如果图标缺失、图标工具缺失或转换失败，则不传 `--icon`，回退到 PyInstaller 默认 macOS 图标。

## Windows 可执行文件图标（.exe）

`build.py` 在 Windows 下会为 `cotcher.exe` 注入 `assets/icon.ico`。

- 若 `assets/icon.ico` 已存在，将直接用于 `--icon`。
- 若缺失，则不传 `--icon`，回退到 PyInstaller 默认 Windows 图标。
