import sys
from playwright.sync_api import sync_playwright
svg = open("icon.svg").read()
msvg = open("maskable.svg").read()
def page_html(svg, size, pad=0, round_=False):
    r = f"border-radius:{int(size*0.22)}px;overflow:hidden;" if round_ else ""
    inner = size - 2 * pad
    return (f"<html><body style='margin:0;background:transparent'><div style='width:{size}px;height:{size}px;{r}"
            f"background:#0a0e14;display:grid;place-items:center'><div style='width:{inner}px;height:{inner}px'>"
            + svg.replace("<svg ", f"<svg width='{inner}' height='{inner}' ") + "</div></div></body></html>")
with sync_playwright() as p:
    b = p.chromium.launch()
    for name, size, pad, rnd in (("icon-512.png", 512, 0, False), ("icon-192.png", 192, 0, False),
                                  ("maskable-512.png", 512, 52, False), ("maskable-192.png", 192, 20, False),
                                  ("apple-touch-icon.png", 180, 0, False), ("favicon-48.png", 48, 0, True),
                                  ("logo-256.png", 256, 0, True)):
        pg = b.new_page(viewport={"width": size, "height": size})
        pg.set_content(page_html(msvg if name.startswith("maskable") else svg, size, 0, rnd))
        pg.screenshot(path=name, omit_background=True)
    b.close()
