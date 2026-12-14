# LubanCat-4 V1 IMX415 驱动

在 RK3588S 的 CAM0 上开发 IMX415 驱动。`lubancat-base` 标记野火原始代码，`main` 保存自己的修改。源码取自 [LubanCat/kernel 的 lbc-develop-6.1 分支提交 7020846](https://github.com/LubanCat/kernel/tree/702084600d7412132ab92c93906abd2da41c9d3d)。驱动采用 GPL-2.0，许可文本见 [COPYING](COPYING)。

- [传感器驱动](drivers/media/i2c/imx415.c) 包含寄存器表、模式选择和 V4L2 控制。
- [CAM0 设备树](arch/arm64/boot/dts/rockchip/overlay/) 包含 1080p60 和 4K30 两个 overlay。

仓库保留内核相对路径，编译需要匹配的内核源码、配置和构建环境。上游快照为 6.1.99，板上内核为 6.1.172，编译前需核对差异。当前 CAM0 使用 4 Lane。源码里的 720p90 配置位于 2 Lane 模式表，尚待板上验证。

## 查看自己的修改

```bash
git diff lubancat-base -- drivers arch
git log --oneline --decorate
```
