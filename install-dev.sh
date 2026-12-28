#!/usr/bin/env bash
set -euo pipefail

boot_config_only=false
experiment=
guard_only=false
overlay=rk3588s-lubancat-4-cam0-imx415-dev-overlay.dtbo
iq_source=
iq_target=
if [[ $# -eq 1 && $1 == --overlay-guard ]]; then
    guard_only=true
elif [[ $# -eq 1 && $1 == --boot-config-only ]]; then
    boot_config_only=true
elif [[ $# -eq 1 && ( $1 == --4k84-unite || $1 == --4k90-unite ) ]]; then
    experiment=${1#--}
    rate=${experiment#4k}
    overlay=rk3588s-lubancat-4-cam0-imx415-3840x2160-${rate%-unite}fps-unite-dev-overlay.dtbo
elif [[ $# -eq 1 && ( $1 == --4k90 || $1 == --4k60 || $1 == --4k82 || $1 == --4k84 ) ]]; then
    experiment=${1#--}
    overlay=rk3588s-lubancat-4-cam0-imx415-3840x2160-${experiment#4k}fps-dev-overlay.dtbo
elif [[ $# -eq 1 && $1 == --720p90 ]]; then
    overlay=rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo
    iq_source=iqfiles/imx415_CMK-OT2022-PX1_IR0147-50IRC-8M-F20-720p90.json
elif [[ $# -eq 1 && $1 == --720p90-no-lsc ]]; then
    overlay=rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo
    iq_source=iqfiles/imx415_CMK-OT2022-PX1_IR0147-50IRC-8M-F20-720p90-no-lsc.json
elif [[ $# -ne 0 ]]; then
    echo "Usage: $0 [--overlay-guard | --boot-config-only | --720p90 | --720p90-no-lsc | --4k90 | --4k60 | --4k82 | --4k84 | --4k84-unite | --4k90-unite]" >&2
    exit 1
fi

if [[ $EUID -ne 0 ]]; then
    echo 'Run this script with sudo.' >&2
    exit 1
fi

cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
kernel=$(uname -r)
module=imx415_dev.ko
overlay_source=arch/arm64/boot/dts/rockchip/overlay/$overlay
boot_config=/boot/firmware/uEnv/uEnv-lubancat-4.txt
modules_config=/etc/initramfs-tools/modules
firmware=/boot/firmware
hook=/etc/initramfs/post-update.d/zzz-imx415-overlay
cache=/usr/local/share/imx415-lubancat

install_guard() {
    local file
    local overlays=(
        rk3588s-lubancat-4-cam0-imx415-dev-overlay.dtbo
        rk3588s-lubancat-4-cam0-imx415-1280x720-90fps-dev-overlay.dtbo
        rk3588s-lubancat-4-cam0-imx415-3840x2160-90fps-dev-overlay.dtbo
        rk3588s-lubancat-4-cam0-imx415-3840x2160-60fps-dev-overlay.dtbo
        rk3588s-lubancat-4-cam0-imx415-3840x2160-82fps-dev-overlay.dtbo
        rk3588s-lubancat-4-cam0-imx415-3840x2160-84fps-dev-overlay.dtbo
        rk3588s-lubancat-4-cam0-imx415-3840x2160-84fps-unite-dev-overlay.dtbo
        rk3588s-lubancat-4-cam0-imx415-3840x2160-90fps-unite-dev-overlay.dtbo
    )
    command -v fdtoverlay fdtget >/dev/null
    mountpoint -q "$firmware"
    for file in "${overlays[@]}"; do
        if [[ ! -s ${overlay_source%/*}/$file ]]; then
            echo 'Build the overlays with make overlay first.' >&2
            exit 1
        fi
    done
    python3 tools/zzz-imx415-overlay --check-source "$boot_config" "${overlay_source%/*}"
    install -d -m 755 "$cache"
    for file in "${overlays[@]}"; do
        install -m 644 "${overlay_source%/*}/$file" "$cache/$file.new"
        mv -fT "$cache/$file.new" "$cache/$file"
    done
    install -m 755 tools/zzz-imx415-overlay "$hook.new"
    mv -fT "$hook.new" "$hook"
    "$hook" --config "$boot_config"
}

if [[ $(tr -d '\0' </proc/device-tree/chosen/lubancat,uenv) != lubancat-4 ]]; then
    echo 'This installer is for the LubanCat-4 boot configuration.' >&2
    exit 1
fi

if [[ $guard_only == true ]]; then
    install_guard
    echo 'Installed IMX415 overlay guard.'
    exit 0
fi

if [[ $(modinfo -F vermagic "$module") != "$kernel "* ]]; then
    echo 'Build the test module for the running kernel first.' >&2
    exit 1
fi

if [[ ! -f $overlay_source ]] || ! mountpoint -q "$firmware"; then
    echo 'The compiled test overlay and mounted firmware partition are required.' >&2
    exit 1
fi
if [[ -n $iq_source ]]; then
    lens=$(fdtget -t s "$overlay_source" /fragment@0/__overlay__ rockchip,camera-module-lens-name)
    if [[ $lens != IR0147-50IRC-8M-F20-720p90 || ! -f $iq_source ]]; then
        echo 'Check the IQ file and rebuild the 720p overlay with make overlay.' >&2
        exit 1
    fi
    iq_target="/etc/iqfiles/imx415_CMK-OT2022-PX1_${lens}.json"
fi

# Prepare and validate the new boot configuration before installing anything.
new_config=$(mktemp)
trap 'rm -f -- "$new_config"' EXIT
python3 - "$boot_config" "$new_config" "$overlay" <<'PY'
import pathlib
import sys

source, target, overlay = sys.argv[1:]
lines = pathlib.Path(source).read_text().splitlines()
active = [line for line in lines if line.startswith('dtoverlay=')]
camera = [line for line in active if '-cam0-imx415-' in line
          and not line.endswith('-dev-overlay.dtbo')]
if len(camera) != 1:
    sys.exit('Enable exactly one original CAM0 IMX415 capture overlay first.')
if '-3840x2160-' in overlay and not camera[0].endswith('-cam0-imx415-3840x2160-30fps-overlay.dtbo'):
    sys.exit('The experimental 4K overlay requires the original CAM0 4K30 overlay.')

bootargs = [i for i, line in enumerate(lines) if line.startswith('bootargs=')]
if len(bootargs) != 1:
    sys.exit('Expected exactly one bootargs line.')
index = bootargs[0]
parameters = lines[index][len('bootargs='):].split()
required = ['rkcif_clr_unready_dev', 'rkisp_clr_unready_dev']
blacklist = []
for parameter in parameters:
    if parameter.startswith('initcall_blacklist='):
        blacklist.extend(parameter.split('=', 1)[1].split(','))
parameters = [p for p in parameters if not p.startswith('initcall_blacklist=')]
parameters.append('initcall_blacklist=' + ','.join(dict.fromkeys(blacklist + required)))
lines[index] = 'bootargs=' + ' '.join(parameters)

dev_overlay = 'dtoverlay=/dtb/overlay/' + overlay
lines = [line for line in lines if not (
    line.startswith('dtoverlay=/dtb/overlay/rk3588s-lubancat-4-cam0-imx415-')
    and line.endswith('-dev-overlay.dtbo'))]
lines.insert(lines.index(camera[0]) + 1, dev_overlay)
pathlib.Path(target).write_text('\n'.join(lines) + '\n')
PY

python3 tools/zzz-imx415-overlay --check-source "$new_config" "${overlay_source%/*}"
install_guard
if [[ $boot_config_only == true ]]; then
    if ! cmp -s "$module" "/lib/modules/$kernel/extra/$module" ||
        ! grep -qxF imx415_dev "$modules_config"; then
        echo 'The installed test module or initramfs module list is out of date.' >&2
        exit 1
    fi
else
    if [[ ! -e $modules_config.before-imx415-dev ]]; then
        cp -p -- "$modules_config" "$modules_config.before-imx415-dev"
    fi
    install -D -m 644 "$module" "/lib/modules/$kernel/extra/$module"
    depmod -a "$kernel"
    if ! grep -qxF imx415_dev "$modules_config"; then
        printf '\nimx415_dev\n' >> "$modules_config"
    fi
    update-initramfs -u -k "$kernel"
fi

if ! lsinitramfs "$firmware/initrd.img" | grep -F 'extra/imx415_dev.ko'; then
    echo 'The firmware initramfs does not contain the test module.' >&2
    exit 1
fi

# The board's initramfs update hook reinstalls the vendor device trees.
if [[ ! -e $boot_config.before-imx415-dev ]]; then
    cp -p -- "$boot_config" "$boot_config.before-imx415-dev"
fi
"$hook" --config "$new_config"
if [[ -n $iq_source ]]; then
    if [[ -e $iq_target && ! -e $iq_target.before-imx415-dev ]]; then
        cp -p -- "$iq_target" "$iq_target.before-imx415-dev"
    fi
    install -m 644 "$iq_source" "$iq_target"
    echo "Installed $iq_source as $iq_target for the next boot."
fi
if [[ -n $experiment && ! -e $boot_config.before-$experiment ]]; then
    cp -p -- "$boot_config" "$boot_config.before-$experiment"
fi
install -m 644 "$new_config" "$boot_config.new"
mv -fT "$boot_config.new" "$boot_config"
sync

echo 'IMX415 test module and boot overlay installed successfully.'
echo 'Reboot to test the new driver. Original boot configuration:'
if [[ -n $experiment ]]; then
    echo "$boot_config.before-$experiment"
else
    echo "$boot_config.before-imx415-dev"
fi
