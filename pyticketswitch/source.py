from __future__ import annotations

from typing import Any

from pyticketswitch.mixins import JSONMixin


class Source(JSONMixin):
    """Represents a source (backend system) that has events available

    Only the code and description are returned by default. The other
    attributes are only filled in when the sources are listed with
    ``source_info=True``, and the contact details only when the source has
    them configured.

    Attributes:
        code (str): the internal code for the source, as in
            :attr:`Event.source_code <pyticketswitch.event.Event.source_code>`.
        description (str): a human readable name for the source.
        system_class (str): the class of backend system.
        system_type (str): a description of the type of backend system.
        terms_and_conditions (str): the source's terms and conditions.
        local_phone (str): local phone number for the source.
        local_fax (str): local fax number for the source.
        international_phone (str): international phone number for the source.
        international_fax (str): international fax number for the source.
        enquiries_email (str): email address for enquiries.
        after_sales_email (str): email address for after sales enquiries.
        postal_address (str): postal address of the source.
        customer_services_url (str): URL of the source's customer services.

    """

    def __init__(
        self,
        code: str | None,
        description: str | None = None,
        system_class: str | None = None,
        system_type: str | None = None,
        terms_and_conditions: str | None = None,
        local_phone: str | None = None,
        local_fax: str | None = None,
        international_phone: str | None = None,
        international_fax: str | None = None,
        enquiries_email: str | None = None,
        after_sales_email: str | None = None,
        postal_address: str | None = None,
        customer_services_url: str | None = None,
    ) -> None:
        self.code = code
        self.description = description
        self.system_class = system_class
        self.system_type = system_type
        self.terms_and_conditions = terms_and_conditions
        self.local_phone = local_phone
        self.local_fax = local_fax
        self.international_phone = international_phone
        self.international_fax = international_fax
        self.enquiries_email = enquiries_email
        self.after_sales_email = after_sales_email
        self.postal_address = postal_address
        self.customer_services_url = customer_services_url

    @classmethod
    def from_api_data(cls, data: dict[str, Any]) -> Source:
        """Creates a new Source object from API data from ticketswitch.

        Args:
            data (dict): one entry from the list returned by the
                ``sources.v1`` API call.

        Returns:
            :class:`Source <pyticketswitch.source.Source>`: a new
            :class:`Source <pyticketswitch.source.Source>` object
            populated with the data from the api.

        """
        kwargs = {
            "code": data.get("source_code"),
            "description": data.get("source_desc_from_config"),
            "system_class": data.get("source_system_class"),
            "system_type": data.get("source_system_type_string"),
            "terms_and_conditions": data.get("source_t_and_c"),
            "local_phone": data.get("source_local_phone"),
            "local_fax": data.get("source_local_fax"),
            "international_phone": data.get("source_international_phone"),
            "international_fax": data.get("source_international_fax"),
            "enquiries_email": data.get("source_enquiries_email"),
            "after_sales_email": data.get("source_after_sales_email"),
            "postal_address": data.get("source_postal_addr"),
            "customer_services_url": data.get("source_customer_services_url"),
        }

        return cls(**kwargs)

    def __repr__(self) -> str:
        return f"<Source {self.code}:{self.description!r}>"
