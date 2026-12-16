import datetime
import json

from dateutil.tz import tzutc

from pyticketswitch.agent_reference_transaction import AgentReferenceTransaction
from pyticketswitch.status import Status


class TestAgentReferenceTransaction:
    def test_from_api_data(self):
        with open("test_data/lookup_agent_ref.json") as file_handle:
            data = json.load(file_handle)["results"][0]

        transaction = AgentReferenceTransaction.from_api_data(data)

        assert transaction.transaction_uuid == "U-00000002"
        assert transaction.transaction_id == "T000-0000-0002"
        assert transaction.purchased_at == datetime.datetime(
            2026, 11, 2, 10, 15, tzinfo=tzutc()
        )
        assert transaction.status is None

    def test_from_api_data_with_status(self):
        data = {
            "transaction_id": "T000-0000-0002",
            "transaction_uuid": "U-00000002",
            "transaction_status": "purchased",
            "purchase_iso8601_date_and_time": "2026-11-02T10:15:00Z",
            "trolley_contents": {"transaction_uuid": "U-00000002"},
        }

        transaction = AgentReferenceTransaction.from_api_data(data)

        assert isinstance(transaction.status, Status)
        assert transaction.status.status == "purchased"
        assert transaction.status.trolley is not None
        assert transaction.status.trolley.transaction_uuid == "U-00000002"

    def test_repr(self):
        transaction = AgentReferenceTransaction(transaction_id="T000-0000-0002")

        assert repr(transaction) == "<AgentReferenceTransaction T000-0000-0002>"

    def test_from_api_data_with_user_details(self):
        data = {
            "transaction_id": "T000-0000-0002",
            "transaction_status": "purchased",
            "purchase_user_details": {"user_id": "demo"},
        }

        transaction = AgentReferenceTransaction.from_api_data(data)

        assert transaction.status.purchase_user_details == {"user_id": "demo"}
