# screen_guard 待办事项（TODO）

这份文件记录**尚未实现、需要后续排期完成**的优化项，按优先级排列。

与另外两份文档的分工：

- `README.md`：怎么装、怎么跑、出问题怎么排查。
- `PARAMETERS.md`：**现有**参数各是什么意思、什么症状调哪个。
- `TODO.md`（本文件）：**还没有**的功能，想加的话要动哪些地方。

> 完成一项就把它移到文末的「已完成」区，或直接删掉。

---

## P0 · 切换目标程序可配置化（去掉 idea_exe 硬编码）

### 1. 为什么要做

程序目前把「要切到前台的窗口」**写死为 IntelliJ IDEA**，从进程名、选窗打分、启动路径搜索到日志文案，全都是 IDEA。

想换成别的程序（VS Code、浏览器、公司内部系统、记事本……）时，只能改代码、重新打包，体验上不成立。

**目标**：在 `config.json` 里配一段目标程序信息，就能把任意程序切到前台，不改代码、不重新打包。

### 2. 现状：硬编码在哪些地方

| 文件 | 位置 | 写死的什么 |
| --- | --- | --- |
| `screen_guard/winwin.py` | 第 18 行 | `IDEA_PROCESS_NAMES = ("idea64.exe", "idea.exe")` |
| `screen_guard/winwin.py` | `_match_idea_window()`（约 335 行） | 选窗打分：按进程名命中 +100、标题命中 +20，主窗口类名加分靠 `is_main_frame_class()` |
| `screen_guard/winwin.py` | `is_main_frame_class()`（108 行） | 认的是 Java 系主窗口类名（`SunAwtFrame` 等） |
| `screen_guard/winwin.py` | `find_idea_processes()`（206 行） | 按 `idea64.exe` / `idea.exe` 找进程 |
| `screen_guard/winwin.py` | `launch_program()` + `find_idea_exe()`（574 / 657 行） | 满盘搜索 IDEA 安装路径，模式串写死 `IntelliJ IDEA*` |
| `screen_guard/winwin.py` | `wait_for_idea_window()`（742 行） | 等窗口时用的还是进程名 + 关键字 |
| `screen_guard/app.py` | `_idea_keywords()` / `_find_idea_window()`（149-162 行） | 读 `idea_title_keywords` |
| `screen_guard/app.py` | `_activate_idea()`（164-234 行） | 整条动作链 + 日志文案全部写死「IDEA」 |
| `screen_guard/app.py` | 诊断命令与提示（约 430 / 454 / 627 / 662 行） | `--find-idea` 命令名、提示文案写死 |
| `screen_guard/config.py` | 第 57-68 行 | `action` 组默认值：`idea_title_keywords` / `idea_exe` |
| `config.json` | `action` 组 | 同上，随包发布 |
| `README.md` / `PARAMETERS.md` | 多处 | 说明文字写死 IDEA |

### 3. 建议的配置结构（草案）

把 `action` 组里和 IDEA 绑定的键，收敛成一个通用的 `target` 块：

```json
"action": {
  "target": {
    "display_name": "IntelliJ IDEA",
    "process_names": ["idea64.exe", "idea.exe"],
    "title_keywords": ["IntelliJ IDEA"],
    "main_frame_classes": [],
    "exe": "",
    "launch_args": []
  },
  "exclude_title_keywords": ["watermark", "uem_", "sangfor", "screen_mark"],
  "minimize_original": true,
  "restore_on_clear": false,
  "launch_timeout_sec": 25
}
```

各键含义：

- `display_name`：只用于日志文案，让日志说人话（如「已切到 Visual Studio Code：…」）。
- `process_names`：目标程序的进程可执行文件名，越靠前优先级越高。
- `title_keywords`：标题关键字，进程名对不上时的兜底通道。
- `main_frame_classes`：可选。目标程序主窗口的类名（留空则沿用通用启发式判断）。
- `exe`：仅当目标程序**没在运行、需要拉起来**时才用到；留空 = 自动搜索。
- `launch_args`：启动时附加的命令行参数（如浏览器指定 `--app=`、VS Code 指定文件夹）。

### 4. 需要改动的位置（清单）

1. `winwin.py`
   - `IDEA_PROCESS_NAMES` 常量去掉，改为函数入参 `process_names`。
   - `_match_idea_window()` 更名并泛化为 `match_target_window(windows, process_names, title_keywords, exclude_keywords, main_frame_classes)`。
   - `is_main_frame_class()` 增加「配置了 `main_frame_classes` 就优先按它判断」的分支。
   - `find_idea_processes()` → `find_target_processes(process_names)`。
   - `find_idea_exe()` → `find_target_exe(configured, process_names)`，搜索模式串由配置推导，或允许直接给 `exe`。
   - `wait_for_idea_window()` → `wait_for_target_window(process_names, keywords, timeout, exclude)`。
2. `app.py`
   - `_idea_keywords()` → `_target()`，统一返回解析后的目标配置。
   - `_activate_idea()` → `_activate_target()`，日志文案改用 `display_name`。
   - `--find-idea` → `--find-target`（旧命令名可保留为隐藏别名，避免破坏已有习惯）。
   - `--diag` / `--list-windows` 的提示文案改成中性表述。
