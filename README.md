# 日中实时字幕 · JP→ZH Live Captions

把电脑里播放的**日语**实时翻译成**中文字幕**，显示在一个可以随意拉伸、置顶的窗口里。
适用于 Teams、Zoom、Google Meet、网页视频等任何有声音的场景，不需要会议软件提供字幕或翻译功能。

*Real-time Japanese → Simplified Chinese captions for anything playing on a Windows 11 PC.*

## 工作原理

```
电脑播放的声音 ──► Windows 11「实时辅助字幕」(本机识别日语)
                         │  UI Automation 读取文字
                         ▼
                 断句（。？！/ 停顿）──► Google 或 Azure 翻译 ──► 字幕窗口
```

- 语音识别由 Windows 自带的实时辅助字幕（Live Captions）在本机完成，**声音不会离开电脑**。
- 识别出的**日语文字**会发送给你选择的翻译服务（Google Cloud Translation 或 Azure Translator）。用于公司会议前，请确认这符合所在单位的规定。

## 下载与使用

到 [Releases](../../releases) 下载：

| 包 | 说明 |
| --- | --- |
| `jp-zh-captions-*-windows-x64-full.zip` | 自带 Python，解压后双击 `开始字幕.cmd` 即可（约 28 MB） |
| `jp-zh-captions-*-windows-lite.zip` | 只有程序本身，需要电脑已安装 Python 3.11+，首次运行自动准备环境 |

要求：Windows 11 22H2 或更新版本，且「实时辅助字幕」已安装日语语言包。

第一次使用：

1. 按 `Win + Ctrl + L` 打开实时辅助字幕 → 齿轮 → 语言 → 日语（日本），按提示下载语音包；「包含麦克风音频」保持关闭。
2. 准备翻译 API 密钥（二选一）：
   - **Google**：在 [Cloud Console](https://console.cloud.google.com/apis/library/translate.googleapis.com) 启用 Cloud Translation API，在[凭据](https://console.cloud.google.com/apis/credentials)创建 API 密钥（建议限制为仅该 API）。每月前 50 万字符免费。
   - **Azure**：创建 [Translator 资源](https://portal.azure.com/#create/Microsoft.CognitiveServicesTextTranslation)，定价层选 Free F0（每月 200 万字符免费），记下密钥和区域。
3. 双击 `开始字幕.cmd` → 选择翻译服务 → 「API 密钥」填入 → 「测试翻译」→ 「开始字幕」。

点「停止字幕」后，用「导出对照」可以把这一轮保存成中日对照的 `.txt`（带时间）。记录只在内存里，不导出就不会写入硬盘。

密钥保存在当前用户的 Windows 凭据管理器中，不会写入任何文件。详细说明和常见问题见 [packaging/使用说明.txt](packaging/使用说明.txt)。

### 控制费用（Google）

Google 的预算提醒只发邮件不会停用。想硬性封顶，可以在 [配额页面](https://console.cloud.google.com/apis/api/translate.googleapis.com/quotas) 把 `v2 and v3 general model characters per day` 改小，例如 17,700（每月约 55 万字符，免费额度外最多约 1 美元）。超出后工具会提示 429，次日恢复。

## 从源码运行 / 打包

```bash
# 直接运行（Windows，需 Python 3.11+）
cd src
py -3 -m pip install -r requirements.txt
py -3 app.py

# 模拟测试（任何系统，不需要 Windows 或网络）
python3 -m unittest discover tests

# 打包（Windows / macOS / Linux 均可，只用标准库）
python3 scripts/build_lite.py   # dist/jp-zh-captions-<版本>-windows-lite.zip
python3 scripts/build_full.py   # dist/jp-zh-captions-<版本>-windows-x64-full.zip，下载并校验 python-build-standalone
```

| 文件 | 作用 |
| --- | --- |
| `src/app.py` | 字幕窗口（Tkinter），设置保存在 `HKCU\Software\TeamsCC` |
| `src/livecaptions.py` | 启动/隐藏实时辅助字幕，通过 UI Automation 读取 `CaptionsTextBlock` |
| `src/segmenter.py` | 把滚动、会被修正的字幕文本按位置对齐切成句子，决定何时翻译；启动前已在屏幕上的内容不会发送 |
| `src/board.py` | 屏幕上的字幕行和待翻译队列（清空、停止、积压上限） |
| `src/transcript.py` | 把一轮字幕整理成中日对照文本，供导出 |
| `src/view.py` | 字幕显示区：只更新有变化的行，自动跟随最新字幕，向上翻看时保持位置 |
| `src/translator.py` | Google / Azure 翻译请求 |
| `src/credentials.py` | Windows 凭据管理器读写 |
| `packaging/start.cmd` | 两种包共用的启动脚本（打包后名为 `开始字幕.cmd`） |
| `extension/` | 早期的 Chrome 扩展版本（Chrome 内置识别 + 翻译），已不再维护 |

## 已知限制

- 依赖实时辅助字幕的界面结构，Windows 更新后若控件 ID 变化需要更新 `livecaptions.py`。
- 识别质量取决于实时辅助字幕；音乐、歌声效果较差。

## 致谢

读取实时辅助字幕的思路参考了 [LiveCaptions-Translator](https://github.com/SakiRinn/LiveCaptions-Translator)（Apache-2.0）。完整版附带的第三方软件见 [packaging/THIRD-PARTY-NOTICES.txt](packaging/THIRD-PARTY-NOTICES.txt)。

## 许可证

[MIT](LICENSE)

## 示例

<img width="1338" height="843" alt="8b653e3d43c8bfb5a5cbbb321f24102c" src="https://github.com/user-attachments/assets/544c8137-7094-434b-8031-52adf284faa9" />

