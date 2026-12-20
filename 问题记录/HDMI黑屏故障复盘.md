# 鲁班猫 4 HDMI 无信号故障复盘与修复记录

- 故障日期为 2026 年 12 月 20 日
- 开发板型号为 Embedfire LubanCat-4 V1（RK3588S）
- 操作系统为 Ubuntu 26.04.1 LTS（Resolute Raccoon）
- 内核版本为 `6.1.172`（aarch64）
- 摄像头开发环境为 CAM0 IMX415 1280×720 @ 90 fps，自定义驱动 `imx415_dev.ko`
- 故障处理结果为恢复缺失的自定义设备树插件，重启后用户确认图形界面恢复显示。

## 1. 故障现象

开发板接上网线后，外接 HDMI 显示器黑屏，显示器背光亮着并提示无信号。此前这块开发板也出现过 HDMI 闪屏和间歇性黑屏。

排查过程中还观察到有线网络不稳定。Windows 显示以太网链路为 1 Gbps，但 Ping 和 SSH 间歇性超时。即使拔下 HDMI，只接电源和网线，第二轮 Ping 的丢包率仍为 50%，第三轮为 40%。

后来 Windows 和鲁班猫连接到同一个手机热点，通过热点分配的地址成功登录 SSH，取得了足够的系统日志。

最终确认 HDMI 黑屏的直接原因是启动时设备树插件加载失败，而网络不稳定的具体原因仍有待独立排查。

## 2. 故障根因

### 2.1 自定义摄像头设备树插件缺失

当前启动配置文件位于：

```text
/boot/firmware/uEnv/uEnv-lubancat-4.txt
```

其中两条与 CAM0 有关的启用配置如下：

```ini
dtoverlay=/dtb/overlay/rk3588s-lubancat-4-cam0-imx415-1920x1080-60fps-overlay.dtbo
dtoverlay=/dtb/overlay/rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo
```

第一条是摄像头的基础采集插件，第二条是在基础插件之上应用的自定义 720P 90FPS 配置。

检查时，第一条对应的文件存在，第二条对应的文件不存在：

```text
MISSING /dtb/overlay/rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo
```

这里的 `/dtb/overlay/` 是 U-Boot 内部相对于启动分区根目录的路径。Linux 挂载启动分区后，对应的实际路径是：

```text
/boot/firmware/dtb/overlay/rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo
```

启动分区中的内核、initrd、基础 DTB 和大量官方 DTBO 的修改时间均为 2026-12-20 20:58，而自定义插件源码和项目目录中的编译产物仍然存在。由此推测启动分区在一次文件更新过程中移除了自定义 DTBO。具体触发该批量更新的操作还没有从日志中查明。

### 2.2 U-Boot 的插件加载失败回退机制

该镜像把启动分区挂载到了 `/boot/firmware`，其启动脚本为：

```text
/boot/firmware/boot.cmd
/boot/firmware/boot.scr
```

读取 `boot.cmd` 得到以下实际代码（保留故障相关部分）：

```sh
load ${devtype} ${devnum}:${distro_bootpart} ${fdt_addr_r} /dtbs/rockchip/${fdtfile}
fdt addr ${fdt_addr_r} && fdt resize 0x40000

if dtoverlay ${load_addr} ${ubuntu_env_size} ${devtype} ${devnum}:${distro_bootpart}; then
    echo "Device tree overlays applied"
else
    echo "Error applying device tree overlays, restoring original device tree"
    load ${devtype} ${devnum}:${distro_bootpart} ${fdt_addr_r} /dtbs/rockchip/${fdtfile}
fi
```

一旦 `dtoverlay` 命令失败，脚本就重新加载基础 DTB。这使得此前已经合并成功的 HDMI、DP、摄像头及其他插件配置也会被丢弃。

本次基础设备树为：

```text
/boot/firmware/dtbs/rockchip/rk3588s-lubancat-4-v1.dtb
```

基础设备树里的 HDMI 控制器默认处于禁用状态，需要 HDMI 插件将控制器和对应的显示连接配置启用。

### 2.3 完整故障链路

