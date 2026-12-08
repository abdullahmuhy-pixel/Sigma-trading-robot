from sigma import config, members


def test_device_time_zone():
    assert members.tz() == config.DISPLAY_TZ                  # background jobs: the platform's zone
    t = members.set_tz("Africa/Lagos")
    try:
        assert members.tz() == "Africa/Lagos"
    finally:
        members._tz.reset(t)
    for bad in ("Not/AZone", "../../etc/passwd", "x" * 100, None, ""):
        t = members.set_tz(bad)
        try:
            assert members.tz() == config.DISPLAY_TZ
        finally:
            members._tz.reset(t)
