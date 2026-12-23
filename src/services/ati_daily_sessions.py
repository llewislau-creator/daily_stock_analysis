"""ATI-only completed-session validation, before provider acceptance.

Uses the same XNYS grid as ATI's downstream research checks. For VIX it is a
comparison grid, not a certification of the Cboe publication calendar.
"""
from datetime import datetime, timezone

import pandas as pd


class DailySessionQualityError(ValueError):
    """A provider response is unsuitable for completed-session research."""


class CompletedSessionValidator:
    def __init__(self, symbol, *, now=None):
        self.symbol = symbol
        self.now = pd.Timestamp(now if now is not None else datetime.now(timezone.utc))
        if self.now.tzinfo is None:
            raise DailySessionQualityError("calendar_unverified: timezone required")
        self.now = self.now.tz_convert("UTC")

    def __call__(self, frame):
        self.completed_frame(frame)

    def completed_frame(self, frame):
        try:
            import exchange_calendars as xc
            cal = xc.get_calendar("XNYS")
            today = self.now.tz_convert("America/New_York").date()
            recent = cal.sessions_in_range(pd.Timestamp(today) - pd.Timedelta(days=14),
                                           pd.Timestamp(today))
            completed = [s.date() for s in recent if cal.session_close(s) <= self.now]
            expected = completed[-1]
            dates = [pd.Timestamp(value).date() for value in frame["date"]]
            if not dates or any(pd.isna(d) for d in dates):
                raise DailySessionQualityError("invalid_or_empty_dates")
            if len(dates) != len(set(dates)) or dates != sorted(dates):
                raise DailySessionQualityError("duplicate_or_unordered_dates")
            # A partial current-session bar is not a completed daily price.
            keep = [not (d == today and d > expected and cal.is_session(pd.Timestamp(d)))
                    for d in dates]
            retained = [d for d, yes in zip(dates, keep) if yes]
            # VIX can publish on weekday non-XNYS sessions; preserve those
            # rows for the existing VIX-specific downstream quality checker.
            aligned = [d for d in retained if cal.is_session(pd.Timestamp(d))]
            unexpected = [d for d in retained if d > expected or
                          (d not in aligned and not (self.symbol == "^VIX" and d.weekday() < 5))]
            actual = max(aligned, default=None)
            if aligned:
                sessions = cal.sessions_in_range(pd.Timestamp(min(aligned)), pd.Timestamp(expected)) if min(aligned) <= expected else []
                missing = sorted({s.date() for s in sessions} - set(aligned))
            else:
                missing = [expected]
            if actual != expected or missing or unexpected:
                raise DailySessionQualityError(
                    f"session_quality_failed expected={expected} actual={actual} "
                    f"missing_count={len(missing)} missing={','.join(map(str, missing[:20])) or '-'} "
                    f"unexpected_count={len(unexpected)} unexpected={','.join(map(str, unexpected[:20])) or '-'}"
                )
            return frame.loc[keep].copy()
        except DailySessionQualityError:
            raise
        except Exception as exc:
            # No calendar, invalid date, or out-of-range data must not silently pass.
            raise DailySessionQualityError(
                f"calendar_or_dates_unverified: {type(exc).__name__}"
            ) from None
