from __future__ import annotations

import datetime
from typing import Any

from pyticketswitch.mixins import JSONMixin
from pyticketswitch.utils import isostr_to_datetime


class PerformanceTime(JSONMixin):
    """A time of day at which an event has performances

    Attributes:
        date_time (datetime.datetime): the date and time of a performance at
            this time of day. Only the time part is meaningful.
        description (str): human readable description of the time, for
            example ``7.30 PM``.

    """

    def __init__(
        self,
        date_time: datetime.datetime | None = None,
        description: str | None = None,
    ) -> None:
        self.date_time = date_time
        self.description = description

    @property
    def time(self) -> datetime.time | None:
        """The time of day, with its time zone when the API gave one."""
        if self.date_time is None:
            return None
        return self.date_time.timetz()

    @classmethod
    def from_api_data(cls, data: dict[str, Any]) -> PerformanceTime:
        """Creates a new PerformanceTime object from API data from ticketswitch.

        Args:
            data (dict): one entry from the ``time`` list in the results of
                the ``times.v1`` API call.

        Returns:
            :class:`PerformanceTime <pyticketswitch.performance_time.PerformanceTime>`:
            a new :class:`PerformanceTime
            <pyticketswitch.performance_time.PerformanceTime>` object
            populated with the data from the api.

        """
        raw_date_time = data.get("iso8601_date_and_time")

        kwargs = {
            "date_time": isostr_to_datetime(raw_date_time) if raw_date_time else None,
            "description": data.get("time_desc"),
        }

        return cls(**kwargs)

    def __repr__(self) -> str:
        return f"<PerformanceTime {self.description!r}>"
