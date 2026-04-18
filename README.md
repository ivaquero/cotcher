# Cotcher

Cotcher（Copy-and-Matcher）是一个文本匹配自动化程序，用于匹配剪切板中的文本。

## 工作流程

1. 指定搜索文本文件，将其内容标记为文本A
2. 监听系统剪切板，将剪切板内容标记为文本B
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
  - pyqt6
  - rapidfuzz
- GUI
  - 能选择搜索的目标文本路径（文本A路径）
    - 默认值为 app 所在目录
    - 记忆上一次目录
  - 能调整相似度阈值，默认值为80%
  - 能调整搜索匹配用时间阈值，默认值为15秒
  - 能调整是否自动复制文本C到剪切板
    - 否时，显示复制文本C按钮
    - 是时，隐藏复制文本C按钮
  - 显示搜索匹配用时，单位秒
  - 实时显示系统剪切板文本
- 打包发布
  - 使用 pyinstaller 打包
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

### 打包发布

#### Windows

```bash
# 安装打包工具
uv pip install pyinstaller

# 打包为单个可执行文件
pyinstaller --onefile --windowed main.py
```

#### MacOS

```bash
# 安装打包工具
uv pip install pyinstaller

# 打包为应用
pyinstaller --onefile --windowed main.py

# 或者创建 .app 包
pyinstaller --onefile --windowed --osx-bundle-identifier com.cotcher.app main.py
```

## 使用说明

1. 启动程序后，点击"选择文件"按钮选择目标文本文件（文本A）
2. 程序会自动监听系统剪切板的变化
3. 当剪切板内容发生变化时，程序会自动在文本A中搜索最相似的片段
4. 如果相似度达到设定的阈值（默认80%），匹配的文本C会自动复制到剪切板
5. 界面会实时显示匹配结果、相似度和相同部分（红色高亮）

## 注意事项

- 文本C的长度会控制在文本B长度的±10%范围内
- 相似度计算使用 rapidfuzz 库的模糊匹配算法
- 程序会持续监控剪切板，直到关闭程序
