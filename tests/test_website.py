import re

from sigma import website


def test_each_page_has_only_its_own_content_and_title():
    seen = set()
    for path, (page, title, desc) in website.PAGES.items():
        html = website.render(path)
        assert "{{" not in html and "<!--page:" not in html
        assert f"<title>{title.replace('&', '&amp;')}</title>" in html and f'data-page="{page}"' in html
        assert html.count('class="phero"') + html.count('class="hero"') == 1, path      # one page header
        seen.add(html)
    assert len(seen) == len(website.PAGES)
    assert 'id="plans_box"' in website.render("/plans") and 'id="plans_box"' not in website.render("/")
    assert "Thandi Nkosi" in website.render("/profiles") and 'id="rec_body"' in website.render("/scorecard")


def test_menu_links_every_page_and_old_anchors_forward():
    html = website.render("/")
    links = set(re.findall(r'<aside class="drawer".*?</aside>', html, re.S)[0] and
                re.findall(r'href="(/[a-z-]*)" data-nav=', html))
    assert set(website.PAGES) <= links
    for old in ("record", "plans", "install", "faq", "features", "analysis"):
        assert f"{old}:" in html                                   # #plans etc. on the home page go to the new page


def test_sitemap_lists_pages():
    sm = website.sitemap()
    assert sm.count("<url>") == len(website.PAGES) + 5 and "/profiles</loc>" in sm
