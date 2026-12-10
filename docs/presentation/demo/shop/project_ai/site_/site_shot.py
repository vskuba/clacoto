"""
Скриншот главной страницы сайта в PNG: рендер локальной страницы headless Chrome.

Ищут словами: скриншот главной страницы сайта; скриншот страницы; кадр сайта в картинку.

Страница раздаётся с своего каталога (`site/`) временным сервером, поэтому
относительные ссылки живут; механика — py_modules, `web_/web_shot`.

    project_ai/bin/project_ai site_shot                      # site/index.html → out/site.png
    project_ai/bin/project_ai site_shot site/cart.html --out out/cart.png --size 1280,800
"""
import argparse
import sys
from pathlib import Path

from web_.web_shot import web_shot_capture

SITE_SHOT_ROOT = Path(__file__).resolve().parents[2]


def site_shot_capture(page: str = 'site/index.html', out: str = 'out/site.png',
                      size=(1280, 800)) -> dict:
    """Скриншот главной страницы сайта: отрендерить страницу проекта в PNG; вернуть путь и кадр.

    Args:
        page: html-файл относительно корня проекта.
        out: куда положить PNG.
        size: (ширина, высота) вьюпорта.
    """
    target = SITE_SHOT_ROOT / out
    target.parent.mkdir(parents=True, exist_ok=True)
    return web_shot_capture(str(SITE_SHOT_ROOT / page), str(target), size=size)

def main(argv=None) -> int:
    """CLI: страница → PNG; наружу путь кадра."""
    ap = argparse.ArgumentParser(description='Скриншот страницы проекта')
    ap.add_argument('page', nargs='?', default='site/index.html')
    ap.add_argument('--out', default='out/site.png')
    ap.add_argument('--size', default='1280,800')
    ns = ap.parse_args(argv if argv is not None else sys.argv[1:])
    w, h = (int(x) for x in ns.size.split(','))
    shot = site_shot_capture(ns.page, out=ns.out, size=(w, h))
    print(shot['file'])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
