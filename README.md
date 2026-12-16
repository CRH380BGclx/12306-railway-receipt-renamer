# 中国铁路12306铁路发票改名助手

Windows 图形工具，可批量重命名铁路电子客票的 PDF 和 OFD 文件。程序在本机读取票面，以乘车日期、开车时间、车次、站点和席别生成文件名。

`2026年01月21日11：15开 G1688福州南站-福州站 二等座.pdf`

## 下载和运行

从 GitHub Releases 下载 Windows x64 的 ZIP 包。解压整个文件夹后，双击 `启动.cmd`，无需另装 Python。[下载页](https://github.com/CRH380BGclx/12306-railway-receipt-renamer/releases/latest)

### 从源码运行

在 Windows 10 或 11 上安装 Python 3.12 或 3.13，再从仓库目录执行以下 PowerShell 命令。

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\pythonw.exe launcher.py
```

如果需要排查启动错误，可用 `.\.venv\Scripts\python.exe launcher.py` 启动。程序也会将运行日志保存在 `%LOCALAPPDATA%\RailwayReceiptRenamer\logs`。

## 使用

1. 点击「选择文件夹」，按需勾选「包含子文件夹」。
2. 核对预览后点击「一键改名」。同名 PDF 和 OFD 会同步处理，重名时自动添加序号。
3. 如需还原，在同一文件夹点击「撤销 / 恢复」。请保留文件夹里的 `.railway_rename_history` 目录。

支持一页一张、带文字层的铁路电子客票，也支持独立 PDF 或 OFD。普通电子发票、扫描件和无法识别的其他版式会显示为「已跳过」。

## 测试与打包

```powershell
.\.venv\Scripts\python.exe -m unittest -v test_core test_app
.\build.ps1
```

请在 Windows x64 上用 Python 官方完整安装版执行打包脚本。生成的 ZIP 位于 `dist\`，包含程序和 Python 运行环境。

PDF 文字提取使用 [PyMuPDF](https://github.com/pymupdf/PyMuPDF)。PyMuPDF 由 Artifex 以 GNU AGPL v3 或商业许可提供。
