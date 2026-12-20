#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
log=$(mktemp ./isp-test-XXXXXX.log)
echo "记录文件 $PWD/$log"
exec > >(tee -a "$log") 2>&1
dt=/proc/device-tree/i2c@fea90000/dcphy0-imx415@1a
lens=$(tr -d '\0' < "$dt/rockchip,camera-module-lens-name")
target="/etc/iqfiles/imx415_CMK-OT2022-PX1_${lens}.json"
source_iq=$(realpath ../iqfiles/*-720p90-no-lsc.json)
test -f "$target"
test "$(od -An -tx1 "$dt/rockchip,imx415-capture-mode" | tr -d ' ')" = '0000000a'
v4l2-ctl -d /dev/video11 --get-fmt-video
systemctl is-active --quiet rkaiq_3A.service
if [[ ${1:-} == --current ]]; then
    echo "当前镜头 $lens"
    pgrep -ax rkaiq_3A_server
    if cmp -s "$source_iq" "$target"; then
        echo "镜头对应 IQ 与 no-lsc 测试文件一致"
    else
        echo "镜头对应 IQ 与 no-lsc 测试文件不同"
    fi
    exec python3 -u ./probe-iq.py --current "${log%.log}.png"
fi
echo "临时映射 $source_iq -> $target"
sudo -v
restore_service() {
    sudo systemctl start rkaiq_3A.service
    systemctl is-active rkaiq_3A.service
    pgrep -ax rkaiq_3A_server
}
trap restore_service EXIT
sudo systemctl stop rkaiq_3A.service
if pgrep -ax rkaiq_3A_server; then
    echo '仍有 3A 进程，停止测试'
    exit 1
fi
sudo unshare --mount --propagation private bash -ec '
    mount --bind "$1" "$2"
    exec python3 -u ./probe-iq.py "$2"
' bash "$source_iq" "$target"
