"""Render the PWA PNG icons from scripts/icon-large.svg with Playwright."""
from pathlib import Path

from playwright.sync_api import sync_playwright

PUB = Path(__file__).resolve().parents[1] / "web" / "public"


def main():
    svg = Path(__file__).with_name("icon-large.svg").read_text()
    with sync_playwright() as p:
        b = p.chromium.launch()
        for name, size, pad in (("icon-192.png", 192, 0), ("icon-512.png", 512, 0), ("icon-maskable-512.png", 512, 0.12)):
            page = b.new_page(viewport={"width": size, "height": size})
            inner = int(size * (1 - 2 * pad))
            page.set_content(f"<body style='margin:0;background:#090d18;display:grid;place-items:center;height:{size}px'>"
                             f"<div style='width:{inner}px;height:{inner}px'>{svg.replace('<svg ', f'<svg width={inner} height={inner} ')}</div></body>")
            page.screenshot(path=str(PUB / name))
            page.close()
        b.close()


if __name__ == "__main__":
    main()