```mermaid
flowchart TD
    A["系统触发 initramfs 更新"] -.-> B["厂商脚本重建 overlay 目录"]
    B -.-> C["uEnv 引用的 720p90 DTBO 缺失"]
    C --> D["U-Boot 加载插件失败，回退到基础 DTB"]
    D --> E["HDMI 节点为 disabled"]
    E --> F["VOP2 无法创建 CRTC，DRM 绑定失败"]
    F --> G["HDMI 无信号，图形会话启动失败"]
    G --> H["通过 SSH 核对 uEnv 和插件文件"]
    H --> I["用项目中的 DTBO 试合并全部 6 个插件"]
    I -->|通过| J["补回缺失文件，核对 SHA-256"]
    J --> K["用启动分区文件再次合并，确认 HDMI、DP 和 CAM0 启用"]
    K -->|通过| L["重启后 HDMI 恢复显示"]
```

虚线表示根据更新日志、文件时间及厂商脚本推断的覆盖过程，现场缺少文件删除审计记录。实线表示故障表现和本次恢复步骤。

[查看插件自动恢复流程](../README.md#插件自动恢复) · [跟踪防复发验证 #12](https://github.com/amazingsoul2/imx415-lubancat/issues/12)

## 3. 排查过程与关键证据

### 3.1 确认系统能启动并建立 SSH

有线链路反复超时。将两台设备连接至同一手机热点，通过热点设备列表确认开发板地址，再通过 SSH 登录。

### 3.2 检查图形服务及 DRM 输出

登录 Linux 后执行：

```bash
uptime
systemctl get-default
systemctl status gdm --no-pager -l
loginctl list-sessions --no-pager
ls -l /dev/dri /sys/class/drm
```

结果显示系统的默认启动目标为 `graphical.target`，GDM 服务状态为 `active (running)`，但没有本地图形会话。

当时的 DRM 设备如下：

```text
card0 -> ../../devices/platform/fb000000.gpu-panthor/drm/card0
card1 -> ../../devices/platform/fdab0000.npu/drm/card1
renderD128 -> ../../devices/platform/fb000000.gpu-panthor/drm/renderD128
renderD129 -> ../../devices/platform/fdab0000.npu/drm/renderD129
```

GPU 和 NPU 均注册成功，但缺少 HDMI、DP 等显示接口对应的 DRM connector。即使 HDMI 线没插入，正常注册的物理显示接口也应能够在 `/sys/class/drm` 中查到，并显示连接状态。

### 3.3 查看内核显示驱动日志

```bash
sudo dmesg | grep -Ei 'drm|hdmi|edid|vop|display|gpu'
sudo journalctl -b -u gdm --no-pager
```

内核日志中最关键的原始错误如下：

```text
rockchip-vop2 fdd90000.vop: [drm:vop2_create_crtc] *ERROR* No crtc register, please check dts config
rockchip-drm display-subsystem: failed to bind fdd90000.vop (ops vop2_component_ops): -19
rockchip-drm display-subsystem: adev bind failed: -19
```

CRTC 是 DRM/KMS 显示管线中的扫描输出控制器。VOP2 无法从当前设备树建立有效的显示管线，导致 Rockchip DRM 显示子系统绑定失败。错误码 `-19` 对应 `ENODEV`。

GDM 日志也印证了这一故障：

```text
Gdm: GdmDisplay: Session never registered, failing
Gdm: GdmLocalDisplayFactory: maximum number of display failures reached. Giving up.
```

### 3.4 检查正在运行的设备树

```bash
tr -d '\000' < /proc/device-tree/model
echo
tr -d '\000' < /proc/device-tree/hdmi@fde80000/status
echo
```

实际输出：

```text
Embedfire LubanCat-4 V1
disabled
```

HDMI 控制器在正在运行的设备树中为 `disabled`，与启动配置中已经启用 HDMI 插件的情况不一致。

这让排查重点转向 U-Boot 的设备树插件加载逻辑。

### 3.5 核查所有已启用的插件

```bash
cfg=/boot/firmware/uEnv/uEnv-lubancat-4.txt

while IFS= read -r line; do
    path=${line#dtoverlay=}
    if [ -f "/boot/firmware$path" ]; then
        echo "OK $path"
    else
        echo "MISSING $path"
    fi
done < <(grep '^dtoverlay=' "$cfg")
```

实际检查结果：

| 插件 | 故障时状态 |
| --- | --- |
| rk3588-lubancat-i2c5-m3-disable-overlay.dtbo | 存在 |
| rk3588-lubancat-i2c6-m3-disable-overlay.dtbo | 存在 |
| rk3588s-lubancat-4-hdmi0-vp0-overlay.dtbo | 存在 |
| rk3588s-lubancat-dp0-vp1-overlay.dtbo | 存在 |
| rk3588s-lubancat-4-cam0-imx415-1920x1080-60fps-overlay.dtbo | 存在 |
| **rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo** | **缺失** |

## 4. 修复过程

### 4.1 找回自定义摄像头插件

在仓库根目录执行以下步骤。自定义 DTS 和编译后的 DTBO 位于以下目录。

```text
./arch/arm64/boot/dts/rockchip/overlay/
```

对应的文件名：

```text
rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dts
rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo
```

自定义 DTS 内容：

```dts
// SPDX-License-Identifier: GPL-2.0
/dts-v1/;
/plugin/;

/* Apply after the original CAM0 IMX415 capture overlay. */
&dcphy0_imx415 {
    compatible = "sony,imx415-dev";
    rockchip,imx415-capture-mode = <10>;
    rockchip,camera-module-lens-name = "IR0147-50IRC-8M-F20-720p90";
};
```

它只对 CAM0 IMX415 的设备树节点进行补充配置，用于匹配自定义驱动、选择采集模式并指定镜头参数。源码中没有直接修改 HDMI 显示节点。

### 4.2 离线验证完整设备树

开发板安装了 `fdtoverlay`、`fdtget` 和 `dtc`。修复前使用 `fdtoverlay` 在临时目录中，按当前启动配置的顺序模拟合并全部插件。最后一个缺失文件临时使用项目目录中的 DTBO 作为输入。

以下是可复现的验证命令：

```bash
src="./arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo"
base=/boot/firmware/dtbs/rockchip/rk3588s-lubancat-4-v1.dtb
overlay=/boot/firmware/dtb/overlay
merged=$(mktemp --suffix=.dtb)

fdtoverlay -v -i "$base" -o "$merged" \
    "$overlay/rk3588-lubancat-i2c5-m3-disable-overlay.dtbo" \
    "$overlay/rk3588-lubancat-i2c6-m3-disable-overlay.dtbo" \
    "$overlay/rk3588s-lubancat-4-hdmi0-vp0-overlay.dtbo" \
    "$overlay/rk3588s-lubancat-dp0-vp1-overlay.dtbo" \
    "$overlay/rk3588s-lubancat-4-cam0-imx415-1920x1080-60fps-overlay.dtbo" \
    "$src"

fdtget "$merged" /hdmi@fde80000 status
fdtget "$merged" /dp@fde50000 status
fdtget "$merged" /i2c@fea90000/dcphy0-imx415@1a status
fdtget "$merged" /i2c@fea90000/dcphy0-imx415@1a compatible
fdtget -t i "$merged" /i2c@fea90000/dcphy0-imx415@1a rockchip,imx415-capture-mode
```

验证结果为：

```text
okay
okay
okay
sony,imx415-dev
10
```

全部六个 DTBO 能够成功合并，说明自定义 720P90 插件与当前版本的基础 DTB 和 HDMI 插件兼容。

### 4.3 恢复缺失的 DTBO

确认离线合并没有问题后，将项目目录中的已编译 DTBO 恢复到启动配置原来引用的位置：

```bash
name=rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo
src="./arch/arm64/boot/dts/rockchip/overlay/$name"
dest="/boot/firmware/dtb/overlay/$name"

sudo install -o root -g root -m 0644 "$src" "$dest"
sha256sum "$src" "$dest"
sudo sync
```

实际恢复后，源文件和目标文件的 SHA-256 均为：

```text
8b68cd27e9b17c8afde76820e1f6750ecbf84c221d4d5b1e64b9d338ddfc1258
```

随后再次检查全部启用的插件，确认六个文件全部存在，并直接使用启动分区内的文件重新执行完整合并，HDMI、DP、CAM0 的状态均为 `okay`。

### 4.4 确认自定义 IMX415 内核驱动

```bash
modinfo imx415_dev
```

实际检查结果：

```text
filename: /lib/modules/6.1.172/extra/imx415_dev.ko
description: Sony imx415 sensor driver
alias: of:N*T*Csony,imx415-devC*
name: imx415_dev
vermagic: 6.1.172 SMP mod_unload modversions aarch64
```

说明自定义驱动文件仍安装在当前内核对应的模块目录中，并且模块版本与当前内核匹配。

### 4.5 重启及恢复确认

```bash
sudo sync
sudo reboot
```

重启后鲁班猫重新连接手机热点，Windows 连续三次 Ping 均成功。用户随后确认外接 HDMI 显示器已恢复图形界面。

本次实际修复仅需恢复缺失的 DTBO 文件。保留了原启动配置中 CAM0 基础插件和 720P90 自定义插件的顺序。

## 5. 修复后的验证

| 验证项目 | 结果 |
| --- | --- |
| 自定义 DTBO 恢复至启动分区 | 成功，SHA-256 校验一致 |
| 全部六个已启用的设备树插件文件存在 | 成功 |
| 完整设备树离线合并 | 成功 |
| 合并后的 HDMI 和 DP 状态 | `okay` |
| 合并后的 CAM0 状态及驱动匹配 | `okay`、`sony,imx415-dev` |
| 自定义采集模式 | `10` |
| 自定义驱动文件与当前内核版本 | 匹配 |
| 重启后 Wi-Fi 可达 | 成功 |
| 外接显示器图形界面 | 用户确认恢复 |
| 重启后的实际摄像头 720P90 取流和帧率 | 尚未实测 |
| 重启后的设备树、DRM 和内核日志 | 尚未完整回读，显示恢复已由用户确认 |

后续可使用以下命令检查实际运行状态：

```bash
# HDMI 控制器的运行时设备树状态应为 okay
tr -d '\000' < /proc/device-tree/hdmi@fde80000/status
echo

# HDMI 显示器接入后，相应输出状态应为 connected
for f in /sys/class/drm/card*-*/status; do
    [ -r "$f" ] && printf '%s: %s\n' "$f" "$(cat "$f")"
done

# 检查图形登录服务和本地图形会话
systemctl status gdm --no-pager
loginctl list-sessions --no-pager

# 检查摄像头驱动、媒体设备和格式
modinfo imx415_dev
lsmod | grep imx415
media-ctl -p
v4l2-ctl --list-devices
```

## 6. 后续维护建议

### 6.1 保留摄像头插件的源码与构建产物

将自定义 DTS、DTBO 和内核驱动源码统一保存到开发项目中，并通过 Git 管理。当前项目目录内已有源码及 DTBO，可以在启动分区更新后重新部署。

如果后续内核版本发生变化，需要针对新版本重新验证或构建自定义驱动。若基础 DTB 有更新，也需要重新验证 overlay 的符号引用及合并结果。

### 6.2 更新启动文件后检查插件引用

在更新内核或设备树之后、重启之前，运行第 3.5 节中的文件存在性检查，再执行一次完整的 `fdtoverlay` 合并测试。对于鲁班猫当前这套 U-Boot 启动逻辑，一个丢失或不兼容的插件可能造成所有已加载插件一起失效。

### 6.3 有线网络和供电问题

排查期间使用的 vivo 66W 手机充电器在 5V 档位标注的输出能力是 2A（10W）。有线通信曾反复出现丢包和 SSH 超时，系统启动日志中也检测到多次启动记录。

HDMI 故障已具备明确的软件故障证据，并通过补回设备树插件恢复。供电是否造成此前的网络异常或系统启动不稳定，需要使用满足开发板供电要求的电源做单独的对照实验。

## 7. 本次故障涉及的关键路径

| 用途 | 路径 |
| --- | --- |
| 启动分区挂载目录 | `/boot/firmware` |
| 板级启动配置 | `/boot/firmware/uEnv/uEnv-lubancat-4.txt` |
| Ubuntu 启动配置软链接 | `/boot/firmware/ubuntuEnv.txt` |
| U-Boot 脚本源码 | `/boot/firmware/boot.cmd` |
| U-Boot 编译脚本 | `/boot/firmware/boot.scr` |
| 基础设备树 | `/boot/firmware/dtbs/rockchip/rk3588s-lubancat-4-v1.dtb` |
| 已部署设备树插件目录 | `/boot/firmware/dtb/overlay/` |
| 自定义 IMX415 驱动 | `/lib/modules/6.1.172/extra/imx415_dev.ko` |
| 实时设备树 | `/proc/device-tree/` |
| DRM 设备和连接器 | `/sys/class/drm/` |

## 8. 结论

此次故障源于自定义 720P90 IMX415 DTBO 在启动分区中缺失，而启动配置仍然引用该文件。U-Boot 的 overlay 加载过程因此失败并回退到基础 DTB，导致 HDMI 设备树配置未生效。

重新部署原始 DTBO，经离线验证全部启动插件能够成功合并后重启系统，最终恢复了本地图形界面，同时保留了 IMX415 720P90 自定义设备树和驱动。
