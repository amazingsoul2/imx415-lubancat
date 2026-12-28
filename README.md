# LubanCat-4 V1 IMX415 驱动

在 RK3588S 的 CAM0 上开发 IMX415 驱动。`lubancat-base` 标记野火原始代码，`main` 保存自己的修改。源码取自 [LubanCat/kernel 的 lbc-develop-6.1 分支提交 7020846](https://github.com/LubanCat/kernel/tree/702084600d7412132ab92c93906abd2da41c9d3d)。驱动采用 GPL-2.0，许可文本见 [COPYING](COPYING)。

- [传感器驱动](drivers/media/i2c/imx415.c) 包含寄存器表、模式选择和 V4L2 控制。
- [CAM0 设备树](arch/arm64/boot/dts/rockchip/overlay/) 包含 1080p60、4K30、实验性 720p90 和独立测试模块匹配所需的 overlay。

仓库保留内核相对路径，编译需要匹配的内核配置和构建环境。上游快照为 6.1.99，板上内核为 6.1.172，编译前需核对差异。当前 CAM0 使用 4 Lane。

## 板端验证与故障跟踪

**30 分钟 720p90 连续采集已通过。** 162,011 帧，平均 90.005 FPS，ISP ErrCnt=0，未检出黑帧或重复抽样，最高温度 61.0°C。详见[稳定性测试记录](问题记录/README.md#720p90-连续采集-30-分钟2026-12-20)。

720p90 使用 `--720p90-no-lsc`，系统 3A 两轮短测为 90.99 和 89.01 FPS，均输出可辨识的 NV12 彩色画面。两份 IQ 配置由 `tools/` 下的脚本基于板载 1080p IQ 生成。

- [问题记录与实测结果](问题记录/README.md) · [GitHub Issues](https://github.com/amazingsoul2/imx415-lubancat/issues)
- [彩色画面排查](问题记录/720p90彩色图像.md) · [HDMI 无信号恢复步骤](问题记录/HDMI黑屏故障复盘.md)

**流程图**　[HDMI 黑屏与恢复](问题记录/HDMI黑屏故障复盘.md#23-完整故障链路) · [插件自动恢复](#插件自动恢复) · [Issue 处理流程](问题记录/README.md#issue-处理流程)

**更新 initramfs 后、重启前请检查 uEnv 引用的所有 DTBO。** 当前镜像可能重建整个 overlay 目录，缺失自定义 CAM0 插件会导致 U-Boot 回退到基础设备树，影响 HDMI 输出。

### 防止更新 initramfs 后丢失 CAM0 插件（#12）

已使用本仓库启动的 LubanCat-4 可在仓库根目录单独安装保护，立即检查当前配置，无需重启。

```bash
make overlay
sudo bash install-dev.sh --overlay-guard
```

常规安装也会部署该钩子。安装器先试合并，再缓存两份自定义 DTBO 至 `/usr/local/share/imx415-lubancat/`。系统运行 `zz-update-firmware` 后，`/etc/initramfs/post-update.d/zzz-imx415-overlay` 按 uEnv 选择要补回的文件，并用 fdtoverlay 和 fdtget 复查整个插件链。恢复原厂 uEnv 后，钩子会跳过未启用的自定义插件。

#### 插件自动恢复

```mermaid
flowchart TD
    A["厂商脚本重建插件目录"] --> B{"uEnv 启用自定义插件？"}
    B -->|否| C["跳过恢复"]
    B -->|是| D{"配置和依赖齐全？"}
    D -->|否| E["报错，重启前排查"]
    D -->|是| F{"DTBO 与缓存一致？"}
    F -->|是| G{"完整合并校验通过？"}
    F -->|缺失或不同| H{"缓存试合并通过？"}
    H -->|是| I["原子替换 DTBO"]
    I --> G
    H -->|否| E
    G -->|否| E
    G -->|是| J["输出 Verified 和插件数量"]
```

出现校验失败时，先按报错检查缺失文件和设备树兼容性，修好后执行 `sudo /etc/initramfs/post-update.d/zzz-imx415-overlay` 复核，成功后再重启。更新到其他内核版本还需单独确认模块匹配。若更新在厂商脚本执行中途被中断，需手动检查启动分区。

在已配置 720p90 的板上，可运行 `python3 tools/test-overlay-guard.py` 在临时目录模拟插件丢失和恢复。

## 在 LubanCat-4 上独立编译测试模块

当前板卡安装了 `linux-headers-6.1.172`，其中包含内核配置和 `Module.symvers`。
在仓库根目录执行以下命令：

```bash
make CC=aarch64-linux-gnu-gcc all overlay
modinfo ./imx415_dev.ko
```

测试模块的 I²C 驱动名为 `imx415_dev`，设备树匹配使用 `sony,imx415-dev`。
构建使用 `/lib/modules/$(uname -r)/build`，也可以通过 `KDIR` 指定匹配的内核构建目录。
Rockchip 摄像头快启及休眠唤醒相关头文件仅在对应内核功能启用时需要。

### 冷启动测试

2026-12-18，测试模块加载成功，热切换至测试驱动后读取芯片 ID `0xE0` 成功，但随后 CIF 在 `rkcif_set_default_fmt()` 中发生内核 Oops。日志中同时出现 `No link between dphy and sensor`。
发生 Oops 后请先恢复启动状态。当前 BSP 的摄像头链路涉及多个内置驱动，禁止通过热解绑、重绑继续测试。

以下方案让 CAM0 在冷启动时直接等待测试驱动。板上的 CIF 和 ISP 在 late initcall 阶段会清理尚未就绪的 notifier，因此通过内核参数跳过这两个清理函数，并通过 initramfs 尽早加载测试模块。

自动安装方式（编译完成后执行一次，安装完成后再手动重启）：

```bash
sudo bash install-dev.sh
```

脚本会备份 uEnv 和 initramfs 模块清单，安装测试模块、更新启动镜像、验证镜像包含模块，并安装和启用测试 overlay。如果刚刚已手动完成模块安装和启动镜像更新，可以执行 `sudo bash install-dev.sh --boot-config-only` 完成余下的启动配置。以下是等效的手动操作步骤。

1. 安装模块并加入 initramfs。

```bash
sudo install -D -m 644 imx415_dev.ko /lib/modules/$(uname -r)/extra/imx415_dev.ko
sudo depmod -a
grep -qxF imx415_dev /etc/initramfs-tools/modules || echo imx415_dev | sudo tee -a /etc/initramfs-tools/modules
sudo update-initramfs -u -k $(uname -r)
```

2. 安装测试 overlay 并备份板卡启动配置。板上的 initramfs 更新钩子会重新安装设备树文件，因此测试 overlay 必须在 `update-initramfs` 后复制。

```bash
sudo install -m 644 arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-dev-overlay.dtbo /boot/firmware/dtb/overlay/
sudo cp -n /boot/firmware/uEnv/uEnv-lubancat-4.txt /boot/firmware/uEnv/uEnv-lubancat-4.txt.before-imx415-dev
sudoedit /boot/firmware/uEnv/uEnv-lubancat-4.txt
```

3. 在 `bootargs=` 行末追加一个空格及以下内核参数。

```text
initcall_blacklist=rkcif_clr_unready_dev,rkisp_clr_unready_dev
```

在原 CAM0 1080p60 overlay 配置下方追加一行。

```text
dtoverlay=/dtb/overlay/rk3588s-lubancat-4-cam0-imx415-dev-overlay.dtbo
```

4. 重启后验证设备树、驱动匹配以及媒体链路。

```bash
sudo reboot
```

```bash
cat /proc/cmdline
tr '\0' '\n' </sys/bus/i2c/devices/1-001a/of_node/compatible
readlink /sys/bus/i2c/devices/1-001a/driver
sudo dmesg | grep -Ei 'imx415|notifier|Oops|Unable to handle|No link between'
sudo media-ctl -d /dev/media0 -p
sudo media-ctl -d /dev/media1 -p
```

确认没有 Oops 且媒体链路完整后，使用 ISP 主路径测试采集。

```bash
v4l2-ctl -d /dev/video11 --get-fmt-video
v4l2-ctl -d /dev/video11 --stream-mmap=4 --stream-count=600 --stream-to=/dev/null --stream-poll
```

2026-12-18 板上验证通过。`1-001a` 绑定 `imx415_dev`，传感器、CIF 和 ISP 的媒体链路完整。ISP 主路径输出 1920x1080 NV12，两次各采集 600 帧，稳定帧率分别为 60.00 和 59.99 FPS。每次启动报告丢弃一个缓冲区，后续采集未报告新的丢帧，ISP 错误计数为 0，未出现内核 Oops。1080p 模式的 `global_reg_list` 为空，开流时 `imx415_write_array()` 会误报 `write reg array error` 后返回成功，待修正该日志与错误处理。

恢复原厂配置时，恢复备份的 uEnv 文件并重启。

```bash
sudo cp /boot/firmware/uEnv/uEnv-lubancat-4.txt.before-imx415-dev /boot/firmware/uEnv/uEnv-lubancat-4.txt
sudo reboot
```

## 720p90 模式（重启后彩色输出已验证）

驱动版本 00.01.09 添加 4 Lane 模式索引 10，基于已经通过板上测试的 1080p60 RAW10 寄存器配置，并使用原厂 720p 窗口参数。HMAX 为 550、VMAX 为 1500，按 74.25 MHz 的内部时序时钟计算为 90 FPS。传感器窗口的 VMAX 最小要求为 `2880 / 2 + 46 = 1486`，当前配置满足该条件。参考 Sony IMX415-AAQR-C 数据手册 E19504 第 49、62–63 页。

| 参数 | 720p90 候选模式 |
| --- | --- |
| 传感器窗口 | 1284 × 720 |
| ISP 输出目标 | 1280 × 720 |
| 输入时钟 | 37.125 MHz |
| MIPI | 4 Lane，891 Mbps/lane |
| 数据格式 | SGBRG10 |
| `capture_mode` | 10 |

编译、安装并重启：

```bash
make CC=aarch64-linux-gnu-gcc all overlay
sudo bash install-dev.sh --720p90-no-lsc
sudo reboot
```

重启后先执行 `bash 问题记录/diagnose-isp-black.sh --current`。检查镜头名末尾为 720p90、IQ 比对一致，并查看问题记录中的同名 PNG。原 --720p90 选项用于开启 LSC 的对照测试。

确认画面后可测试 900 帧采集。

```bash
dmesg | grep -E 'imx415_dev|notifier completed|Oops'
media-ctl -d /dev/media0 -p
v4l2-ctl -d /dev/video11 --get-fmt-video
timeout 25s v4l2-ctl -d /dev/video11 --stream-mmap=4 --stream-count=900 --stream-to=/dev/null --stream-poll
```

切回之前的自定义 1080p60 模式时，当前板卡保留了原厂 1080p60 CAM0 overlay，使用默认的安装命令并重启即可。

```bash
sudo bash install-dev.sh
sudo reboot
```

## 查看自己的修改

```bash
git diff lubancat-base -- drivers arch
git log --oneline --decorate
```

## CAM0 4K60 纯采集

在鲁班猫 4 V1、Linux 6.1.172 上完成 3840×2160 短测。CIF RAW10 为 60 FPS，ISP NV12 约 59.5 FPS。直接使用 MPP 编码完成 600 帧、10 秒的 4K60 MP4。测试数据及异常重启监测见 [问题记录](问题记录/README.md#4k60-实机短测)。

启用原厂 CAM0 4K30 overlay 后，编译并安装 4K60 外置驱动。

```bash
make CC=aarch64-linux-gnu-gcc all overlay
sudo bash install-dev.sh --4k60
sudo reboot
```

开机后分别验证原始帧和 ISP 输出。

```bash
v4l2-ctl -d /dev/video0 --stream-mmap=6 --stream-count=180 --stream-to=/dev/null --stream-poll
v4l2-ctl -d /dev/video11 --get-fmt-video
v4l2-ctl -d /dev/video11 --stream-mmap=6 --stream-count=180 --stream-to=/dev/null --stream-poll
```

## CAM0 4K90 采集（2026-12-28）

**4K90 双 ISP 在线彩色 NV12 已完成 30 分钟连续实测，平均 90.162 FPS，共出队 162293 帧。** CAM0 使用 4 Lane、每 Lane 2.376 Gbps，RX skew=1。RAW10 连续 30 秒获得 2705 帧，序号连续，实际 90.119 FPS。双 ISP NV12 彩色场景验证通过，30 分钟测试正常停流、无重启，采样期间 CRC、ECC2、CIF 尺寸和 ISP 错误为 0。严格验收结果为 REVIEW，启动后发现 29 组帧序号与时间戳成对异常，见 [Issue #16](https://github.com/amazingsoul2/imx415-lubancat/issues/16)。

| 模式 | RAW10 | ISP NV12 |
| --- | --- | --- |
| 4K60 | 60 FPS | 约 59.5 FPS，已录制 MP4 |
| 4K82.5（实验） | 82.50 FPS | 在线输出超时，回读未持续 |
| 4K84 联合 ISP（实验） | CIF 约 83.8 FPS | 83.831 FPS，240 帧，彩色验证通过 |
| 4K90 联合 ISP | 90.119 FPS，30 秒 | 90.162 FPS，30 分钟，彩色验证通过，元数据异常待修复 |

驱动 00.01.10 使用已验证 RX skew=1 默认值。使用 `--4k90-unite` 选择模式 11 和联合 ISP（彩色短测已验证），`--4k90` 选择模式 11 单 ISP，`--4k82` 选择模式 13。4K60 保留模式 12。安装前需启用原厂 CAM0 4K30 overlay 并检查后台监测。

单 ISP 在线输入尺寸错误（[#14](https://github.com/amazingsoul2/imx415-lubancat/issues/14)）已在联合 ISP 在线短测中解除。自动回读缺缓冲后 DMA 槽地址覆盖（[#15](https://github.com/amazingsoul2/imx415-lubancat/issues/15)）及异常重启（[#9](https://github.com/amazingsoul2/imx415-lubancat/issues/9)）仍需跟踪。详见[问题记录](问题记录/README.md#4k90-双-isp-彩色在线输出实测)。

```mermaid
flowchart LR
    A[IMX415 4K90] --> B[MIPI D-PHY]
    B --> C[RKCIF 90 FPS RAW10]
    C -->|双 ISP 在线| H[联合 ISP 90.156 FPS NV12]
    C -->|单 ISP 在线| D[RKISP 输入尺寸错误]
    C -->|自动回读| E[DDR RAW 双缓冲]
    E --> F[RKISP 短时彩色 NV12]
    F -->|缓冲区归还| E
    E --> G[缺缓冲恢复时槽地址覆盖]
```

### 在线 ISP 长消隐对照

模式 14（`--4k84`）复用 4K90 的 2.376 Gbps/lane 接收配置与 HMAX=366，将 VMAX 默认值与最小值设为 2420。理论帧率为 83.830 FPS，垂直消隐为 228 行、约 1.124 ms。驱动 00.01.10 和对应 overlay 已通过板端编译、离线合并校验，实际出帧待验证。

```bash
make CC=aarch64-linux-gnu-gcc all overlay
sudo bash install-dev.sh --4k84
sudo reboot
```

开机后确认后台监测运行，再执行 240 帧 NV12 在线短测，脚本会记录 VBLANK、帧序号、帧率与内核日志，并恢复临时参数。

```bash
systemctl --user is-active imx415-board-monitor.service
sudo python3 tools/test-4k90-readback.py --online
```

恢复模式 11 时使用 `sudo bash install-dev.sh --4k90`，完成启动配置校验后重启。

### 双 ISP 联合处理对照

单 ISP 长消隐实测确认 1.281–1.329 ms 消隐时间，CIF 约 83.8 FPS，ISP 仍报输入尺寸错误且无 NV12 输出。相同模式 14 使用 `rkisp-unite` 后已完成 240 帧在线 NV12 采集，实测 83.831 FPS，ISP ErrCnt=0，实际彩色场景验证通过。后续约 30 秒基线试验期间板端异常重启，长时间稳定性待验，详见[问题记录](问题记录/README.md)。

```bash
make overlay
sudo bash install-dev.sh --4k84-unite
```

安装成功后重启。后台监测随系统启动，随后执行：

```bash
sudo python3 tools/test-4k90-readback.py --online --unite
```

切回单 ISP 长消隐模式使用 `sudo bash install-dev.sh --4k84` 后重启。

4K90 联合方案（`--4k90-unite`）已完成短测、彩色图像验证和 30 分钟连续采集，帧序号及时间戳异常待修复。

```bash
sudo bash install-dev.sh --4k90-unite
```

安装成功后重启，使用 `sudo python3 tools/test-4k90-readback.py --online --unite` 进行采集。测试脚本在采集期间同步写入状态日志和逐帧日志，`--frames` 支持 1–2700 帧。

### 4K90 连续稳定性测试

在已启动 `--4k90-unite`、后台板端监测正常、CAM0 空闲且主采集节点为 3840×2160 NV12 的板卡上，直接运行普通用户测试程序。程序临时编译 C 采集器，以 V4L2 MMAP 连续采集默认 1800 秒，使用单调时钟计时。每秒输出累计帧数、帧率、启动序号跳变、后续缺帧、缓冲错误、NV12 像素抽样、温度和 CIF/ISP 计数。采集期间同步写入日志和逐帧元数据，不保存原始视频。

```bash
python3 tools/test-4k90-stability.py
```

可独立后台启动，程序结束或异常中断后日志仍保留在 `问题记录/4k90-stability-*.log` 和对应 `.frames.log`。异常重启后结合 `问题记录/board-monitor/<boot-id>/` 还原最后状态。

```bash
systemd-run --user --unit=imx415-4k90-stability --property=Restart=no \
    /usr/bin/python3 "$PWD/tools/test-4k90-stability.py"
journalctl --user -fu imx415-4k90-stability.service
```

测试结束时输出 `PASS`、`REVIEW` 或 `INCOMPLETE`。PASS 要求正常 STREAMOFF、采集满指定时长、平均帧率 89.5–90.7 FPS、启动首秒以外无序号缺口或异常、无缓冲错误和全黑抽样、采样 CIF/ISP 错误为零且独立监测持续更新。启动 SoT 和重复/中性色度抽样也会记录，结合现场画面分析。

2026-12-28 22:41:40–23:11:40 实测连续 1800.004 秒、162293 帧、平均 90.162 FPS，1784 次像素抽样未检出全黑、重复或中性色度，独立监测最高温度 62.846°C，无重启。29 组异常均呈 `n → n+2 → n+2`，相邻驱动时间戳间隔约 22.2 ms、0 ms，而用户态出队持续约每 11 ms。实际异常帧图像内容仍需对应验证。详见[30 分钟测试记录](问题记录/README.md#4k90-双-isp-30-分钟连续采集实测)。

### 4K90 MP4 录像

在启用了 `--4k90-unite` 的鲁班猫上，关闭预览或其他采集程序，保持板端监测运行。需要 C++17 编译器、Rockchip MPP 开发库（含 `rockchip/rk_mpi.h` 和 `librockchip_mpp`）、FFmpeg 和 ffprobe。使用可访问摄像头和 MPP 设备的用户运行。

```bash
python3 tools/record-4k90.py
```

默认采集 2700 帧并保存 30 秒的 3840×2160、90 FPS H.264 MP4。可用 `--duration` 调整时长，用 `--output-dir` 指定新输出目录。默认在 `out/recordings/` 下创建带时间戳的目录，同时保存原始 H.264 码流和逐帧 CSV。脚本报告实际采集帧率和 V4L2 序号跳变，核对 MP4 的格式和包数后生成 `camera.mp4`。逐帧 CSV 保留驱动时间戳，MP4 使用固定的 90 FPS 时间基准。
