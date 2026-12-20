import json
from pathlib import Path

source = Path(__file__).parents[1] / 'iqfiles/imx415_CMK-OT2022-PX1_IR0147-50IRC-8M-F20-720p90.json'
output = source.with_name('imx415_CMK-OT2022-PX1_IR0147-50IRC-8M-F20-720p90-no-lsc.json')
data = json.loads(source.read_text())

for main_scene in data['main_scene']:
    for sub_scene in main_scene['sub_scene']:
        sub_scene['scene_isp30']['lsc_v2']['common']['enable'] = 0

output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
print(output, output.stat().st_size)
