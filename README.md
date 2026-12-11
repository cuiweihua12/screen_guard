# Screen Guard

检测到有人看向你的屏幕时，自动把 **IntelliJ IDEA** 拉到前台并最小化你原来在看的窗口。
默认使用 **MediaPipe BlazeFace 深度学习模型**做人脸检测，比纯 Haar 级联更抗遮挡、更少误检。

## 工作原理

1. 摄像头按设定频率抓帧（本配置已设为 **3 fps** 常驻低占用档）；
2. 每帧做一次人脸检测（默认 MediaPipe BlazeFace 模型），结果按**关注区域**和
   **最小人脸宽度**过滤，滤掉远处路过的人和背景照片；
3. **连续**命中够久（默认 0.6 秒）才认定"有人在看"，触发切换；
4. 人脸消失**持续够久**（默认 2.5 秒）才解除告警，挡住喝水、遮眼、转头这类瞬时丢脸；
   解除后默认**不自动切回**原窗口（`action.restore_on_clear` 为 false）。

笔记本自带的前置摄像头朝向使用者本人，通常拍不到自己，所以"画面里出现人脸"基本就等于
身后有人。如果你用的是外接摄像头（朝向你），把 `decision.min_faces` 调到 2 更稳。

## 人脸检测后端

程序内置三种后端，`detector.backend` 为 `auto` 时按下面的顺序逐个尝试，**谁先能跑起来就用谁**：

| 后端 | 说明 | 对遮挡的表现 | 常驻内存 |
| --- | --- | --- | --- |
| **mediapipe**（默认） | MediaPipe Tasks + BlazeFace 近距模型，深度学习 | 遮住一只眼、喝水、手挡下巴仍能检出 | 约 160 MB |
| mediapipe（solutions 接口） | 仅 mediapipe 0.10.x 提供，1.x 已删除，作老版本兼容 | 同上 | 约 160 MB |
| haar | OpenCV 自带 Haar 级联，零额外模型 | 遮住部分就整张脸丢失，杯子/手容易误判 | 约 66 MB |

改回只用人脸 Haar：把 `detector.backend` 改成 `"haar"`。
只想用 MediaPipe、不要兜底：改成 `"mediapipe"`（不可用时会直接报错，便于发现问题）。

BlazeFace 模型文件随程序分发，位置 `screen_guard/data/blaze_face_short_range.tflite`（约 224 KB），
不需要联网下载。

## 环境要求

- Windows 10 / 11
- 64 位 Python 3.9 及以上
- 已安装 IntelliJ IDEA

## 安装

