import datetime

from dateutil.tz import tzutc

from pyticketswitch.performance_time import PerformanceTime


class TestPerformanceTime:
    def test_from_api_data(self):
        data = {"iso8601_date_and_time": "2027-01-15T19:30:00Z", "time_desc": "7.30 PM"}

        performance_time = PerformanceTime.from_api_data(data)

        assert performance_time.date_time == datetime.datetime(
            2027, 1, 15, 19, 30, tzinfo=tzutc()
        )
        assert performance_time.description == "7.30 PM"
        assert performance_time.time == datetime.time(19, 30, tzinfo=tzutc())

    def test_from_api_data_without_date_time(self):
        performance_time = PerformanceTime.from_api_data({"time_desc": "7.30 PM"})

        assert performance_time.date_time is None
        assert performance_time.time is None

    def test_repr(self):
        assert repr(PerformanceTime(description="7.30 PM")) == (
            "<PerformanceTime '7.30 PM'>"
        )
