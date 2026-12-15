import logging


def test_api_keys_never_reach_the_logs(caplog):
    import sigma  # noqa: F401  (installs the redaction)
    log = logging.getLogger("sigma.test")
    with caplog.at_level(logging.WARNING):
        log.warning("monitor XAGUSD: twelvedata: 404 for url: https://api.twelvedata.com/time_series?symbol=XAG%%2FUSD&apikey=%s&timezone=UTC",
                    "d8d7abc123")
        log.error("failed https://x.test/a?token=abc.def&x=1 and key=SECRET1")
    text = caplog.text
    assert "d8d7abc123" not in text and "abc.def" not in text and "SECRET1" not in text
    assert "apikey=***" in text and "token=***" in text and "symbol=XAG%2FUSD" in text
