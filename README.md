# Screen Guard

检测到有人看向你的屏幕时，自动把 **IntelliJ IDEA** 拉到前台并最小化你原来在看的窗口，
结束后台监控时再可选恢复。

## 工作原理

1. 摄像头按设定频率抓帧（本配置已设为 **3 fps** 常驻低占用档）；
2. 每帧做一次人脸检测，结果按**关注区域**和**最小人脸宽度**过滤，滤掉远处路过的人和背景照片；
3. **连续**若干帧都命中才认定"有人在看"（防抖），触发切换；
4. **连续**若干帧都没人脸才解除告警，并可恢复原来的窗口。

笔记本自带的前置摄像头朝向使用者本人，通常拍不到自己，所以"画面里出现人脸"基本就等于
身后有人。如果你用的是外接摄像头（朝向你），把 `decision.min_faces` 调到 2 更稳。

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

想让检测更准，可以再装可选后端（要求 64 位 Python 3.9~3.12）：

```bat
pip install mediapipe
```

装了就用 MediaPipe，没装自动退回 OpenCV 自带的 Haar 检测，功能一样只是精度略低。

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
- 想连可选后端 MediaPipe 一起打包：先 `pip install mediapipe`，再把 spec 里 `excludes` 中的 `"mediapipe"` 删掉
  重新打包（体积会明显变大）。
- 双击运行会带一个控制台窗口，用来看日志、按 **Ctrl+C** 退出。想完全无窗口，把 spec 里两处 `console=True`
  改成 `console=False`，代价是没有日志、也没有退出入口。
- **pywin32 必须打进包里**：spec 已经把 `win32gui/win32api/win32con/win32process` 写进 `hiddenimports`，
  别删掉，否则打包后切窗口会失效。
- 体积约 80–120 MB，主要是 OpenCV 和 Python 运行时，属正常。

## 不想在本机装 Python？用 GitHub 免费云端打包

本地打包要先在自己电脑上装一次 Python（它只为打包服务，之后可以卸掉）。如果连这一步都想省，
可以把工程传到 GitHub，让云端的 Windows 机器替你打包，自己电脑上不装任何东西。

1. 注册并登录 GitHub（免费），新建一个仓库，Public 或 Private 都行。
2. 把 `screen_guard` 目录里的**全部文件**（注意包含隐藏目录 `.github`）用网页的
   "Add file → Upload files" 拖上去，点 Commit。
3. 点仓库顶部的 **Actions** 标签，左侧选 **打包 Windows exe**，再点右侧 **Run workflow**。
4. 等 3–5 分钟，点进这次运行记录，页面底部 **Artifacts** 里下载 `screen_guard-windows`，
   解压后就是 `screen_guard.exe` 和 `config.json`。
5. 在本地改好 `config.json` 里的 `idea_exe` 和 `idea_title_keywords`，跟 exe 放同一目录即可运行。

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

## 调参

打开 `config.json` 改，改完重启程序：

| 配置项 | 作用 |
| --- | --- |
| `camera.index` | 摄像头编号，多摄像头时改这里 |
| `detector.region` | 关注区域 `[x1, y1, x2, y2]`，归一化坐标，只统计区域中心点落在此处的人脸 |
| `detector.min_face_width_ratio` | 人脸宽度至少占画面宽的比例，调大 = 只认靠得近的脸 |
| `decision.min_faces` | 一帧里几张脸才算"有人" |
| `decision.trigger_frames` | 连续几帧命中才切换（调大更迟钝但更不易误触） |
| `decision.clear_frames` | 连续几帧没脸才解除 |
| `decision.cooldown_sec` | 解除后多久内不再触发，防止抖动 |
| `action.idea_exe` | IDEA 启动程序路径，找不到已开窗口时用它启动 |
| `action.idea_title_keywords` | 用来定位 IDEA 窗口的关键字 |
| `action.minimize_original` | 切换前是否最小化原窗口 |
| `action.restore_on_clear` | 解除告警后是否恢复原窗口 |

### 当前预设：常驻低占用档

