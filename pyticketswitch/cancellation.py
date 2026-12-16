from __future__ import annotations

from typing import Any

from pyticketswitch.mixins import JSONMixin
from pyticketswitch.order import Order
from pyticketswitch.status import Status
from pyticketswitch.trolley import Trolley


class CancellationResult(JSONMixin):
    """The result of a cancellation.

    Attributes:
        cancelled_item_numbers (list): the item numbers that were cancelled.
        must_also_cancel (list): orders that have to be cancelled with these.
        trolley (:class:`Trolley <pyticketswitch.trolley.Trolley>`): the
            trolley after the cancellation.
        status (:class:`Status <pyticketswitch.status.Status>`): the status of
            the transaction after the cancellation, including the customer
            and user details when requested with **add_customer** and
            **add_user_details**.

    """

    def __init__(
        self,
        cancelled_item_numbers: list[int] | None = None,
        must_also_cancel: list[Order] | None = None,
        trolley: Trolley | None = None,
        status: Status | None = None,
    ) -> None:
        self.cancelled_item_numbers = cancelled_item_numbers
        self.must_also_cancel = must_also_cancel
        self.trolley = trolley
        self.status = status

    @classmethod
    def from_api_data(cls, data: dict[str, Any]) -> CancellationResult:
        kwargs = {
            "cancelled_item_numbers": data.get("cancelled_item_numbers", []),
            "trolley": Trolley.from_api_data(data),
            # cancel.v1 returns the same as status.v1 plus the cancelled items
            "status": (
                Status.from_api_data(data) if "transaction_status" in data else None
            ),
        }

        raw_must_also_cancel = data.get("must_also_cancel")
        if raw_must_also_cancel:
            must_also_cancel = [
                Order.from_api_data(order) for order in raw_must_also_cancel
            ]
            kwargs.update(must_also_cancel=must_also_cancel)

        return cls(**kwargs)

    def is_fully_cancelled(self) -> bool:
        if self.trolley is None or not self.trolley.bundles:
            return False
        for bundle in self.trolley.bundles:
            if not bundle.orders:
                return False
            for order in bundle.orders:
                if order.cancellation_status != "cancelled":
                    return False

        return True
