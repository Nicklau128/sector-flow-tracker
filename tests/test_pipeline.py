from datetime import date

import pandas as pd

from sectorscan.config import Settings
from sectorscan.output import COLUMNS, write_csv
from sectorscan.pipeline import collect
from tests.test_indicators import make_bars


class FakeGateway:
    def trading_days(self, s, e):
        return [date(2026, 11, 6)] if s <= date(2026, 11, 6) <= e else []

    def history_quota(self):
        return (3, 97)

    # def snapshot_aum(self, codes):
    #     return {"US.XLK": 7.0e10, "US.USO": None}

    def daily_bars(self, code, start, end, autype):
        if code == "US.BAD":
            raise RuntimeError("no permission")
        return make_bars()

    def capital_flow_day(self, code, day):
        return -1.5e8 if code == "US.XLK" else None


def test_collect_and_csv(tmp_path):
    target, rows, failures = collect(FakeGateway(), ["XLK", "USO", "BAD"],
                                     date(2026, 11, 6), Settings())
    assert target == date(2026, 11, 6) and failures == 2  # USO flow missing, BAD price fails
    xlk = rows[0]
    assert xlk["net_capital_flow_usd"] == -1.5e8 and xlk["turnover_usd"] == 1_500_000
    assert rows[2].get("close") is None and "no permission" in rows[2]["notes"]

    path = write_csv(rows, tmp_path, target)
    df = pd.read_csv(path)
    assert list(df.columns) == COLUMNS and len(df) == 3
    assert path.name == "market_snapshot_2026-11-06.csv"
