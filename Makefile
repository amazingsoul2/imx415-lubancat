ifneq ($(KERNELRELEASE),)

obj-m := imx415_dev.o
imx415_dev-y := drivers/media/i2c/imx415.o
ccflags-y += -DIMX415_DRIVER_NAME=\"imx415_dev\"
ccflags-y += -DIMX415_OF_COMPATIBLE=\"sony,imx415-dev\"

else

KDIR ?= /lib/modules/$(shell uname -r)/build
DTC ?= dtc
DEV_OVERLAY := arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-dev-overlay
DEV_OVERLAY_720P := arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay

DEV_OVERLAY_4K90 := arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-3840x2160-90fps-dev-overlay
DEV_OVERLAY_4K60 := arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-3840x2160-60fps-dev-overlay
DEV_OVERLAY_4K82 := arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-3840x2160-82fps-dev-overlay
DEV_OVERLAY_4K84 := arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-3840x2160-84fps-dev-overlay
DEV_OVERLAY_4K84_UNITE := arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-3840x2160-84fps-unite-dev-overlay
DEV_OVERLAY_4K90_UNITE := arch/arm64/boot/dts/rockchip/overlay/rk3588s-lubancat-4-cam0-imx415-3840x2160-90fps-unite-dev-overlay

.PHONY: all overlay clean

all:
	$(MAKE) -C $(KDIR) M=$(CURDIR) modules

overlay: $(DEV_OVERLAY).dtbo $(DEV_OVERLAY_720P).dtbo $(DEV_OVERLAY_4K90).dtbo $(DEV_OVERLAY_4K60).dtbo $(DEV_OVERLAY_4K82).dtbo $(DEV_OVERLAY_4K84).dtbo $(DEV_OVERLAY_4K84_UNITE).dtbo $(DEV_OVERLAY_4K90_UNITE).dtbo

$(DEV_OVERLAY_4K84_UNITE).dtbo $(DEV_OVERLAY_4K90_UNITE).dtbo: $(dir $(DEV_OVERLAY_4K84_UNITE))rk3588s-lubancat-4-cam0-imx415-unite.dtsi

%.dtbo: %.dts
	$(DTC) -@ -I dts -O dtb -o $@ $<

clean:
	$(MAKE) -C $(KDIR) M=$(CURDIR) clean

endif
