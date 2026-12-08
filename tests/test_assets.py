import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent / "sigma"


def test_every_app_script_has_a_route():
    """Each <script src> the app loads from our own server must be served by server.py."""
    html = (ROOT / "static" / "index.html").read_text()
    server = (ROOT / "server.py").read_text()
    scripts = re.findall(r'<script src="(/[^"]+)"', html)
    assert scripts
    m = re.search(r"APP_SCRIPTS = \{([^}]*)\}", server)
    served = set(re.findall(r'"([^"]+)"', m.group(1))) if m else set()
    for src in scripts:
        name = src.rsplit("/", 1)[-1]
        assert (ROOT / "static" / name).exists(), src
        if src.startswith("/js/"):
            assert name in served, f"{src} is not in APP_SCRIPTS"
        else:
            assert f'@app.get("{src}")' in server, f"no route for {src}"
