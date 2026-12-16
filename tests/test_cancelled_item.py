import datetime
import json

from dateutil.tz import tzutc

from pyticketswitch.cancelled_item import CancelledItem


class TestCancelledItem:
    def test_from_api_data(self):
        with open("test_data/cancelled_items.json") as file_handle:
            data = json.load(file_handle)["cancelled_items"][0]

        item = CancelledItem.from_api_data(data)

        assert item.transaction_uuid == "U-00000001"
        assert item.transaction_id == "T000-0000-0001"
        assert item.item_number == 1
        assert item.backend_cancellation_reference == "CANCEL-0001"
        assert item.cancellation_comment == "Performance cancelled"
        assert item.cancelled_at == datetime.datetime(
            2026, 11, 2, 10, 15, tzinfo=tzutc()
        )

    def test_from_api_data_without_timestamp(self):
        item = CancelledItem.from_api_data({"transaction_id": "T000-0000-0001"})

        assert item.transaction_id == "T000-0000-0001"
        assert item.cancelled_at is None

    def test_repr(self):
        item = CancelledItem(transaction_id="T000-0000-0001", item_number=1)

        assert repr(item) == "<CancelledItem T000-0000-0001:1>"