3. `config.py`
   - 默认配置新增 `target` 块。
   - **兼容**：`target` 缺失时回退读取旧的 `idea_title_keywords` / `idea_exe`，老配置零改动仍可用。
4. `config.json`、`README.md`、`PARAMETERS.md` 同步。

### 5. 验收标准

- 把 `target` 改成 VS Code（`process_names: ["Code.exe"]`）后，能正常切到 VS Code 前台，日志显示「已切到 Visual Studio Code：…」。
- 用一个**非 JetBrains** 的目标程序，验证最小化状态下也能正确激活。
- 旧的 `idea_title_keywords` / `idea_exe` 配置**不改一个字**，行为与升级前一致。
- `--list-windows` 能列出每个窗口的**进程名 / 类名 / 是否最小化 / 是否前台**，用户照着填 `process_names` 和 `main_frame_classes` 即可，不用猜。
- 公司屏幕水印那类透明覆盖层，在**任意目标程序**下都能被正确排除。

### 6. 要留意的坑

- **透明覆盖层排除要跟着泛化**：现在靠「进程名命中即高分」选出目标窗口，水印层同样寄宿在目标进程里；泛化后必须保证「覆盖层重罚」逻辑对新目标依然生效，否则又会切到透明层。
- **同一进程名多个窗口**：浏览器（Chrome / Edge）一个进程名对应一堆进程和窗口，光靠 `process_names` 会挑错，需要靠 `title_keywords` / `main_frame_classes` 进一步区分。
- **主窗口类名不能写死**：`SunAwtFrame` 是 Java/Swing 的类名，换成 Electron、WPF、Qt 程序就不适用，所以 `main_frame_classes` 要做成可配、可留空。
- **启动参数**：有些程序（浏览器）不带参数启动会开一个空白窗口，需要 `launch_args` 支持。
- **文案一致性**：日记、`--selftest`、崩溃日志里凡是出现「IDEA」的地方都要一并替换，避免用户看日志时对不上。

---

## P1 · 人脸识别：从「数脸」升级到「认人」

### 背景

当前判定逻辑是**数画面里有几张脸**（`decision.min_faces`），它不判断「这张脸是不是你本人」。由此带来两个固有缺陷：

- 你**不在画面里**时，只有 1 个别人也不会触发（因为 `min_faces=2` 需要两张脸）。
- 你**在画面里**时，任何一张误检的脸都会凑成 2 张而触发。

### 要做的事

1. 新增一个**人脸注册脚本**：坐在摄像头前抓 5-10 帧正脸，把特征向量存成本地文件（只需跑一次）。
2. 检测之后加一步**特征比对**：把每张脸的特征和注册文件比对，判断哪些「不是你」。
3. 状态机输入从「人脸个数」改成「**非本人张数**」；`min_faces` 语义改成「出现几张非本人的脸才触发」。

### 代价与注意

- 常驻内存显著上升，CPU 单张脸特征提取也明显变慢，采样频率要做相应调整。
- 需联网下载识别模型（一次性）。
- 侧脸、逆光下识别率下降，可能漏报或误报。
- 脸部特征以向量形式存在本地，注意文件权限，不要放共享盘。

### 验收标准

- 只有你一个人时**不触发**；出现第二个人时**触发**。
- 拿你的照片对着摄像头**不触发**（识别能区分照片和真人即可，做不到也没关系，记录在案）。

---

## P2 · 其它备选优化

- **无控制台窗口版**：目前双击 exe 会弹黑窗口。改打包配置（两处 `console=True` → `False`）可做成纯后台运行、无窗口，代价是没有日志、也没有 Ctrl+C 退出入口。适合稳定后长期挂着。
- **托盘图标 / 全局热键**：提供一个托盘菜单或快捷键，手动临时开关监控（开会前一键暂停，比退出程序方便）。
- **多目标场景**：同一台机器上根据条件切换不同程序（例如「工作时切 IDE、摸鱼时切文档」）。优先级低，需要先做完 P0。
- **按人脸区域触发**：把检测区域 `region` 收窄到座位正前方，减少走廊、屏幕头像造成的误检。属于现有参数就能做的事，不算新功能，先记在这里。

---

## 已完成（备查）

- [x] 排除企业屏幕水印透明覆盖窗口，修复「IDEA 最小化时切错窗口」。
- [x] 动作改单线程队列，修复一触发就 `AttributeError` 闪退。
- [x] 中文日志编码安全，修复非 UTF-8 控制台下的双击闪退。
- [x] 锁定 `opencv-python<5`，修复 exe 启动即崩。
- [x] 内置人脸分类器 xml + 补齐 C++ 运行库，修复 exe 启动即闪退。
- [x] 清洗复制路径混入的隐形字符，自动搜索 `idea64.exe`。
- [x] 默认启用 MediaPipe 后端，遮脸、侧脸不再丢检测。
- [x] 新增 `decision.clear_sec`（按秒判定），挡住喝水、遮眼造成的误解除。
- [x] `restore_on_clear` 默认改为 `false`，人走开后不再自动弹回原窗口。
- [x] 新增独立调参指南 `PARAMETERS.md`。