```bat
cd screen_guard
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

`requirements.txt` 已经包含 `mediapipe==1.3.0`，装完即默认启用深度学习后端，无需额外步骤。

> `opencv-python` 与 `opencv-contrib-python` 都提供同一个 `cv2` 模块、同时安装会互相覆盖。
> mediapipe 依赖 contrib 版，所以本工程统一只装 `opencv-contrib-python<5`（它包含
> `opencv-python` 的全部功能），不要另外再装 `opencv-python`。
>
> 另外必须锁在 OpenCV **4.x**：5.x 移除了 `cv2.data` 与 `cv2.CascadeClassifier`，
> 会让 Haar 兜底后端和分类器定位直接失败。

## 运行

```bat
python -m screen_guard
```

或者直接双击 `run.bat`。

## 打包成 exe（目标机器不用装 Python）

打包必须在 **Windows** 上进行（PyInstaller 不支持跨平台编译），在你自己机器上执行一次即可。

1. 双击 `build_exe.bat`：自动装依赖 → 装 PyInstaller → 按 `screen_guard.spec` 打包。
2. 完成后 exe 在 `dist\screen_guard.exe`，脚本会把 `config.json` 一并复制到 `dist\`。
3. 把 `config.json` 和 exe 放在同一目录，改好里面的 `idea_exe`、`idea_title_keywords`，双击 exe 即可。

命令行等价写法：

```bat
pip install -r requirements.txt
pip install pyinstaller
python -m PyInstaller --clean --noconfirm screen_guard.spec
```

几个要点：

- 默认打成**单个 exe**（首次启动要解压，慢几秒）。想启动更快，把 `screen_guard.spec` 里 `ONE_FILE` 改成 `False`，
  产物变成 `dist\screen_guard\` 文件夹，整个文件夹一起拷走即可。
- **配置必须和 exe 放在一起**：exe 读的是自己所在目录下的 `config.json`；找不到就自动生成一份默认配置并
  在日志里提示你去改（注意默认配置是 640×480 / 8 fps 的通用值，不是低占用预设）。
- **MediaPipe 已经默认打进包**：spec 里用 `collect_all("mediapipe")` 整体收集它的原生库与数据文件，
  并把 `screen_guard/data/blaze_face_short_range.tflite` 一起带上。这两处别删，删了会退回 Haar 后端。
- 双击运行会带一个控制台窗口，用来看日志、按 **Ctrl+C** 退出。想完全无窗口，把 spec 里两处 `console=True`
  改成 `console=False`，代价是没有日志、也没有退出入口。
- **pywin32 必须打进包里**：spec 已经把 `win32gui/win32api/win32con/win32process` 写进 `hiddenimports`，
  别删掉，否则打包后切窗口会失效。
- 体积约 **200–260 MB**（含 MediaPipe 与 OpenCV），属正常；只打 Haar 版可去掉 mediapipe，约 80–120 MB。

## 不想在本机装 Python？用 GitHub 免费云端打包

本地打包要先在自己电脑上装一次 Python（它只为打包服务，之后可以卸掉）。如果连这一步都想省，
可以把工程传到 GitHub，让云端的 Windows 机器替你打包，自己电脑上不装任何东西。

1. 注册并登录 GitHub（免费），新建一个仓库，Public 或 Private 都行。
2. 把 `screen_guard` 目录里的**全部文件**（注意包含隐藏目录 `.github`）用网页的
   "Add file → Upload files" 拖上去，点 Commit。
3. 点仓库顶部的 **Actions** 标签，左侧选 **打包 Windows exe**，再点右侧 **Run workflow**。
4. 等 5–8 分钟，点进这次运行记录，页面底部 **Artifacts** 里下载 `screen_guard-windows`，
   解压后就是 `screen_guard.exe` 和 `config.json`。
5. 在本地改好 `config.json` 里的 `idea_exe` 和 `idea_title_keywords`，跟 exe 放同一目录即可运行。

工作流里带一步**真实检测验证**：在云端 Windows 上加载 `tests/portrait.jpg`，
用 MediaPipe 后端跑一次检测并断言能检出人脸。这样"装上了却跑不起来"会在打包阶段就暴露，
不会等你下载到 exe 才发现。

几个要点：

- **`.github` 是隐藏目录，网页拖拽上传时可能被漏掉**。如果 Actions 里看不到这个工作流，就在仓库里
  手工新建文件，文件名处直接填 `.github/workflows/build-windows-exe.yml`（斜杠会自动建目录），
  再把工程里同名文件的内容原样粘进去、提交。
- Public 仓库跑 Actions 免费不限量；Private 仓库每月有免费额度，打包一次约消耗 10 分钟额度，够用。
- 打出来的是**完整的 Windows exe**，下载后拿到任何 Windows 电脑上运行都**不需要装 Python**。
- 不想碰 GitHub 的话，也可以找任何一台已经装了 Python 的电脑，把工程拷过去双击 `build_exe.bat`，
  再把 `dist\` 里的 exe 和 `config.json` 拷回来用。

## 先确认 IDEA 的窗口标题

不同版本 IDEA 的窗口标题不一样（常见如 `xxx项目 – yyy.java – IntelliJ IDEA 2024.1`）。
先列出当前所有可见窗口，看看 IDEA 的标题长什么样：

```bat
python -m screen_guard --list-windows
```

然后按 `action.idea_title_keywords` 里的关键字去匹配（只要标题**包含**关键字就能找到，
不区分大小写）。

## 调参（每个参数往哪调、会怎样）

用记事本打开 `config.json`，改完**保存并重启程序**生效。所有数值都不用动代码。

### 一、想让它更省电 / 电脑更轻松

| 配置项 | 默认 | 往小调 | 往大调 |
| --- | --- | --- | --- |
| `camera.fps` | 3 | 更省电、发热更低，但反应变慢；最低建议 2 | 反应更快，CPU 占用升高，一般不用超过 5 |
| `camera.width`/`height` | 320/240 | 降到 160/120 更省，但小脸更容易漏 | 升到 640/480 看得更远更准，占用约翻 4 倍 |
| `detector.haar.min_size` | 20 | 能认出更小、更远的脸，但更容易误报 | 只认近处的大脸，远处路过的人被忽略 |
| `detector.mediapipe.running_mode` | `VIDEO` | —— | 改成 `IMAGE` 变成每帧独立检测，略慢、无帧间跟踪，一般不必要 |

### 二、想让它更准（减少误切 / 漏切）

| 配置项 | 默认 | 出问题时怎么调 |
| --- | --- | --- |
| `decision.min_faces` | 2 | **本人在镜头前时**保持 2（出现第二张脸才切）；用外接显示器、拍不到自己时改成 1 |
| `detector.min_face_width_ratio` | 0.08 | **误切**（身后远处有人就触发）→ 调到 0.12~0.15；**漏切**（人凑近了没反应）→ 调到 0.05 |
| `detector.mediapipe.min_detection_confidence` | 0.5 | 仍把水杯、照片误判成人脸 → 调到 0.6~0.7；远处的人检不到 → 调到 0.35~0.45 |
| `decision.trigger_sec` | 0.6 | 一晃而过就误切 → 调到 0.8~1.0（更迟钝、更稳）；觉得反应慢 → 调到 0.3 |
| `decision.clear_sec` | 2.5 | 短暂丢脸就被判"人走了" → 调到 **3.0**；人走开迟迟不恢复 → 调到 1.5 |
| `decision.cooldown_sec` | 6 | 模式来回横跳 → 调到 10~15；想立刻再触发 → 调到 2~3 |
| `detector.region` | 全屏 | 只盯座位正前方可收窄，如只看画面中间 60%：`[0.2, 0.1, 0.8, 0.9]`（顺序 左、上、右、下，0~1） |

> 最省事的调参方式：运行 `screen_guard.exe --preview`，画面上会画出它认出的人脸框和当前状态，
> 边调 `min_face_width_ratio` / `region` 边看效果，调好了再关掉预览正式用。

### 三、切换动作相关

| 配置项 | 默认 | 说明 |
| --- | --- | --- |
| `action.idea_exe` | 空（自动搜索） | 只有 IDEA **没开**、需要程序帮你启动时才用；留空即可自动找。IDEA 已开着时切窗口根本不读它 |
| `action.idea_title_keywords` | `["IntelliJ IDEA"]` | 按标题找窗口的关键字，一般不用改；程序现在**优先按进程名 idea64.exe 找**，标题怎么变都能命中 |
| `action.minimize_original` | true | 切到 IDEA 时是否顺手把原来的窗口最小化；只想把 IDEA 顶上来、原窗口留着就改成 false |
| `action.restore_on_clear` | **false** | 人走开后是否自动切回原来的窗口。**默认不切回**（避免人刚走就弹回浏览器）；想自动切回改成 true |
| `action.exclude_title_keywords` | `["watermark","uem_","sangfor","screen_mark"]` | 标题或类名含这些词就排除，防止把企业管控软件的"屏幕水印"透明覆盖窗口当成 IDEA。水印软件换了、名字对不上时，把 `--list-windows` 里看到的类名加进来 |
| `action.launch_timeout_sec` | 25 | 冷启动 IDEA 时等窗口出现的最长秒数；机器特别慢、IDEA 启动超过 25 秒才需要调大 |

### 当前预设：常驻低占用档

本配置面向"摄像头平时闲置、长期挂在后台"的场景，已按低占用预设：

| 配置项 | 预设值 | 说明 |
| --- | --- | --- |
| `camera.width` / `camera.height` | 320 × 240 | 分辨率减半，单帧计算量约降到 1/4 |
| `camera.fps` | 3 | 每秒采样 3 帧，占用与发热显著下降 |
| `detector.backend` | `auto` | 优先用 MediaPipe 深度学习模型，装不上才退回 Haar |
| `detector.haar.min_size` | 20 | 像素参数，随分辨率同比下调，避免降分辨率后漏检 |
| `decision.trigger_sec` | 0.6 | 命中持续 0.6 秒才切换；按秒配置，改帧率不用同步改参数 |
| `decision.clear_sec` | 2.5 | 人脸消失持续 2.5 秒才解除，挡住喝水/遮眼/转头这类瞬时丢脸 |

程序常驻占用摄像头（一直开着，机身指示灯常亮），不采用"抓一帧就释放"的方式。语音通话只走
麦克风、不申请摄像头，两者互不冲突；只有扫码登录这类会短暂调用摄像头的操作期间取不到画面，
属正常现象，扫完自动恢复。

### 按秒还是按帧？（重要）

判定优先看 `trigger_sec` / `clear_sec`，**这两个的单位是秒**：

- 值 **> 0** 时按秒判定，`trigger_frames` / `clear_frames` 被**忽略**——改了 `camera.fps`
  不用再同步改参数，这就是当前配置的用法。
- 把某个 sec 值改成 **0**，就退回按帧判定（`trigger_frames` / `clear_frames`，兼容旧配置）。
  此时相邻两帧间隔是 `1 ÷ fps` 秒，改帧率必须同步改帧数，否则响应速度会跟着变。

| camera.fps | trigger_sec | clear_sec | 触发延迟 | 解除延迟 |
| --- | --- | --- | --- | --- |
| 3（当前） | 0.6 | 2.5 | ≈0.67 秒（第 3 帧） | ≈2.5 秒 |
| 5 | 0.6 | 2.5 | ≈0.6 秒 | ≈2.5 秒 |
| 3 | 0 | 0 | 由 trigger_frames 决定 | 由 clear_frames 决定 |

## 调试命令

```bat
screen_guard.exe --diag            一键诊断"为什么切不到 IDEA"（进程/窗口/权限），最常用
screen_guard.exe --preview         预览摄像头画面与人脸框，方便看阈值合不合适
screen_guard.exe --simulate        不接摄像头、不切窗口，只打印判定过程
screen_guard.exe --list-windows    列出全部窗口：句柄、进程名、类名、是否最小化/前台、标题；被排除的覆盖层会标注
screen_guard.exe --find-idea       打印自动搜索到的 idea64.exe 路径
screen_guard.exe --selftest        检查依赖、MediaPipe 模型与后端、Haar 分类器、窗口模块能否加载
```

源码运行时把 `screen_guard.exe` 换成 `python -m screen_guard`。

## 常见问题

- **任务栏只闪一下、IDEA 没到前台**：90% 是权限不一致——IDEA 以管理员运行、本程序没有。
  跑 `--diag` 会直接标出，然后**右键 screen_guard.exe → 以管理员身份运行**即可。
- **日志反复"正在启动 IntelliJ IDEA"又找不到窗口**：新版已修复——IDEA 在运行时只激活、不再重复启动；
  仍出现就跑 `--diag`，看是权限问题还是窗口在别的虚拟桌面。
- **检测到了但没切过去、IDEA 只在任务栏闪**：先 `screen_guard.exe --diag`，再用 `--list-windows`
  确认 IDEA 的进程名、类名和标题。若机器装了企业管控软件，注意诊断里的**覆盖层**提示——
  屏幕水印是寄宿在 `idea64.exe` 进程里的透明窗口，新版已自动排除，不会再切到它上面。
- **误触发**（身后没人也切）：调大 `min_face_width_ratio`、提高 `min_detection_confidence`、缩小 `region`。
- **该切没切**（人来了没反应）：调小 `haar.min_size`，或把 `decision.min_faces` 改成 1，建议先 `--preview` 观察。
- **想确认当前用的是哪个后端**：跑 `--selftest`，会打印 MediaPipe 模型路径与后端名称；
  或看启动日志里的"人脸检测后端：xxx"。
- **摄像头打不开**：确认没被其它程序（视频会议、相机应用）占用；语音会议不占摄像头，不受影响。
- **程序异常退出**：exe 同目录会留下 `screen_guard_crash.log`，把它发出来即可定位。

## 目录结构

```
screen_guard/
├── screen_guard/           包本体
│   ├── __init__.py
│   ├── __main__.py         python -m screen_guard 入口
│   ├── config.py           配置读取与默认值
│   ├── detector.py         人脸检测后端：MediaPipe Tasks / solutions / Haar
│   ├── decision.py         判定状态机（纯逻辑）
│   ├── winwin.py           Windows 窗口查找 / 激活 / 最小化
│   ├── data/               随程序分发的模型文件
│   │   ├── blaze_face_short_range.tflite   MediaPipe 人脸模型（默认后端用）
│   │   └── haarcascade_frontalface_default.xml  Haar 分类器（兜底后端用）
│   └── app.py              主循环与事件处理
├── tests/
│   └── portrait.jpg        云端打包流程用来做真实检测验证的测试人脸图
├── config.json             用户配置
├── requirements.txt        依赖
├── run.bat                 一键启动（源码方式）
├── run_screen_guard.py     打包 exe 用的入口脚本
├── screen_guard.spec       PyInstaller 打包配置
├── build_exe.bat           一键打包成 exe
├── .github/
│   └── workflows/
│       └── build-windows-exe.yml   GitHub 云端自动打包 exe
├── test_decision.py        判定逻辑自测
├── README.md
└── LICENSE                 MIT 开源许可
```

> 本工具只在本机跑，摄像头画面不保存、不上传。

## 开源许可

本项目采用 [MIT License](LICENSE) 许可协议发布，可自由使用、修改、分发，包括商业用途，只需保留原始版权声明。

Copyright (c) 2026 cuiweihua12
