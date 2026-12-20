import copy
import json
from pathlib import Path

source = Path('/etc/iqfiles/imx415_CMK-OT2022-PX1_IR0147-50IRC-8M-F20-1080p.json')
output = Path(__file__).parents[1] / 'iqfiles/imx415_CMK-OT2022-PX1_IR0147-50IRC-8M-F20-720p90.json'
data = json.loads(source.read_text())

for main_scene in data['main_scene']:
    for sub_scene in main_scene['sub_scene']:
        lsc = sub_scene['scene_isp30']['lsc_v2']
        resolutions = lsc['common']['resolutionAll']
        base_resolution = next(item for item in resolutions if item['name'] == '1920x1080')

        if not any(item['name'] == '1280x720' for item in resolutions):
            resolution = copy.deepcopy(base_resolution)
            resolution['name'] = '1280x720'
            resolution['lsc_sect_size_x'] = [80] * 16
            resolution['lsc_sect_size_y'] = [45] * 16
            resolutions.append(resolution)

        tables = lsc['tbl']['tableAll']
        existing = {item['name'] for item in tables}
        for table in list(tables):
            if table.get('resolution') != '1920x1080':
                continue
            clone = copy.deepcopy(table)
            clone['name'] = clone['name'].replace('1920x1080', '1280x720', 1)
            clone['resolution'] = '1280x720'
            if clone['name'] not in existing:
                tables.append(clone)
                existing.add(clone['name'])

        lsc['tbl']['tableAll_len'] = len(tables)
        lsc['common']['resolutionAll_len'] = len(resolutions)

output.parent.mkdir(parents=True, exist_ok=True)
output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n')
print(output, output.stat().st_size)