本配置面向"摄像头平时闲置、长期挂在后台"的场景，已按低占用预设：

| 配置项 | 预设值 | 说明 |
| --- | --- | --- |
| `camera.width` / `camera.height` | 320 × 240 | 分辨率减半，单帧计算量约降到 1/4 |
| `camera.fps` | 3 | 每秒采样 3 帧，占用与发热显著下降 |
| `detector.haar.min_size` | 20 | 像素参数，随分辨率同比下调，避免降分辨率后漏检 |
| `decision.trigger_frames` | 2 | 补偿降帧率，3 fps 下两帧相隔约 0.33 秒 |
| `decision.clear_frames` | 3 | 连续 3 帧无脸，约 0.67 秒后解除 |

程序常驻占用摄像头（一直开着，机身指示灯常亮），不采用"抓一帧就释放"的方式。语音通话只走
麦克风、不申请摄像头，两者互不冲突；只有扫码登录这类会短暂调用摄像头的操作期间取不到画面，
属正常现象，扫完自动恢复。

### 帧率与判定帧数的关系（重要）

`trigger_frames` / `clear_frames` 的单位是**帧**，不是秒。改了 `camera.fps` 必须同步调整这两个值，
否则响应速度会跟着变。相邻两帧的间隔就是 `1 ÷ fps` 秒，所以触发延迟 ≈ `(trigger_frames − 1) ÷ fps` 秒，
解除延迟 ≈ `(clear_frames − 1) ÷ fps` 秒。

| camera.fps | trigger_frames | clear_frames | 触发延迟 | 解除延迟 |
| --- | --- | --- | --- | --- |
| 3（当前） | 2 | 3 | ≈0.33 秒 | ≈0.67 秒 |
| 4 | 2 | 4 | ≈0.25 秒 | ≈0.75 秒 |
| 8 | 3 | 8 | ≈0.25 秒 | ≈0.88 秒 |

## 调试命令

```bat
python -m screen_guard --preview        预览摄像头画面与人脸框，方便看阈值合不合适
python -m screen_guard --simulate       不接摄像头、不切窗口，只打印判定过程
python -m screen_guard --list-windows   列出可见窗口标题
python test_decision.py                 跑判定逻辑自测
```

打包成 exe 后，把命令里的 `python -m screen_guard` 换成 `screen_guard.exe` 即可，例如
`screen_guard.exe --list-windows`、`screen_guard.exe --simulate`。

## 常见问题

- **检测到了但没切过去**：多半是 `idea_title_keywords` 不匹配。先 `--list-windows` 看真实标题。
- **切不到 IDEA**：IDEA 以管理员身份运行时，脚本若以普通权限运行会被 Windows 前台规则拦下，
  让两边权限一致（都普通、或都管理员）即可。
- **误触发**（身后没人也切）：调大 `min_face_width_ratio`、增大 `trigger_frames`、缩小 `region`。
- **该切没切**（人来了没反应）：调小 `haar.min_size`，或改 `decision.min_faces`，建议先 `--preview` 观察。
- **摄像头打不开**：确认没被其它程序（微信、钉钉、会议软件）占用。
- **打包成 exe 后切不了 IDEA**：检查两点——打包时没把 `screen_guard.spec` 里 `hiddenimports` 的 pywin32 那几项删掉；
  以及 exe 同目录下有没有你改好的 `config.json`（自动生成的那份是默认配置，`idea_exe` 是占位路径，必须改）。

## 目录结构

```
screen_guard/
├── screen_guard/           包本体
│   ├── __init__.py
│   ├── __main__.py         python -m screen_guard 入口
│   ├── config.py           配置读取与默认值
│   ├── detector.py         Haar / MediaPipe 两种人脸检测后端
│   ├── decision.py         判定状态机（纯逻辑）
│   ├── winwin.py           Windows 窗口查找 / 激活 / 最小化
│   └── app.py              主循环与事件处理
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
└── README.md
```

> 本工具只在本机跑，摄像头画面不保存、不上传。
