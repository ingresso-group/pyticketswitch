from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pyticketswitch.country import Country
from pyticketswitch.mixins import JSONMixin

if TYPE_CHECKING:
    from pyticketswitch._typing import Number


class City(JSONMixin):
    """Represents a city that has events available to the user

    Attributes:
        code (str): the internal city code, for example ``london-uk``. This
            is the value to pass as ``city_code`` when searching for events.
        description (str): a human readable name for the city.
        country (:class:`Country <pyticketswitch.country.Country>`): the
            country the city is in.
        latitude (float): latitude of the centre of the city.
        longitude (float): longitude of the centre of the city.
        radius (int): radius of the city in kilometres.

    """

    def __init__(
        self,
        code: str | None,
        description: str | None = None,
        country: Country | None = None,
        latitude: Number | None = None,
        longitude: Number | None = None,
        radius: int | None = None,
    ) -> None:
        self.code = code
        self.description = description
        self.country = country
        self.latitude = latitude
        self.longitude = longitude
        self.radius = radius

    @classmethod
    def from_api_data(cls, data: dict[str, Any]) -> City:
        """Creates a new City object from API data from ticketswitch.

        Args:
            data (dict): one entry from the list returned by the
                ``cities.v1`` API call.

        Returns:
            :class:`City <pyticketswitch.city.City>`: a new
            :class:`City <pyticketswitch.city.City>` object
            populated with the data from the api.

        """
        country = None
        if data.get("country_code"):
            country = Country.from_api_data(data)

        kwargs = {
            "code": data.get("city_key"),
            "description": data.get("city_desc"),
            "country": country,
            "latitude": data.get("city_lat"),
            "longitude": data.get("city_long"),
            "radius": data.get("city_rad_km"),
        }

        return cls(**kwargs)

    def __repr__(self) -> str:
        return f"<City {self.code}:{self.description!r}>"
