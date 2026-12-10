# 智阅卡 · 答题卡自动批阅工具

面向教师日常作业、随堂小测与考试的本地 / 局域网单机版答题卡自动批阅系统。支持**不固定版式试卷快速框选标定**、**电脑批量导入图片/多页 PDF**、**同一 Wi-Fi 手机扫码连拍上传**、**红卡抗蓝笔与轻涂检测**、**手写姓名 OCR 匹配班级花名册**，以及**Gemini / OpenAI 兼容视觉大模型双引擎校验**。

---

## 跨电脑安装与启动指南

仓库已内置打包好的前端静态资源（`frontend/dist/`），在另一台电脑上使用**无需安装 Node.js**，只需安装 **Python 3.11+** 即可运行。

### 方式 A：Windows 电脑（最简单）

1. 安装 [Python 3.11 或 3.12](https://www.python.org/downloads/)（安装时务必勾选 **Add python.exe to PATH**）。
2. 克隆或下载本仓库压缩包并解压：
   ```bat
   git clone https://github.com/tingzhang5/answer-sheet-grader.git
   cd answer-sheet-grader
   ```
3. **直接双击 `start.bat`**（首次运行会自动创建 `.venv` 并安装所需 Python 依赖，随后自动启动服务并在浏览器打开工作台）。

### 方式 B：macOS / Linux 电脑

1. 克隆仓库并安装 Python 依赖（Python 3.11+）：
   ```bash
   git clone https://github.com/tingzhang5/answer-sheet-grader.git
   cd answer-sheet-grader
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
   ```
2. 启动服务（自动打开浏览器，重复运行不报错）：
   ```bash
   .venv/bin/python -m backend.run
   ```
3. 如需停止后台运行中的服务（Linux）：
   ```bash
   .venv/bin/python -m backend.run --stop
   ```

> **麒麟系统（Kylin OS）提示**：系统安全机制 `kysec` 可能会拦截直接运行 `.sh` 脚本（报 `KYSEC: 权限不够`），建议统一使用上方的 `.venv/bin/python -m backend.run` 命令启动。

### 访问地址
- 电脑端：`http://127.0.0.1:8000`
- 手机扫码：在批阅批次页面点击「手机扫码拍照」，确保手机与电脑连接在同一 Wi-Fi 下即可直接拍照回传。

### 方式 C：纯网页单文件版（免安装 Python）

如果另一台电脑不想安装 Python 环境，可以直接使用仓库根目录的单文件网页版 **`智阅卡-单文件网页版.html`**：
- **极简运行**：直接双击 `智阅卡-单文件网页版.html` 在浏览器中打开即可使用（数据保存在本机浏览器 `IndexedDB`，支持导出/导入 `.json` 全量备份迁移）。
- **核心能力**：内置红卡抗蓝笔 OMR（含分块微偏移配准、中心加权与轻涂自适应）、`OpenCV.js` 自动纠偏 + **手动 4 点透视校正兜底**（支持 2.5x 放大镜与 90° 旋转）、可打印标准答题卡生成器、多页 PDF/摄像头拍照批阅、Excel/ZIP 导出及可选视觉大模型双引擎校验。

---

## 主要功能

1. **班级花名册**：支持多班级管理、粘贴名单批量导入与 `.xlsx`/`.csv` 导入。
2. **模板标定（1 分钟完成）**：上传空白试卷（图片或 PDF），拖拽框选涂卡区块与手写姓名区，支持**一键复制区块（自动顺延题号）**及连敲录入标准答案。
3. **自动批阅与异常复核**：
   - 自动透视纠偏，兼容手机斜拍、阴影、红卡印刷底纹与蓝/黑水笔、2B 铅笔涂抹；
   - 自动标出偏浅、多涂、擦除不清、未涂及姓名待确认试卷，支持键盘 `A/B/C/D/X` 快捷键极速复核。
4. **双引擎 AI 校验（可选）**：在「AI 与系统设置」中选配 Gemini 原生接口或 OpenAI 兼容视觉接口（如通义千问 `qwen-vl-max`、`gpt-4o-mini`），无 API Key 时 100% 本地免费离线运行。
5. **练习册 / 手写试卷 AI 全题型直批（新增，网页版与本地版同步支持）**：
   - 新建模板时选择「练习册 / 手写试卷 AI 直批」，无需上传空白卷与画框；
   - 支持**拍照识别参考答案页一键提取答案**、手动/粘贴全题型答案与采分点；
   - 自动识别括号手写字母、**涂改划改后的最终选项**、忽略题干阅读下划线，并支持填空题与材料简答题按采分点给分、生成评语及原图坐标红绿标注（支持人工改分复核）。
6. **学情分析与导出**：自动生成缺交名单、分数段分布、高频错题排行、2 页式 `.xlsx` 成绩报表及带红绿批改标记与总分的整班卷面图 ZIP 包。

---

## 二次开发（修改前端页面时才需要）

```bash
cd frontend
npm install
npm run build
```

构建产物会输出到 `frontend/dist/`，由后端 FastAPI 单端口统一托管。
