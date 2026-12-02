from __future__ import annotations

import datetime
from typing import Any

from pyticketswitch.mixins import JSONMixin
from pyticketswitch.status import Status
from pyticketswitch.utils import isostr_to_datetime


class AgentReferenceTransaction(JSONMixin):
    """A transaction found by its agent reference

    Returned by
    :meth:`Client.lookup_agent_reference <pyticketswitch.client.Client.lookup_agent_reference>`.

    Attributes:
        transaction_uuid (str): the identifier of the transaction.
        transaction_id (str): the old style identifier of the transaction.
        purchased_at (datetime.datetime): when the transaction was purchased.
        status (:class:`Status <pyticketswitch.status.Status>`): the full
            status of the transaction. Only present when the lookup was made
            with ``add_status=True``.

    """

    def __init__(
        self,
        transaction_uuid: str | None = None,
        transaction_id: str | None = None,
        purchased_at: datetime.datetime | None = None,
        status: Status | None = None,
    ) -> None:
        self.transaction_uuid = transaction_uuid
        self.transaction_id = transaction_id
        self.purchased_at = purchased_at
        self.status = status

    @classmethod
    def from_api_data(cls, data: dict[str, Any]) -> AgentReferenceTransaction:
        """Creates a new AgentReferenceTransaction object from API data.

        Args:
            data (dict): one entry from the ``results`` list in the response
                from the ``lookup_agent_ref.v1`` API call.

        Returns:
            :class:`AgentReferenceTransaction
            <pyticketswitch.agent_reference_transaction.AgentReferenceTransaction>`:
            a new object populated with the data from the api.

        """
        raw_purchased_at = data.get("purchase_iso8601_date_and_time")

        kwargs = {
            "transaction_uuid": data.get("transaction_uuid"),
            "transaction_id": data.get("transaction_id"),
            "purchased_at": (
                isostr_to_datetime(raw_purchased_at) if raw_purchased_at else None
            ),
            # the full status is only there when the call was made with
            # add_status and the transaction record could be fetched
            "status": (
                Status.from_api_data(data) if "transaction_status" in data else None
            ),
        }

        return cls(**kwargs)

    def __repr__(self) -> str:
        return f"<AgentReferenceTransaction {self.transaction_id}>"
