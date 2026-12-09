"""PipsTribe's public legal pages (Terms, Privacy, Risk, Guidelines, Refunds, Account deletion).

The text lives in the .md files next to this one; company details come from settings so the pages never show
blank placeholders (an empty setting reads "available on request")."""
from __future__ import annotations

import html
from functools import lru_cache
from pathlib import Path

from .. import config

HERE = Path(__file__).parent
UPDATED = "8 December 2026"
TITLES = {"terms": "Terms of Use", "privacy": "Privacy Policy", "risk": "Risk Disclosure",
          "guidelines": "Community Guidelines", "refunds": "Subscriptions & Refunds",
          "delete-account": "Delete your account"}


def _company_block() -> str:
    e = config.CONTACT_EMAIL
    lines = [f"**{config.COMPANY_NAME}**, trading as PipsTribe"]
    regs = []
    if config.COMPANY_REG_ZA:
        regs.append(f"South Africa (CIPC) registration number {config.COMPANY_REG_ZA}")
    if config.COMPANY_REG_NG:
        regs.append(f"Nigeria (CAC) registration number {config.COMPANY_REG_NG}")
    lines.append("Registered in South Africa and Nigeria" + (": " + "; ".join(regs) if regs else
                                                             " - registration details available on request"))
    lines.append(f"Address for legal notices: {config.COMPANY_ADDRESS or 'available on request'}")
    if config.INFO_OFFICER:
        lines.append(f"Information Officer: {config.INFO_OFFICER}")
    lines.append(f"Email: [{e}](mailto:{e})")
    return "  \n".join(lines)


def fill(text: str) -> str:
    officer = (f"Our Information Officer under POPIA is {config.INFO_OFFICER}." if config.INFO_OFFICER
               else "Our Information Officer under POPIA can be reached at the email below.")
    cur = (config.BILLING_CURRENCY or "ZAR").upper()
    for k, v in {"updated": UPDATED, "company": config.COMPANY_NAME, "email": config.CONTACT_EMAIL,
                 "company_block": _company_block(), "officer_line": officer, "currency": cur}.items():
        text = text.replace("{" + k + "}", v)
    return text


@lru_cache(maxsize=16)
def page(name: str) -> str:
    import markdown
    body = markdown.markdown(fill((HERE / f"{name}.md").read_text()), extensions=["tables"])
    nav = " · ".join(f'<a href="/{k}"{" class=on" if k == name else ""}>{html.escape(t)}</a>' for k, t in TITLES.items())
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>{html.escape(TITLES[name])} · PipsTribe</title>
<meta name="theme-color" content="#0a0e14"><link rel="icon" type="image/png" href="/brand/favicon-48.png">
<style>
body{{margin:0;background:#0a0e14;color:#e8edf4;font:16px/1.7 Inter,system-ui,-apple-system,Segoe UI,sans-serif}}
a{{color:#f5b83d}}header{{border-bottom:1px solid #223044;background:#0d131c}}
header .w{{display:flex;align-items:center;gap:14px;height:62px}}.brand{{display:flex;gap:9px;align-items:center;color:#e8edf4;
text-decoration:none;font-weight:800;font-size:19px}}.brand img{{width:30px;height:30px;border-radius:8px}}.brand b{{color:#f5b83d}}
.w{{max-width:820px;margin:0 auto;padding:0 20px}}main{{padding:28px 0 40px}}h1{{font-size:34px;line-height:1.2;margin:10px 0 4px}}
h2{{font-size:21px;margin:32px 0 8px}}p,li{{color:#c9d3e0}}em{{color:#93a1b5}}strong{{color:#fff}}
table{{border-collapse:collapse;width:100%;font-size:14.5px;margin:12px 0}}td,th{{border:1px solid #223044;padding:8px 10px;text-align:left;vertical-align:top}}
th{{background:#111823}}.legalnav{{font-size:13.5px;line-height:2;color:#93a1b5;border-top:1px solid #223044;padding:20px 0 50px}}
.legalnav a{{color:#93a1b5;text-decoration:none}}.legalnav a.on,.legalnav a:hover{{color:#f5b83d}}
.sp{{flex:1}}.btn{{background:#f5b83d;color:#141006;text-decoration:none;font-weight:600;padding:8px 14px;border-radius:10px;font-size:14px}}
</style></head><body>
<header><div class="w"><a class="brand" href="/"><img src="/brand/favicon-48.png" alt=""><span>Pips<b>Tribe</b></span></a><span class="sp"></span>
<a class="btn" href="/">Get the app</a></div></header>
<main class="w">{body}</main>
<div class="w legalnav">{nav}<br>© {config.COMPANY_NAME} · <a href="mailto:{config.CONTACT_EMAIL}">{config.CONTACT_EMAIL}</a></div>
</body></html>"""
