"""网页壁纸：本人上传的一张图片和显示设定（大小、位置、透明度），保存在仓库外的私有目录。
壁纸只在页面背景上半透明显示；功能界面（顶栏、卡片、侧栏）的底色不透明度可另外调整，文字始终不透明。"""

import json
from pathlib import Path

from career.core.paths import PRIVATE

ROOT = PRIVATE / 'wallpaper'
SETTINGS = ROOT / 'settings.json'
TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg', '.webp': 'image/webp', '.gif': 'image/gif'}
MAX_BYTES = 15 * 1024 * 1024
SIZE_MODES = ('cover', 'contain', 'auto', 'custom')  # 铺满、完整显示、原始大小、自定义
UNITS = ('px', '%', 'vw')
DEFAULTS = {'enabled': True, 'size_mode': 'cover', 'width': 40, 'unit': '%', 'x': 50, 'y': 50,
            'opacity': 20, 'panel_opacity': 100, 'repeat': False, 'stamp': 0}


def image_path(root=ROOT):
    return next((p for p in sorted(Path(root).glob('image.*')) if p.suffix in TYPES), None)


def load(root=ROOT):
    try:
        saved = json.loads((Path(root) / SETTINGS.name).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    settings = {**DEFAULTS, **{k: v for k, v in saved.items() if k in DEFAULTS}}
    return {**settings, 'has_image': image_path(root) is not None}


def _number(value, low, high, name):
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f'{name}须为数字') from None
    if not low <= value <= high:
        raise ValueError(f'{name}须在 {low:g}–{high:g} 之间')
    return round(value, 1)


def clean(values):
    """网页表单 → 校验后的显示设定。"""
    if values.get('size_mode') not in SIZE_MODES:
        raise ValueError('大小须为：铺满 / 完整显示 / 原始大小 / 自定义')
    if values.get('unit') not in UNITS:
        raise ValueError('尺寸单位须为 px、% 或 vw')
    return {'enabled': bool(values.get('enabled')), 'size_mode': values['size_mode'], 'unit': values['unit'],
            'width': _number(values.get('width'), 1, 5000 if values['unit'] == 'px' else 300, '尺寸'),
            'x': _number(values.get('x'), 0, 100, '水平位置'), 'y': _number(values.get('y'), 0, 100, '垂直位置'),
            'opacity': _number(values.get('opacity'), 1, 100, '不透明度'),
            'panel_opacity': _number(values.get('panel_opacity', 100), 30, 100, '功能界面不透明度'),
            'repeat': bool(values.get('repeat'))}


def _write(settings, root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    data = {k: settings[k] for k in DEFAULTS}
    (root / SETTINGS.name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def save(values, root=ROOT):
    settings = {**load(root), **clean(values)}
    _write(settings, root)
    return load(root)


def save_image(name, data, root=ROOT):
    """替换壁纸图片；stamp 变化让网页重新读取图片。"""
    suffix = Path(name or '').suffix.lower()
    if suffix not in TYPES:
        raise ValueError('壁纸请上传 PNG、JPEG、WebP 或 GIF 图片')
    if len(data) > MAX_BYTES:
        raise ValueError('壁纸图片不能超过 15MB')
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    for old in root.glob('image.*'):
        old.unlink()
    path = root / f'image{suffix}'
    path.write_bytes(data)
    path.chmod(0o600)
    settings = load(root)
    settings.update(enabled=True, stamp=settings['stamp'] + 1)
    _write(settings, root)
    return load(root)


def delete(root=ROOT):
    for old in Path(root).glob('image.*'):
        old.unlink()
    return load(root)
