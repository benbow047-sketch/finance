# 非固定资产验收单工具

Windows 桌面工具。它在本机识别发票 PDF，按含税金额填写海南大学非固定资产验收单，并导出一页可编辑的 Word 文件。

## 安装和使用

1. 在 [Releases](https://github.com/benbow047-sketch/finance/releases) 下载 Windows 安装程序并双击安装。安装后从开始菜单打开「非固定资产验收单工具」。
2. 选择发票归档路径和验收单保存路径，填写本次经费来源，再选择一张或多张 PDF。
3. 核对识别结果，填写报销人姓名和编号。发票按 `姓名_金额_编号.pdf` 归档。生成的 Word 存到独立的验收单目录。

选中多份 PDF 后，主窗口会按导入顺序显示编号页签。用左右箭头或滚动条浏览，每张票的编辑内容和出单状态都保留在对应页签。上方显示本批含税合计。

主窗口可点页签右侧的「×」移除对应发票，或用「清空本批」移除全部页签。「发票台账」里的「移除所选记录」会从台账汇总中扣除选中的票。可用 Ctrl 或 Shift 多选，或按 Ctrl+A 选中当前筛选结果。这些操作都保留已归档的 PDF 和 Word。

打开「发票台账」可按开票日期、经费来源和状态筛选，查看已核对金额、待核对金额和含税总额。导出的 Excel 包含项目汇总和发票明细。确认金额或生成 Word 后，金额会进入已核对小计。可用原 PDF 补录历史发票。

工具按可识别的发票号码和 PDF 内容查重。重复导入的发票只计入汇总一次。台账数据库保存在本机，并在安装版升级时沿用。

安装版需要 64 位 Windows 和 Microsoft Word。安装包已包含 PDFium 渲染引擎和 OCR 组件，在本机处理发票时无需安装 Codex 或联网。

## 从源码运行

使用带 Tcl/Tk 的 Windows 64 位 Python 3.12，在 PowerShell 中运行以下命令。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe app.py
```

## 构建安装程序

用完整的 Windows 64 位 CPython 3.12 解释器运行构建脚本。脚本会准备 OCR 依赖，并用 Windows 自带的 .NET Framework C# 编译器生成安装程序和便携 ZIP，文件写入 `dist`。

```powershell
.\build.ps1 -Python "C:\Python312\python.exe"
```
