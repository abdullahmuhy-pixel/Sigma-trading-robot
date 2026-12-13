"""The public website: one template (static/site.html) holding every page between <!--page:x--> markers.
Each address gets only its own page - with its own title and description - so search engines and link
previews see real, separate pages. The hamburger menu links them together."""
from __future__ import annotations

import re
from pathlib import Path

from . import config

TEMPLATE = Path(__file__).parent / "static" / "site.html"

# path -> (page id, title, description)
PAGES = {
    "/": ("home", "PipsTribe - the trading community with an AI analyst",
          "PipsTribe is where forex, gold and crypto traders meet: live rooms and groups, trade ideas graded against real prices, "
          "verified profiles and Sigma - an AI analyst on call. Education, not financial advice."),
    "/community": ("community", "Community - rooms, groups, trade ideas and following | PipsTribe",
                   "Live rooms for every market and session, groups ranked by results, trade ideas you can like, comment on, repost "
                   "and share, and followers like Instagram - with scammers kept out."),
    "/profiles": ("profiles", "Profiles, seals and badges | PipsTribe",
                  "See what a PipsTribe profile looks like: followers, a verified track record, earned badges, and a gold or Platinum seal next to your name."),
    "/analysis": ("analysis", "Analysis tools - charts, Sigma, plan watch and alerts | PipsTribe",
                  "Pro charts with indicators and drawing tools, Sigma's analysis drawn on your chart, a check of your own trade plan, plan watch, price alerts and news warnings."),
    "/practice": ("practice", "Practice trading with a real record | PipsTribe",
                  "Paper-trade forex, gold and crypto at live prices with market, limit and stop orders. PipsTribe grades every trade, so your practice record means something."),
    "/weekend-review": ("weekend", "Weekend Review - review your week, plan the next | PipsTribe",
                        "Every Saturday and Sunday: last week's markets, Sigma's calls graded, your own trades reviewed with two rules for next week, and the plan for the week ahead."),
    "/scorecard": ("scorecard", "Sigma's public scorecard - every signal, every result | PipsTribe",
                   "Every signal Sigma posts is paper-traded at real prices with the spread charged. Wins, losses and orders that never filled all count."),
    "/plans": ("plans", "Plans & pricing - Free, Gold and Platinum | PipsTribe",
               "Free forever, or Gold and Platinum for more analysis, plan watch, groups, image cards and a seal next to your name. Cancel any time."),
    "/get-the-app": ("app", "Get the PipsTribe app - Android, iPhone, laptop",
                     "Install PipsTribe straight from the website on Android, iPhone, iPad, Windows, Mac and Chromebook."),
    "/faq": ("faq", "Frequently asked questions | PipsTribe",
             "Is PipsTribe financial advice? How are trade ideas graded? Which markets are covered? Straight answers about PipsTribe."),
    "/contact": ("contact", "Contact us - chat with PipsTribe",
                 "Chat with PipsTribe: our assistant answers questions about plans, the app, Sigma and the community instantly, and connects you with a person when it can't."),
    "/about": ("about", "About PipsTribe - who we are",
               "PipsTribe is a trading community built on honest, checked results - operated by Webpluse Insights, registered in South Africa and Nigeria."),
}
_BLOCK = re.compile(r"<!--page:(\w+)-->\n?(.*?)<!--/page:\1-->\n?", re.S)
_cache: dict = {}


def render(path: str) -> str:
    page, title, desc = PAGES[path]
    src = TEMPLATE.read_text()
    key = (path, hash(src))
    if key in _cache:
        return _cache[key]
    html = _BLOCK.sub(lambda m: m.group(2) if m.group(1) == page else "", src)
    esc = lambda s: s.replace("&", "&amp;").replace('"', "&quot;").replace("<", "&lt;")
    html = (html.replace("{{title}}", esc(title)).replace("{{desc}}", esc(desc)).replace("{{page}}", page)
            .replace("{{url}}", (config.PUBLIC_URL or "") + ("" if path == "/" else path)))
    _cache[key] = html
    return html


def sitemap() -> str:
    base = config.PUBLIC_URL or ""
    urls = list(PAGES) + ["/terms", "/privacy", "/risk", "/guidelines", "/refunds"]
    return ('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            + "".join(f"  <url><loc>{base}{'' if u == '/' else u}</loc></url>\n" for u in urls) + "</urlset>\n")
