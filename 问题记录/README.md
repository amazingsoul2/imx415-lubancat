# IMX415 开发问题与解决方案

环境为 LubanCat-4 V1（RK3588S）、Linux 6.1.172、CAM0 I²C `1-001a`、MIPI CSI-2 4 Lane。驱动源自野火 6.1.99，测试模块名 `imx415_dev`。此目录持续记录问题、复现证据、解决方案和实测结果。状态以硬件验证为准。

## 2026-12-18 至 12-20 问题汇总

| 编号 | 问题 | 原因与解决方案 | 状态 |
| --- | --- | --- | --- |
| [01](https://github.com/amazingsoul2/imx415-lubancat/issues/1) | 原厂驱动内置，无法直接卸载替换 | `CONFIG_VIDEO_IMX415=y`。通过匹配的内核头文件和 `Module.symvers` 构建独立 `imx415_dev.ko`，采用独立设备树 compatible `sony,imx415-dev`。 | 已验证编译、开机加载 |
| [02](https://github.com/amazingsoul2/imx415-lubancat/issues/2) | 外部模块缺少 Rockchip 私有头文件 | 板上关闭摄像头快启和 `CONFIG_VIDEO_CAM_SLEEP_WAKEUP`。按内核配置条件编译相关代码，使用 `make CC=aarch64-linux-gnu-gcc all overlay`。 | 已验证 |
| [03](https://github.com/amazingsoul2/imx415-lubancat/issues/3) | 热解绑、重绑导致内核 Oops | 芯片 ID 读取成功，随后 DPHY 报 `No link between dphy and sensor`，CIF `rkcif_set_default_fmt()` 访问无效地址。重启恢复，改为启动时加载模块，独立 overlay 选择驱动，并通过 `initcall_blacklist=rkcif_clr_unready_dev,rkisp_clr_unready_dev` 保留 notifier。 | 冷启动方案已验证，热切换仍不适用 |
| [04](https://github.com/amazingsoul2/imx415-lubancat/issues/4) | Codex 无法 sudo 安装模块 | 执行进程 `NoNewPrivs=1`，sudo 被系统拒绝。提供 `install-dev.sh`，由板上终端执行管理员安装，自动备份启动配置、更新 initramfs 并安装 overlay。 | 已验证安装 |
| [05](https://github.com/amazingsoul2/imx415-lubancat/issues/5) | `update-initramfs` 固件警告 | `xc2028`、`xc4000` 相关固件缺失。`lsinitramfs /boot/firmware/initrd.img` 实际包含 `imx415_dev.ko`。 | 安装成功 |
| [06](https://github.com/amazingsoul2/imx415-lubancat/issues/6) | 1080p 开流误报 `write reg array error` | 1080p 的 `global_reg_list` 允许为空。启动路径仅写入存在的全局表，必需的空表返回 `-EINVAL`。 | 00.01.09 已修复，720p 开流日志正常 |
| [07](https://github.com/amazingsoul2/imx415-lubancat/issues/7) | 模式选择可能越界、HDR 选择被覆盖、ioctl 使用未初始化变量 | Probe 校验 lane 数、`capture_mode` 索引；HDR 路径保留查找结果；ioctl 初始化模式索引。 | 已编译，720p 实际启流通过；HDR 和异常参数未专项验证 |
| [08](https://github.com/amazingsoul2/imx415-lubancat/issues/8) | 720p90 原有表为 2 Lane | 新增基于 1080p60 RAW10 时钟及 MIPI 参数的 4 Lane 模式，HMAX 550、VMAX 1500，模式索引 10，传感器 1284×720，裁剪后 1280×720。新增 overlay 和 `install-dev.sh --720p90`。 | 90 FPS 实测通过，彩色输出见 10 |
| [09](https://github.com/amazingsoul2/imx415-lubancat/issues/9) | 采集启动时开发板意外关机 | 12月19日 13:20:38 开流，13:20:39 自动曝光、增益调整后日志突然中断。pstore 为空，未发现已记录的 Panic/Oops。随后三轮监控测试未复现，供电瞬态异常仍是待验证假设。 | 待定位，见监测日志 |
| [10](https://github.com/amazingsoul2/imx415-lubancat/issues/10) | 720p90 预览黑屏 | CIF `/dev/video0` RAW10 帧有可辨识场景，ISP `/dev/video11` 和 `/dev/video12` 的 NV12 亮度平面全为 0。CSI memory mode 改为 word-low 无效。临时映射 720p no-lsc IQ 后 10 帧均有亮度和色度变化。恢复 1080p IQ 后 10 帧全黑。已修改 overlay 和安装流程，使用 --720p90-no-lsc。 | 重启后两轮彩色验收通过，见 720p90 彩色图像记录 |
| [11](https://github.com/amazingsoul2/imx415-lubancat/issues/11) | `rkisp_demo` 意外停止 | 诊断工具在 `start_capturing()` 中触发 `Assertion 'rkisp.sensor_subdev' failed`，当前媒体拓扑无法满足其旧接口假设。已退出程序并确认驱动仍绑定。以后使用 `v4l2-ctl`、`media-ctl` 和 `rkaiq_3A_server` 相关诊断。 | 已定位应用层异常 |
| [12](https://github.com/amazingsoul2/imx415-lubancat/issues/12) | [HDMI 无信号，系统仍可经 SSH 登录](HDMI黑屏故障复盘.md) | uEnv 引用的 CAM0 720p90 自定义 DTBO 缺失，U-Boot 回退到基础 DTB，HDMI 被禁用。补回同名文件，按启动顺序合并验证后重启。 | 用户确认桌面恢复，复核 HDMI connected |
| [13](https://github.com/amazingsoul2/imx415-lubancat/issues/13) | 有线网络间歇性超时 | 拔下 HDMI 后两轮 Ping 仍丢包 50% 和 40%。临时改用同一手机热点完成 SSH 排查。 | 有线丢包原因待查，供电影响待验证 |

## 12 号问题补充核查（2026-12-20）

[HDMI 故障复盘](HDMI黑屏故障复盘.md)第 3.5 节列出插件检查方法，第 4.2 至 4.3 节提供离线合并和单文件恢复命令。故障时显示器提示无信号，DRM 缺少 HDMI 连接器，VOP2 报 `No crtc register`。若桌面正常、只有摄像头预览为黑帧，参见第 10 项。

### 自定义 DTBO 消失的可能原因

- 板上 `/var/log/dpkg.log` 显示，20:57:53 开始处理 `initramfs-tools` 触发器，20:58:15 完成。基础 DTB 和 HDMI DTBO 的修改时间均为 20:58:14，启动分区 initrd.img 为 20:58:15。
- `/etc/initramfs/post-update.d/zz-update-firmware` 第 29–37 行从内核包目录复制设备树。当其中存在 rockchip/overlay 时，脚本删除启动分区的整个 `/boot/firmware/dtb/overlay`，再移入内核包的 overlay 目录。当前 `/usr/lib/linux-image-6.1.172/rockchip/overlay` 只有 CAM0 IMX415 的 1080p60 和 4K30 官方文件，缺少自定义 720p90 文件。
- 时间和脚本行为高度吻合，最可能是此次 initramfs 更新覆盖了自定义插件。缺少当时的文件删除审计记录，具体发起更新的命令仍待确认。`boot.cmd` 第 41–45 行显示插件加载失败会重载基础 DTB，因此缺失摄像头插件也会影响显示。
- 项目 `install-dev.sh` 第 109、121 行先更新 initramfs，再补装自定义 DTBO。后续系统单独更新 initramfs 时也要在重启前核查 uEnv 的全部引用，尤其是最后一条 CAM0 自定义插件，并按原顺序执行离线合并。

### 修复后复核

- 项目和启动分区的自定义 DTBO 哈希均与复盘第 4.3 节一致。按 uEnv 顺序从启动分区取全部 6 个插件离线合并成功。基础 DTB 的 HDMI 状态为 `disabled`，合并后 HDMI、DP、CAM0 均为 `okay`。
- 运行设备树中三个节点均为 `okay`。DRM 报告 HDMI-A-1 为 `connected`、DP-1 为 `disconnected`，本地 seat0 存在用户会话。CAM0 为 `sony,imx415-dev`，模式索引 10，I²C 设备 `1-001a` 绑定 `imx415_dev`。
- HDMI 修复后于 22:23 重新取流，实测见下表。

### 12 号问题防复发进度

2026-12-20 增加 [更新后恢复钩子](../tools/zzz-imx415-overlay) 和 [回归测试](../tools/test-overlay-guard.py)。已有环境可执行 `make overlay` 和 `sudo bash install-dev.sh --overlay-guard` 单独启用。普通安装在更新 initramfs 前先部署保护。

已用本板当前 uEnv 和实际 DTB、DTBO 做只读试合并。临时目录中模拟缺失后成功恢复，6 个插件合并通过。重复执行、缺失依赖、错误模式、停用自定义插件、默认模式和 run-parts 顺序均通过。

2026-12-20 22:21 已安装保护钩子。run-parts --test 确认 zz-update-firmware 在前、zzz-imx415-overlay 在后。钩子及两份缓存与项目文件 SHA-256 一致，启动分区的 720p90 插件也与缓存一致。安装时校验 6 个插件通过，使用已安装钩子和缓存再次试合并通过。HDMI 为 connected、enabled。下一次实际更新 initramfs 并重启后，复核 HDMI 和 CAM0 再关闭 #12。

## 采集验收记录

| 日期 | 模式 | 帧数 | 稳定帧率 | 备注 |
| --- | --- | --- | --- | --- |
| 12-18 | 1080p60 | 600 × 2 | 60.00 / 59.99 FPS | 启动各丢 1 个缓冲区，ISP ErrCnt=0；没有验证像素内容 |
| 12-19 | 720p90 | 900 | 90.00 FPS | 启动丢 1 个缓冲区，ISP ErrCnt=0 |
| 12-19 | 720p90 | 900 / 2700 / 5400 | 90.00 FPS | 丢帧分别 1、1、3；峰值温度分别 85.0、87.7、85.9°C；ISP ErrCnt=0，无 Oops 或关机 |
| 12-20 | 720p90，安装 no-lsc 后 | 跳过 90，保存 10 | 短测显示 91.00 FPS | 丢 1 个缓冲区，10 帧全黑，LSC 状态待核实 |
| 12-20 | 720p90 临时映射 no-lsc | 跳过 90，保存 10 | 91.00 FPS | Y 0–255，UV 44–202，ErrCnt=0 |
| 12-20 | 恢复系统 3A | 跳过 90，保存 10 | 89.01 FPS | 再现纯黑，ErrCnt=0 |
| 12-20 | 720p90 重启后系统 3A，no-lsc | 10 × 2 | 90.99 / 89.01 FPS（短测） | 每轮丢 1 个缓冲区，ErrCnt=0，两张末帧均可辨识现场颜色 |
| 12-20 22:23 | HDMI 修复并安装保护后，720p90 NV12 | 跳过 90，检查 10 | 89.02 FPS（短测） | Y 0–255，UV 46–198，丢 1 个缓冲区，ErrCnt=0，最高 59.153°C，末帧已导出 |

温度监控原始记录仅保留在本地 `imx415-shutdown-diagnostic.log`。板载温度阈值为 75°C 和 85°C 被动散热、115°C Linux 临界温度、120°C 硬件关断温度。用户态能读取的是电源配置值，尚无输入端实际电压波形，因此不能确认供电异常。后续复现时同时记录采集、温度、内核日志，必要时实测板卡输入电压。

## 720p90 连续采集 30 分钟（2026-12-20）

LubanCat-4 V1 使用 Linux 6.1.172 和 IMX415 CAM0。采集从 22:30:27 持续到 23:00:27（北京时间），通过 V4L2 MMAP 从 /dev/video11 读取 1280×720 NV12。持续 1,800.010 秒，共 162,011 帧，正常执行 STREAMOFF，退出码为 0。原始日志在本地 stability-20261220-223027.log。

- 平均 90.005 FPS。按五分钟区间计算，帧率在 89.997–90.016 FPS 之间。用户态最大出队间隔 19.15 ms。
- 开流时序号从 4294967294 跳到 0，间隔 11.3 ms。测试程序将该跳变计入通用错误计数 errors=1，后续序号连续，错误计数未再增加。
- 每秒抽查一帧像素，共 1,800 次，未检出全黑或相邻抽样相同。ISP 1,801 次采样的 ErrCnt 均为 0。采集日志未记录 Oops、Panic 或超时，测试前后 boot ID 一致。
- 所监测温区的峰值为 61.0°C，结束时各温区最高温度为 38.8°C。MemAvailable 在约 11.46–11.68 GiB 之间波动，结束时高于起点。

本轮未复现意外关机。测试期间未测量板卡输入电压，历史关机原因仍待定位。见 [Issue #9](https://github.com/amazingsoul2/imx415-lubancat/issues/9)。

## IMX415 与 YOLOv5s 联调（2026-12-21）

板载模型为现有机器人项目的 yolov5s.rknn，输入 640×640 RGB，采集端为 /dev/video11 的 1280×720 NV12，RGA 执行色彩转换和缩放，三个 RKNN worker 分别绑定三核。以下采用同一块 LubanCat-4 V1 和 6.1.172 内核。

- 独立基准程序测得单核 120 帧用时 3.754 秒，31.97 FPS。三核并发采集窗 60 秒，收到、提交和完成推理均为 5,389 帧，任务队列丢弃 0，排空后总耗时 60.0355 秒，整体约 89.76 FPS。推理路径平均耗时 27.43 ms，P95 29.83 ms。该基准未统计完整摄像头序号或评估检测精度。
- 首轮临时基准编译未正确指定标签路径，旧后处理尝试读取原板卡路径后发生 SIGSEGV。正确传递编译宏后通过。实时应用随后将标签一次性初始化改为线程安全，缺少标签时抛出明确错误，并修正 NMS 中排序索引和重叠候选抑制方向。
- 实时窗口复用机器人项目的既有应用，增加 robot.imx415-720p90.conf 和状态栏，显示检测框、采集/推理/显示 FPS、推理耗时、用户态取帧至结果耗时、累计队列丢弃、序号间隙、最高温区温度和 NPU 频率。通过实际画面确认检测框能显示。每核心负载接口需 root，当前显示 N/A。
- 调整预览刷新时机之后，连续 46 次秒级采样的后 45 次中位值为采集 89.93 FPS、推理 89.96 FPS、显示 26.97 FPS。最新采样累计队列丢弃 12，采集序号间隙 49，ISP ErrCnt=0。采样最高温度 75.8°C。图形显示负载下存在短时帧率下降，推理精度和持续稳定性待专项测试。
- 用户在实时检测窗口运行期间观察了三颗 NPU 的硬件负载。改变识别物体数量后，各核占用率大致保持在 70%–72%，三核负载接近。该结果为用户现场观察，尚无逐秒原始读数。固定 640×640 输入下，模型主干计算量基本固定，检测候选数量变化主要影响后处理开销。

应用日志和现场图像仅保留在本地。推流关闭，应用改动位于 rkproject 工作区。

### 桌面物品连续检测（2026-12-21）

使用实时窗口和三核 NPU，在 00:51:52 启动，01:08:04 正常退出（退出码 0）。测试程序统计有效时长 969.57 秒，达到 15 分钟目标。

- 收到 87,343 帧，应用完成 87,327 次推理，显示 26,928 帧。任务队列累计丢弃 13 帧，捕获序号间隙累计 40，退出时另有 3 个任务未收集结果。
- 965 次秒级采样，排除第一轮启动采样后，采集与推理帧率中位值均为 89.99 FPS，显示帧率中位值为 27.945 FPS。
- 采样最高温度 70.2°C，ISP 错误计数峰值 0，正常关流。
- 识别日志包含 bottle、tv、mouse、person 等类别，也出现 suitcase、handbag、sink 等候选类别。检测事件数包含同一物体在连续帧中的重复识别，现场物品类别及准确率尚未逐项核验。
- 原始统计和逐秒数据保存在本机机器人项目的 out/desktop-test-20261221-005152-137651/，测试脚本为 scripts/test-imx415-desktop.py。

### MPP H.264 编码初步验证（2026-12-21）

在独立临时程序中复用机器人项目 V4l2Capture 与 MppEncoder，1280×720 NV12 输入，90 FPS 和 8 Mbps CBR 配置。180 帧输入全部返回编码包，无空包，耗时 2.051 秒，编码包吞吐约 87.76 FPS（含启动与收尾）。ISP ErrCnt=0。

裸 H.264 经 ffprobe 解码计数为 180 帧、1280×720，但 r_frame_rate 读数为 180/1。以 90 FPS 指定输入时间基封装 MP4 后，帧数仍为 180，时长 2.000 秒，平均和标称帧率均为 90/1。裸流时序标记和应用封装时间戳仍需专项核查。文件仅保存在本机 /tmp/imx415-mpp.lk1KaS/。本轮为独立编码短测，尚需结合 YOLO 与编码队列进行持续验证。

### 联合录像和推流配置准备（2026-12-21）

机器人应用工作区已准备 record、rtmp、record-rtmp 三种 720p90 配置及 scripts/run-imx415-output.py 启动入口。录制和推流共用 MPP 编码器，录像保存 H.264 裸码流并在停止后按配置帧率封装 MP4，RTMP 地址可通过环境变量注入。配置采用 8 Mbps 和 H.264 Level 4.2。原来的检测配置仍可直接使用。

本轮按用户安排未启动摄像头或网络推流。已完成程序编译、三种配置解析、既有 180 帧码流的本地 MP4 和 FLV 封装验证，两份输出均计数 180 帧，平均帧率 90 FPS。FLV 离线封装仍提示个别数据包时间戳未设置，需要在后续真实 RTMP 测试中核实。应用代码尚未提交至机器人仓库，联合负载验收待进行。

### YOLO 与 MPP 同时运行及本地录像（2026-12-21）

使用 record 配置，关闭窗口及网络推流，启动约 60 秒。采集 5,349 帧，完成并收集 5,346 次 YOLO 推理，退出时 3 个 pending。NPU 任务队列丢弃 0，采集序号间隙 4。MPP 提交和非空编码包均为 5,349，编码队列丢弃及空包均为 0。采集和推理帧率的秒级中位值均为 89.98 FPS（排除首次启动样本），推理路径耗时中位值 27.83 ms，DQBUF 至结果中位值 36.65 ms。峰值温度 68.4°C，ISP ErrCnt=0，退出码 0。

最终 MP4 全部解码计数 5,349 帧，H.264 Level 4.2、1280×720、标称及平均帧率 90/1、时长 59.433 秒，视频码率 7,993,795 bps。第 30 秒抽帧目视正常。固定帧率封装的时长取决于实际编码帧数。原始文件及日志位于本机机器人项目 out/recordings/20261221-161640-460888/，现场视频不上传。后续需验证真实 RTMP 接收时的网络传输、时间戳和丢帧。

### RTMP 本机回环联调（2026-12-21）

FFmpeg 使用 RTMP listen 模式监听本机回环端口，机器人应用采用 rtmp 配置连续运行约 15 秒。采集 1,311 帧，收集 1,308 次 YOLO 推理结果，NPU 队列丢弃 0。MPP 提交 1,311 帧、编码 1,293 个非空包，编码队列在启动阶段丢弃 18 帧，随后保持稳定。接收端 FLV 完整解码计数 1,293 帧，1280×720 H.264，平均帧率 90/1，时长 14.367 秒。时间戳抽查以约 11 ms 递增。峰值温度 64.7°C，ISP ErrCnt=0，收发进程退出码均为 0。关闭连接有 demux I/O 提示，发送端存在首个数据包时间戳和 FLV 非可寻址输出头部更新提示。后续需完善时间戳、启动队列和 Windows 实际网络验收。现场数据保留本地。

### Windows 热点 RTMP 首次联调（2026-12-21）

Windows 的 ffplay 收到 H.264 1280×720 流并显示画面，用户观察到画面随后停住。发送端首个 FFmpeg 会话在开流后约两秒内结束，后续多次连接未建立。采集 5,366 帧，收集推理结果 5,360 次，编码 4,338 个非空包，编码队列丢弃 1,028 帧，ISP ErrCnt=0。编码包数量统计发生在网络发送前。最高采样温度 70.2°C。

ffplay 运行在单连接监听模式。发送端在管道等待超时等写入失败时会结束 FFmpeg，首个连接中断的具体触发条件尚未确认。下次先用已有 MP4 实时发送做对照，并检查接收画面和接收帧数。发送端原始日志保存在本机机器人项目 out/recordings/20261221-163210-101236/pipeline.log。

### Windows 热点 RTMP 录像对照（2026-12-21）

重开 Windows ffplay 后，使用 FFmpeg 以原速将本地 720p90 MP4 直接推送到 Windows。发送程序正常退出，累计输出 5,349 帧，媒体时长 59.433 秒，平均码率约 8 Mbps，未报告丢帧或补帧。发送过程中 TCP 保持连接，部分采样的发送队列接近 2 MB，有短时回压。用户确认 Windows 端持续播放，肉眼观察较流畅。ffplay 在播放时刻 54.77 秒的状态行显示 fd=1768（播放器累计丢弃的显示帧）和 vq=937 KB，因此尚未验证 Windows 能逐帧显示 90 FPS。录像直推使用 MP4 原有时间戳，且绕过实时采集、编码和应用管道。该对照将实时推流的排查重点缩小到应用的 FFmpeg 输入、时间戳及网络回压处理，首次连接中断的触发条件仍待确认。

## Issue 处理流程

```mermaid
flowchart TD
    A["记录板卡、内核、复现步骤和日志"] --> B{"已有相同 Issue 吗？"}
    B -->|有| C["补充证据，必要时重新打开"]
    B -->|无| D["新建 Issue，关联问题总表"]
    C --> E["定位原因，修改驱动或配置"]
    D --> E
    E --> F["编译并在板端复测"]
    F --> G{"达到验收条件了吗？"}
    G -->|失败| H["记录失败条件和新证据"]
    H --> E
    G -->|待实测| I["提交当前进展，保持 Issue 开放"]
    I --> F
    G -->|通过| J["更新复盘和实测结果，推送关联提交"]
    J --> K["在 Issue 中记录验证结果并关闭"]
```

例如 [#12](https://github.com/amazingsoul2/imx415-lubancat/issues/12) 已完成临时目录恢复测试，仍需验证真实系统更新后的 HDMI 显示和 CAM0 取流。

## 后续排查记录

见 [720p90 彩色图像输出](720p90彩色图像.md)。新问题和已有问题的变化在本目录续记，明确区分已验证结果与候选方案。

## 2026-12-28 4K30 基线测试准备

CAM0 设备树节点存在，当前启动配置仍为 1080p60 overlay 叠加 720p90 实验 overlay。运行中的 I²C 设备 `1-001a` 未绑定驱动，CIF 媒体图无传感器链接，ISP 主路径格式为 0×0，本轮尚未开流。离线合并板载 DTB 和 4K30 原厂 overlay 通过，CAM0 节点为 `okay`、兼容名为 `sony,imx415`。下一步从本机管理员终端切换至单独的 CAM0 4K30 overlay，冷启动后复查绑定及媒体图，再测 3840×2160 NV12 的采集帧率。

同日重启后已完成 4K30 短测。I²C 1-001a 绑定原厂 imx415，传感器媒体格式 3864×2192 RAW10，帧间隔 10000/300000 s；ISP 主路径 /dev/video11 输出 3840×2160 NV12。关闭预览、推理和录像，采集 120 帧到 /dev/null，命令约 4.23 秒完成。V4L2 启动报告丢弃 1 个缓冲区，后续无新增丢帧报告，末次报告 30.33 FPS；ISP ErrCnt 为 0。原始日志 4k30-capture.HIqYsS.log 保存在本机。

### 4K60 模式

外置模块 00.01.0b 增加 DT 模式 12，传感器输出 3864×2192 RAW10，四条 MIPI 通道各 1.782 Gbps，HMAX 550、VMAX 2250。用原厂 CAM0 4K30 overlay 加 4K60 overlay 选择此模式。发布源码保留已有 4K60 overlay 的模式编号。

#### 4K60 实机短测

2026-12-28，模式 12、驱动 00.01.0b 加载成功。CIF /dev/video0 采集 180 帧 3840×2160 RAW10，V4L2 报告 60.00 FPS，运行中 CRC、ECC2、size err、overflow 和带宽不足计数为 0，每次启流仍有一次 SoT 同步错误。ISP /dev/video11 输出 3840×2160 NV12，采集 180 帧约 3.18 秒完成，报告 59.02、59.51 FPS，前两次报告累计丢 1 个缓冲区。运行中 ISP ErrCnt 为 0，CIF CRC 为 0。另一次跳过前 60 帧后保存 3 帧，Y 范围 0–255，UV 范围 41–190，确认非全黑且有色度变化。仍有在线 ISP 垂直消隐不足 1 ms 的告警。持续稳定性与实际预览效果待验证。

原始日志 4k60-raw.WLAJ2B.log 和 4k60-nv12.F2GpiP.log 保存在本机。

桌面 Wayland 环境可尝试 GStreamer 的 v4l2src、fpsdisplaysink 和 waylandsink 直接预览，选择 3840×2160 NV12、60/1、io-mode=dmabuf，终端显示渲染帧率。该预览命令尚待实际运行验证。

## 2026-12-28 4K60 录像及异常重启监测

GStreamer 使用 v4l2src DMABUF、MPP H.264、MP4 mux 录制 600 帧，实际文件为 3840×2160，时长 20.570 s，平均 29.17 FPS，标称为 60 FPS。运行中 ISP ErrCnt 为 0，最高采样温度 55.5°C，ISP 主路径累计出现大量 frameloss，记录到输出 NM12 多平面缓冲区，原因仍待定位。录像正常停流于 16:31:36。该次启动的系统日志最后记录于 16:32:21，未找到系统级正常关机/重启流程，也未找到对应的 panic、Oops、临界温度或低压告警。之后出现 16:34 和 16:37 的启动记录。供电瞬态、复位和内核故障均需进一步证据，不能根据日志中断确定原因。已按用户要求暂停相机测试。

独立监测程序 tools/board-monitor.py 每秒读取温度、CPU 统计及频率、DDR/GPU/NPU 频率、内存、可用电源与 hwmon 状态、看门狗状态、CIF/ISP proc 计数及磁盘空间，不打开摄像头设备。另以 dmesg --follow-new 持续读取内核日志，每秒将样本和新内核日志 fsync 至存储。按 boot ID 建目录，保存启动信息与上一轮系统/内核日志，并按开机小时滚动文件。连续详细采样和内核日志保留 7 天，启动快照保留。原始监测数据在 问题记录/board-monitor/（本地忽略 Git）。USB-C source 电源节点 online=0、voltage_now=0、current_now=0，不能据此测得板端电源电压、电流或瞬时跌落。

16:45:10 已通过 systemd user service imx415-board-monitor.service 启动并启用，loginctl Linger=yes，重启后可在登录前启动，监测进程异常退出后自动重启。当前空闲采样温度约 44–52°C，ISP 中断计数 0，监测正常，未启动相机采集。下一次用户确认可以测试后，再检查监测持续更新并启流。

实时查看：journalctl --user -u imx415-board-monitor.service -f -o cat

服务状态：systemctl --user status imx415-board-monitor.service

停止监测：systemctl --user disable --now imx415-board-monitor.service

### 2026-12-28 空闲基线及分级负载复测

16:45:10 至 16:52:16 空闲监测 427 个样本，跨度 426 s、最大采样间隔 1.01 s，最高温度采样范围 35.2–55.5°C，最低可用内存 12877 MiB。boot ID 保持一致，未出现新重启。16:52:34 开始 RAW10、NV12 分别采集 180 帧，均约 3.18 s 正常退出。RAW10 60.00 FPS、NV12 59.50 FPS（启动丢 1 个缓冲区），CSI CRC、ISP ErrCnt 均为 0。分级测试原始日志 4k60-staged-20261228-165234.log 保存在本机。

16:53:31 至 16:53:42 使用现有 V4l2Capture 和 MppEncoder 直接导入单平面 NV12 DMA-BUF，绕过推理和 GStreamer。预热 30 帧后捕获并编码 600 帧，首末帧间隔 9.98317 s。H.264 High Level 5.2，目标码率 40 Mbps。封装 MP4 后 ffprobe 核对为 3840×2160、600 个视频包、60/1 FPS、10.000 s、49444907 字节，前后两个片段抽样解码成功。监测覆盖 11 个样本，最高温度 54.538°C，ISP ErrCnt、CSI CRC、采样中 frameloss 均为 0，boot ID 未变化。临时录制程序的 uint32 序号差值统计在后半段出现 2^32 累计值，说明序号存在异常或重复计数，未保存逐帧序号，不能由该计数得出准确的序号缺帧数。MP4 封装采用 60 FPS 固定时间基准。录像和计时日志位于 rkproject/out/recordings/imx415-4k60-direct-J1j2xk7s/，对应 boot ID 的持续监测日志仍在 问题记录/board-monitor/。本轮采集已停止，监测服务继续运行。
