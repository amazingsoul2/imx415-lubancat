"""Reproduce #12 on a LubanCat-4 using only temporary boot files."""
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile

project = Path(__file__).resolve().parents[1]
hook = project / 'tools/zzz-imx415-overlay'
guard = runpy.run_path(str(hook))
restore = guard['restore']
firmware = guard['FIRMWARE']
cache = project / 'arch/arm64/boot/dts/rockchip/overlay'
original = (firmware / 'uEnv/uEnv-lubancat-4.txt').read_text()
names = [name for name in (guard['HD'], *guard['UHD_MODES'])
         if f'dtoverlay=/dtb/overlay/{name}' in original.splitlines()]
if len(names) != 1:
    raise SystemExit('Run on LubanCat-4 with one CAM0 720p90 or 4K development overlay enabled.')
name = names[0]

with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    config = root / 'uEnv.txt'
    config.write_text(original)
    for line in original.splitlines():
        if line.startswith('fdtfile='):
            path = Path('dtbs/rockchip') / line.split('=', 1)[1]
        elif line.startswith('dtoverlay=') and not line.endswith(name):
            path = Path(line.split('=', 1)[1].lstrip('/'))
        else:
            continue
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(firmware / path, root / path)

    target = root / 'dtb/overlay' / name
    restore(root, cache, config)
    assert target.read_bytes() == (cache / name).read_bytes()
    timestamp = target.stat().st_mtime_ns
    restore(root, cache, config)
    assert target.stat().st_mtime_ns == timestamp
    bad_cache = root / 'bad'
    bad_cache.mkdir()
    shutil.copyfile(cache / (guard['PREFIX'] + 'dev-overlay.dtbo'), bad_cache / name)
    for source, content in [(bad_cache, original), (cache, original + '\ndtoverlay=/missing.dtbo\n')]:
        config.write_text(content)
        try:
            restore(root, source, config)
        except (ValueError, FileNotFoundError, subprocess.CalledProcessError):
            pass
        else:
            raise AssertionError('Invalid overlay set accepted')
        assert target.read_bytes() == (cache / name).read_bytes()
    target.unlink()
    config.write_text(original.replace('dtoverlay=/dtb/overlay/' + name, ''))
    restore(root, cache, config)
    assert not target.exists()
    config.write_text(original.replace(name, guard['PREFIX'] + 'dev-overlay.dtbo'))
    restore(root, cache, config)

    hooks = root / 'hooks'
    hooks.mkdir()
    vendor = Path('/etc/initramfs/post-update.d/zz-update-firmware')
    for script in [vendor, hook]:
        shutil.copyfile(script, hooks / script.name)
        (hooks / script.name).chmod(0o755)
    order = subprocess.check_output(['run-parts', '--test', hooks], text=True).splitlines()
    assert order == [str(hooks / vendor.name), str(hooks / hook.name)]
    print('PASS: restore, repeat, invalid mode, missing dependency, opt-out, default mode, hook order')
