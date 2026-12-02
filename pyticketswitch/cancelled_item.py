from __future__ import annotations

import datetime
from typing import Any

from pyticketswitch.mixins import JSONMixin
from pyticketswitch.utils import isostr_to_datetime


class CancelledItem(JSONMixin):
    """An item of a purchase that has since been cancelled

    Returned by
    :meth:`Client.list_cancelled_items <pyticketswitch.client.Client.list_cancelled_items>`.

    Attributes:
        transaction_uuid (str): the identifier of the transaction.
        transaction_id (str): the old style identifier of the transaction.
        item_number (int): the number of the cancelled item in the
            transaction.
        backend_cancellation_reference (str): the cancellation reference from
            the backend system.
        cancellation_comment (str): a comment on the cancellation.
        cancelled_at (datetime.datetime): when the item was cancelled.

    """

    def __init__(
        self,
        transaction_uuid: str | None = None,
        transaction_id: str | None = None,
        item_number: int | None = None,
        backend_cancellation_reference: str | None = None,
        cancellation_comment: str | None = None,
        cancelled_at: datetime.datetime | None = None,
    ) -> None:
        self.transaction_uuid = transaction_uuid
        self.transaction_id = transaction_id
        self.item_number = item_number
        self.backend_cancellation_reference = backend_cancellation_reference
        self.cancellation_comment = cancellation_comment
        self.cancelled_at = cancelled_at

    @classmethod
    def from_api_data(cls, data: dict[str, Any]) -> CancelledItem:
        """Creates a new CancelledItem object from API data from ticketswitch.

        Args:
            data (dict): one entry from the ``cancelled_items`` list in the
                response from the ``cancelled_items.v1`` API call.

        Returns:
            :class:`CancelledItem <pyticketswitch.cancelled_item.CancelledItem>`:
            a new :class:`CancelledItem
            <pyticketswitch.cancelled_item.CancelledItem>` object populated
            with the data from the api.

        """
        timestamp = data.get("cancellation_timestamp") or {}
        raw_cancelled_at = timestamp.get("cancellation_iso8601_date_and_time")

        kwargs = {
            "transaction_uuid": data.get("transaction_uuid"),
            "transaction_id": data.get("transaction_id"),
            "item_number": data.get("item_number"),
            "backend_cancellation_reference": data.get("backend_cancellation_ref"),
            "cancellation_comment": data.get("cancellation_comment"),
            "cancelled_at": (
                isostr_to_datetime(raw_cancelled_at) if raw_cancelled_at else None
            ),
        }

        return cls(**kwargs)

    def __repr__(self) -> str:
        return f"<CancelledItem {self.transaction_id}:{self.item_number}>"
