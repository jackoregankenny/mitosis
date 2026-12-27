"""One metric per video frame, all series from one run."""
import argparse
import json
import statistics
from html import escape
from pathlib import Path

p = argparse.ArgumentParser()
p.add_argument('input', type=Path)
p.add_argument('metric')
p.add_argument('output', type=Path)
a = p.parse_args()
data = json.loads(a.input.read_text())
groups = {}
for r in data['samples']:
    if r['metric'] == a.metric:
        groups.setdefault(r['series'], []).append(r['value'])
        unit = r['unit']
if not groups:
    p.error('choose from ' + ', '.join(sorted({r['metric'] for r in data['samples']})))
scale = 1250 / max(max(v) for v in groups.values())
svg = ['<svg xmlns="http://www.w3.org/2000/svg" width="1920" height="1080">',
       '<rect width="100%" height="100%" fill="#101722"/>']


def label(x, y, value, size=36, color='#f4f7ff'):
    svg.append(f'<text x="{x}" y="{y}" font-family="Helvetica,Arial,sans-serif" '
               f'font-size="{size}" fill="{color}">{escape(str(value))}</text>')


label(100, 140, f'{a.metric}  /  {unit}', 76)
label(100, 218, 'Bar = median     •     Dots = individual samples', 36, '#b8c5dd')
for i, (name, values) in enumerate(groups.items()):
    y = 310 + (i + .5) * 540 / len(groups)
    med = statistics.median(values)
    color = ['#399ac4', '#9973d7'][i]
    label(100, y + 12, name, 42)
    label(100, y + 62, f'n = {len(values)}', 30, '#b8c5dd')
    svg.append(f'<rect x="400" y="{y-55}" width="{med*scale}" height="110" fill="{color}"/>')
    for j, v in enumerate(values):
        svg.append(f'<circle cx="{400+v*scale}" cy="{y+((j*5)%9-4)*10}" r="8" '
                   'fill="white" stroke="#101722" stroke-width="2"/>')
    label(1690, y + 14, f'{med:.4g}', 44)
for i in range(5):
    label(390+i*312.5, 895, f'{i*312.5/scale:.3g}', 32)
label(100, 1000, data['os'][:65] + '  /  ' + data['options']['host'], 30, '#b8c5dd')
if data['options']['force']:
    label(1450, 1000, 'FORCED RUN', 42, '#ffc46c')
a.output.write_text('\n'.join(svg + ['</svg>']))
