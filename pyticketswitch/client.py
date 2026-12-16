from __future__ import annotations

import datetime
import decimal
import logging
from typing import TYPE_CHECKING, Any, cast

import requests

import pyticketswitch
from pyticketswitch import exceptions, utils
from pyticketswitch.agent_reference_transaction import AgentReferenceTransaction
from pyticketswitch.availability import AvailabilityMeta
from pyticketswitch.callout import Callout
from pyticketswitch.cancellation import CancellationResult
from pyticketswitch.cancelled_item import CancelledItem
from pyticketswitch.city import City
from pyticketswitch.country import Country
from pyticketswitch.currency import CurrencyMeta
from pyticketswitch.discount import Discount
from pyticketswitch.event import Event, EventMeta
from pyticketswitch.month import Month
from pyticketswitch.performance import Performance, PerformanceMeta
from pyticketswitch.performance_time import PerformanceTime
from pyticketswitch.reservation import Reservation
from pyticketswitch.send_method import SendMethod
from pyticketswitch.sold_order import SoldOrder
from pyticketswitch.source import Source
from pyticketswitch.status import Status
from pyticketswitch.supplied_order import SuppliedOrder
from pyticketswitch.ticket_type import TicketType
from pyticketswitch.trolley import Trolley
from pyticketswitch.user import User

if TYPE_CHECKING:
    from requests.auth import AuthBase

    from pyticketswitch._typing import Number
    from pyticketswitch.callout import Callout
    from pyticketswitch.currency import CurrencyMeta
    from pyticketswitch.customer import Customer
    from pyticketswitch.payment_methods import PaymentMethod
    from pyticketswitch.user import User

logger = logging.getLogger(__name__)

POST = "post"
GET = "get"
DEFAULT_ROOT_URL = "https://api.ticketswitch.com"

# Fields that carry PCI-DSS sensitive cardholder/authentication data.
#
# ``card_number`` is the full PAN (Primary Account Number) and ``cv_two`` is
# the card's CVV2/CV2 security code - PCI-DSS classifies the latter as
# "Sensitive Authentication Data" which must *never* be stored. Neither is
# ever logged, not even partially: they are dropped from anything we log.
#
# See ``pyticketswitch.payment_methods.CardDetails.as_api_parameters`` for
# where these field names originate - it is the only payment method that
# carries raw card data (``RedirectionDetails``, ``StripeDetails`` and
# ``CiderDetails`` only ever carry tokens/URLs, never a raw PAN or CVV2).
SENSITIVE_FIELDS = frozenset({"card_number", "cv_two"})


def redact_sensitive_params(params: Any) -> Any:
    """Return a copy of ``params`` without the PCI-DSS sensitive fields.

    This must only ever be used to build a value for logging - the returned
    dict is a copy, the original ``params`` (used for the actual API call)
    is left completely untouched.
    """
    if not isinstance(params, dict):
        return params

    return {key: value for key, value in params.items() if key not in SENSITIVE_FIELDS}


def redact_sensitive_data(data: Any) -> Any:
    """Recursively return a copy of ``data`` without the sensitive fields.

    Used to sanitise API responses before they are logged. In practice the
    ticketswitch API never echoes the card number or CVV2 back in a
    response (only card *types*/booleans such as ``accepted_cards`` or
    ``failed_cv_two`` are returned) but this walks nested dicts/lists so
    that logging stays safe even if that were ever to change, or an
    undocumented field carried it.
    """
    if isinstance(data, dict):
        return {
            key: redact_sensitive_data(value)
            for key, value in data.items()
            if key not in SENSITIVE_FIELDS
        }

    if isinstance(data, list):
        return [redact_sensitive_data(item) for item in data]

    return data


class Client:
    """Client wraps the ticketswitch f13 API.

    Client contains auth details and provides helper methods for calling
    the f13 endpoints.

    Attributes:
        user (str): user id used to connect to the api.
        password (str): Password for the user used to connect to the api.
        url (:obj:`str`, optional): Root url for the API.
            Defaults to https://api.ticketswitch.com.
        sub_user (:obj:`str`, optional): the sub user is used to indicate a
            specific agent of the holder of the main users account requests
            is being made for. For example a travel agent might hold the main
            account but an agent in the london office might specify `london` as
            their sub user, whereas an agent in belfast might specify `belfast`
            or even something more specific. Defaults to None
        language (:obj:`str`, optional): prefered IETF language tag. When
            available this will translate text to the specified language. When
            None language defaults to user's preference. Defaults to None.
        tracking_id (:obj:`str`, optional): a tracking ID to use with requests
        use_decimal (bool): parse JSON numbers as decimal. Default is `False`
            but this use is deprecated and decimals are recommended.
        **kwargs: Additional arbitrary key word arguments to keep with the
            object.

    """

    def __init__(
        self,
        user: str,
        password: str | None,
        url: str = DEFAULT_ROOT_URL,
        sub_user: str | None = None,
        language: str | None = None,
        tracking_id: str | None = None,
        use_decimal: bool = False,
        **kwargs: Any,
    ) -> None:
        self.user = user
        self.password = password
        self.url = url
        self.sub_user = sub_user
        self.language = language
        self.tracking_id = tracking_id
        self.use_decimal = use_decimal
        self.kwargs = kwargs

    def get_url(self, end_point: str) -> str:
        """Get the url for a given endpoint

        Args:
            end_point (str): the target api end point, for example events.v1 or
                performances.v1

        Returns:
            str: the full url for the given endpoint, contains the base url and
            endpoint

        """

        return f"{self.url}/f13/{end_point}/"

    @utils.deprecated
    def get_auth_params(self) -> dict[str, Any]:
        """Get the authentication parameters for inclusion in requests.

        **This method is deprecated** - please use `get_extra_params` instead.

        This this method is intended to be overwritten if
        additional/alternative auth params need to be provided

        Returns:
            dict: auth params that passed to requests

        """
        return {}

    def get_extra_params(self) -> dict[str, Any]:
        """Get additional parameters for inclusion in requests.

        This method is intended to be overwritten if additional/alternative
        parameters need to be provided in the query string or POST body.

        Returns:
            dict: parameters that will be included in the request
        """
        extra_params = {}
        # Call the deprecated method if it has been overridden
        if not hasattr(self.get_auth_params, "is_deprecated"):
            utils.deprecation_warning(
                "Function get_auth_params() is deprecated and should not be used",
                stacklevel=3,
            )
            extra_params.update(self.get_auth_params())
        elif self.sub_user:
            extra_params.update(sub_id=self.sub_user)

        return extra_params

    def get_auth(self) -> tuple[bytes, bytes] | AuthBase | None:
        """Get the authentication parameter for the raw request

        This method is intended to be overwritten if required.

        Returns:
            :class:`requests.auth.AuthBase`: the authentication parameter
                accepted by the `requests` module
        """
        if self.user and self.password:
            return (self.user.encode("utf-8"), self.password.encode("utf-8"))

    def get_user_agent(self) -> str:
        """Get the user agent for the raw request

        This method is intended to be overwritten by subclasses that want
        a custom User-Agent header for the requests

        Returns:
            :str: the user agent string
        """
        return f"pyticketswitch {pyticketswitch.__version__}"

    def get_headers(self, headers: dict[str, Any]) -> dict[str, Any]:
        """Generate common headers to send with all requests

        Returns:
            dict: key value map of headers

        """
        if self.language:
            headers.update({"Accept-Language": self.language})

        # Modify user agent to report Pyticketswitch version
        headers.update({"User-Agent": self.get_user_agent()})

        return headers

    def get_tracking_params(
        self, custom_tracking_id: str | None = None
    ) -> dict[str, Any]:
        """
        Return current request's session tracking id
        or custom tracking id passed
        """
        tracking_id = custom_tracking_id or self.tracking_id
        if tracking_id:
            return {"tsw_session_track_id": tracking_id}
        return {}

    def get_session(self) -> requests.Session:
        """Get the requests.Session instance to use to make HTTP requests

        By default this method will create a new session for each request. This
        replicates the default behaviour of the requests library:
        https://github.com/kennethreitz/requests/blob/ead8fba84b12e7496c65272a07de47d553aa0ca0/requests/api.py#L57-L58

        A common modification to this class would be to overload this method to
        provide a single session instance across all calls to take advantage of
        keep-alive.

        .. note:: remember to also overload
                  :meth:`cleanup_session <pyticketswitch.client.Client.cleanup_session>`
                  as well or you connections/session might be unexpectedly killed.
        """
        return requests.Session()

    def cleanup_session(self, session: requests.Session) -> None:
        """Cleans up sessions so that we don't leave open sockets.

        If you want to add support for persistent connections, then you should
        noop this method so it does nothing.

        Args:
            session (:class:`requests.Session`): the http session to clean up.
        """
        logger.debug("requests session cleaning up")
        session.close()

    def make_request(
        self,
        endpoint: str,
        params: dict[str, Any],
        method: str = GET,
        headers: dict[str, Any] | None = None,
        timeout: float | tuple[float, float | None] | None = None,
    ) -> dict[str, Any]:
        """Makes actual requests to the API

        Args:
            endpoint (str): target API endpoint
            params (dict): parameters to provide to requests
            method (str): HTTP method to make the request with
                valid values are ``post`` and ``get``. Defaults to ``get``.
            headers (dict): headers to include with the request
            timeout (float | tuple): timeout to include with the request, in
                seconds. Either a single value or a ``(connect, read)`` tuple.
                Defaults to ``None``.

        Returns:
            dict: The body of the response after deserialising from JSON

        Raises:
            AuthenticationError: When authentication details provided are
                invalid
            InvalidResponseError: When the status code of the response is not
                200
            APIError: When any other explict errors are returned from the API
        """

        if headers is None:
            headers = {}

        url = self.get_url(endpoint)
        params.update(self.get_extra_params())
        if not params.get("tsw_session_track_id"):
            params.update(self.get_tracking_params())

        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(
                "url: %s; endpoint: %s; params: %s",
                self.url,
                endpoint,
                redact_sensitive_params(params),
            )

        raw_headers = self.get_headers(headers)

        auth = self.get_auth()

        session = self.get_session()

        if method == POST:
            response = session.post(
                url,
                auth=cast("Any", auth),
                data=params,
                headers=raw_headers,
                timeout=timeout,
            )
        else:
            response = session.get(
                url,
                auth=cast("Any", auth),
                params=params,
                headers=raw_headers,
                timeout=timeout,
            )

        self.cleanup_session(session)

        parse_float = decimal.Decimal if self.use_decimal else float

        try:
            contents = response.json(parse_float=parse_float)
        except ValueError:
            # unparseable response - the body can't be reliably redacted (e.g.
            # a truncated JSON payload may still contain card data), so never
            # log it; only log safe metadata.
            logger.debug(
                "unparseable response: endpoint: %s; status code: %s",
                endpoint,
                response.status_code,
            )
            raise exceptions.InvalidResponseError(
                f"Unable to parse json data from {endpoint} response with status "
                f"code `{response.status_code}`"
            ) from None

        if logger.isEnabledFor(logging.DEBUG):
            logger.debug("response: %s", redact_sensitive_data(contents))

        if "error_code" in contents:
            if contents["error_code"] == 3:
                raise exceptions.AuthenticationError(
                    contents["error_desc"],
                    contents["error_code"],
                    response,
                )

            if response.status_code == 410:
                raise exceptions.CallbackGoneError(
                    contents["error_desc"],
                    contents["error_code"],
                    response,
                )

            raise exceptions.APIError(
                contents["error_desc"],
                contents["error_code"],
                response,
            )

        if response.status_code == 401:
            raise exceptions.AuthenticationError(
                contents,
                response.status_code,
                response,
            )

        if response.status_code != 200:
            raise exceptions.InvalidResponseError(
                f"got status code `{response.status_code}` from {endpoint}"
            )

        return contents

    def test(self) -> User:
        """Test the connection

        Wraps `/f13/test.v1`_

        will return the running user on sucess and will raise an exception
        if the authentication details are invalid.

        This call is not required, but may be useful for validating auth
        credentials, or checking on the health of the ticketswitch API.

        Returns:
            :obj:`pyticketswitch.user.User`: details about the user calling the API

        .. _`/f13/test.v1`: http://docs.ingresso.co.uk/#test

        """
        response = self.make_request("test.v1", {})

        return User.from_api_data(response)

    def add_optional_kwargs(
        self,
        params: dict[str, Any],
        availability: bool = False,
        availability_with_performances: bool = False,
        extra_info: bool = False,
        reviews: bool = False,
        media: bool = False,
        cost_range: bool = False,
        best_value_offer: bool = False,
        max_saving_offer: bool = False,
        min_cost_offer: bool = False,
        top_price_offer: bool = False,
        no_singles_data: bool = False,
        cost_range_details: bool = False,
        source_info: bool = False,
        tracking_id: str | None = None,
        **kwargs: Any,
    ) -> None:
        """Adds additional arguments to the requests.

        All client methods will take several optional arguments that will
        extend the data returned with addtional information about the returned
        objects.

        Generally these are applicable to objects that return events, however
        some arguments will also augment performances, cost ranges, and
        availability details.

        `See the main F13 documentation for more details.
        <http://docs.ingresso.co.uk/#additional-parameters>`_

        Args:
            params (dict): The parameters dictionary into which any additional
                paramters will be added
            availability (bool): Includes general information
                about availability of events and performances.
            availability_with_performances (bool): Includes
                detailed information about avilability of events and includes
                performance information.
            extra_info (bool): Includes additional event
                textual content. Defaults to :obj:`False`.
            reviews (bool): Includes event reviews when
                available. Defaults to :obj:`False`.
            media (bool): Includes any media assets associated
                with an event. Defaults to :obj:`False`.
            cost_range (bool): Include price range estimates.
                Defaults to :obj:`False`.
            best_value_offer (bool): requires **cost_range**.
                Includes the offer with the highest percentage saving in cost
                range information. Defaults to :obj:`False`.
            max_saving_offer (bool): requires **cost_range**.
                Includes the offer with the highest absolute saving in cost
                range information. Defaults to :obj:`False`.
            min_cost_offer (bool): requires **cost_range**.
                Includes the offer with the lowest cost in cost range
                information. Defaults to :obj:`False`.
            top_price_offer (bool): requires **cost_range**.
                Includes the offer with the highest cost in cost range
                information. Defaults to :obj:`False`.
            no_singles_data (bool): requires **cost_range**.
                This returns another cost range object that excludes
                availability with only one consecutive seat available.
                Defaults to :obj:`False`.
            cost_range_details (bool): Cost range information for
                each available price band.  Defaults to :obj:`False`.
            source_info (bool): includes information on the source
                system. defaults to :obj:`false`.
            tracking_id (string): Add custom tracking id to the request
            **kwargs: Additional or override parameters to send with the
                request.
        """

        if extra_info:
            params.update(req_extra_info=True)

        if reviews:
            params.update(req_reviews=True)

        if media:
            params.update(
                {
                    "req_media_triplet_one": True,
                    "req_media_triplet_two": True,
                    "req_media_triplet_three": True,
                    "req_media_triplet_four": True,
                    "req_media_triplet_five": True,
                    "req_media_triplet_one_wide": True,
                    "req_media_triplet_two_wide": True,
                    "req_media_triplet_three_wide": True,
                    "req_media_triplet_four_wide": True,
                    "req_media_triplet_five_wide": True,
                    "req_media_seating_plan": True,
                    "req_media_square": True,
                    "req_media_landscape": True,
                    "req_media_marquee": True,
                    "req_video_iframe": True,
                    "req_media_supplier": True,
                }
            )

        if cost_range:
            params.update(req_cost_range=True)

        if best_value_offer:
            params.update(req_cost_range_best_value_offer=True, req_cost_range=True)

        if max_saving_offer:
            params.update(req_cost_range_max_saving_offer=True, req_cost_range=True)

        if min_cost_offer:
            params.update(req_cost_range_min_cost_offer=True, req_cost_range=True)

        if top_price_offer:
            params.update(req_cost_range_top_price_offer=True, req_cost_range=True)

        if no_singles_data:
            params.update(req_cost_range_no_singles_data=True, req_cost_range=True)

        if cost_range_details:
            params.update(req_cost_range_details=True)

        if availability:
            params.update(req_avail_details=True)

        if availability_with_performances:
            params.update(req_avail_details=True, req_avail_details_with_perfs=True)

        if tracking_id:
            params.update(self.get_tracking_params(custom_tracking_id=tracking_id))

        if source_info:
            params.update(req_src_info=True)
        params.update(kwargs)

    @staticmethod
    def _departure_params(
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
    ) -> dict[str, Any]:
        """Parameters for the departure date and duration of an event.

        Only events that need them (such as hotels and tours) use these, the
        API ignores them for every other event.

        Args:
            departure_date (datetime.date): the date of departure. A string
                is sent as it is, as it was before this was a named argument,
                so it should be in the ``YYYYMMDD`` format.
            duration (int): the duration, for example the number of nights.

        Returns:
            dict: the parameters to send. Empty when neither is set.

        Raises:
            InvalidParametersError: when departure_date is not a
                datetime.date object or a string.

        """
        params: dict[str, Any] = {}

        if departure_date:
            if isinstance(departure_date, datetime.date):
                departure_date = departure_date.strftime("%Y%m%d")
            elif not isinstance(departure_date, str):
                raise exceptions.InvalidParametersError(
                    "departure_date is not a datetime.date instance"
                )
            params.update(departure_date=departure_date)

        if duration:
            params.update(duration=duration)

        return params

    def _performance_list_params(
        self,
        event_id: str,
        number_of_seats: int | None = None,
        using_seat_selection: bool | None = None,
        add_unavailable_performances: bool | None = None,
        perf_sort_order: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
    ) -> dict[str, Any]:
        """Handle arguments common to the performance, month and time lists.

        Raises:
            InvalidParametersError: when number_of_seats is given without
                using_seat_selection, which the API requires with it.

        """
        if number_of_seats and using_seat_selection is None:
            raise exceptions.InvalidParametersError(
                "number_of_seats needs using_seat_selection to be True or False"
            )

        params: dict[str, Any] = {"event_id": event_id}

        if number_of_seats:
            params.update(no_of_seats=number_of_seats)

        # sent whenever given, so a raw no_of_seats in kwargs keeps its flag
        if using_seat_selection is not None:
            params.update(using_seat_selection=using_seat_selection)

        optional_params = {
            "add_unavailable_performances": add_unavailable_performances,
            "perf_sort_order": perf_sort_order,
        }
        params.update(utils.filter_none_from_parameters(optional_params))
        params.update(self._departure_params(departure_date, duration))

        return params

    def list_countries(self) -> list[Country]:
        """List all countries, sorted by name

        Wraps ``/f13/countries.v1``

        Returns:
            list: a list of :class:`Countries <pyticketswitch.country.Country>`.

        Raises:
            InvalidResponseError: when the response is in an unexpected format

        """
        response: Any = self.make_request("countries.v1", {})

        if not isinstance(response, list):
            raise exceptions.InvalidResponseError("expected a list of countries")

        return [Country.from_api_data(data) for data in response]

    def list_cities(self, country_code: str | None = None, **kwargs: Any) -> list[City]:
        """List the cities that have events available to the user

        Wraps ``/f13/cities.v1``

        The cities are sorted by country name, then by city name.

        Args:
            country_code (str): only list cities in this country, specified by
                its ISO 3166-1 country code. Defaults to :obj:`None`.
            **kwargs: arbitrary additional raw keyword arguments to add to the
                parameters, for example the event search criteria.

        Returns:
            list: a list of :class:`Cities <pyticketswitch.city.City>`.

        Raises:
            InvalidResponseError: when the response is in an unexpected format

        """
        params: dict[str, Any] = {}

        if country_code:
            params.update(country_code=country_code)

        params.update(kwargs)

        response: Any = self.make_request("cities.v1", params)

        if not isinstance(response, list):
            raise exceptions.InvalidResponseError("expected a list of cities")

        return [City.from_api_data(data) for data in response]

    def list_sources(
        self,
        keywords: list[str] | None = None,
        start_date: datetime.date | None = None,
        end_date: datetime.date | None = None,
        country_code: str | None = None,
        city_code: str | None = None,
        **kwargs: Any,
    ) -> list[Source]:
        """List the sources (backend systems) that have events available

        Wraps ``/f13/sources.v1``

        The sources are the ones that have events matching the same search
        criteria as :meth:`list_events`. Pass ``source_info=True`` to get the
        full details of each source rather than only its code and description.

        Args:
            keywords (list): list of keyword strings. Defaults to :obj:`None`.
            start_date (datetime.date): only include events that have a
                performance after this date. Defaults to :obj:`None`.
            end_date (datetime.date): only include events that have a
                performance before this date. Defaults to :obj:`None`.
            country_code (str): only include events in this country, specified
                by its ISO 3166-1 country code. Defaults to :obj:`None`.
            city_code (str): only include events in this city, for example
                ``london-uk``. Defaults to :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            list: a list of :class:`Sources <pyticketswitch.source.Source>`.

        Raises:
            InvalidResponseError: when the response is in an unexpected format

        """
        params: dict[str, Any] = {}

        if keywords:
            params.update(keywords=",".join(keywords))

        if start_date or end_date:
            params.update(date_range=utils.date_range_str(start_date, end_date))

        if country_code:
            params.update(country_code=country_code)

        if city_code:
            params.update(city_code=city_code)

        self.add_optional_kwargs(params, **kwargs)

        response: Any = self.make_request("sources.v1", params)

        if not isinstance(response, list):
            raise exceptions.InvalidResponseError("expected a list of sources")

        return [Source.from_api_data(data) for data in response]

    def check_email_address(self, email_address: str) -> bool:
        """Check that an email address will be accepted at purchase time

        Wraps ``/f13/email_check.v1``

        This makes the same check as :meth:`make_purchase` does, so it can be
        used to validate a customer's email address before purchasing.

        Args:
            email_address (str): the email address to check.

        Returns:
            bool: :obj:`True` when the email address is acceptable.

        Raises:
            APIError: when the email address is not acceptable. The
                ``error_code`` is ``2000`` when the address is invalid, with
                the reason in the message, and ``8`` when the address is
                blank but the user needs one.

        """
        self.make_request("email_check.v1", {"email_address": email_address})

        return True

    def list_events(
        self,
        keywords: list[str] | None = None,
        start_date: datetime.date | None = None,
        end_date: datetime.date | None = None,
        country_code: str | None = None,
        city_code: str | None = None,
        latitude: Number | None = None,
        longitude: Number | None = None,
        radius: Number | None = None,
        include_dead: bool = False,
        sort_order: str | None = None,
        page: int = 0,
        page_length: int = 0,
        add_dead_events: bool | None = None,
        add_user_suffixes: bool | None = None,
        add_layout_flags: bool | None = None,
        **kwargs: Any,
    ) -> tuple[list[Event], EventMeta]:
        """List events with the given parameters

        Wraps `/f13/events.v1`_

        Called with out arguments this method will return all live events
        available to the user.

        Args:
            keywords (list): list of keyword strings. For example:
                ``keywords=['sadlers', 'nutcracker']``. Defaults to
                :obj:`None`.
            start_date (datetime.date): only show events that
                have a performance after this date. Defaults to :obj:`None`.
            end_date (datetime.date): only show events that have
                a performance before this date. Defaults to :obj:`None`.
            country_code (string): only show events in this country.
                the country is specified by it's ISO 3166-1 country code.
                Defaults to :obj:`None`.
            city_code: (string): specified by the internal city code. As
                a rule of thumb this is the lowercase city name followed by
                a hyphen followed by the ISO 3166-1 country code. For example:
                ``london-uk``, ``new_york-us``, ``berlin-de``.  Defaults to
                :obj:`None`.
            latitude (float): only show events near this latitude.
                valid only in combination with longitude and radius. Defaults
                to :obj:`None`.
            longitude (float): only show events near this longitude.
                valid only in combination with latitude and radius. Defaults
                to :obj:`None`.
            radius (float): only show events inside this radius
                relative to the provided coordinates (latitude & longitude
                above). Units are kilometers. Defaults to :obj:`None`.
            include_dead (bool): sends ``include_dead``, which
                ``events.v1`` does not read. Use **add_dead_events** to include
                dead events. Defaults to :obj:`False`.
            sort_order (string): order the returned events by the
                specified metric. See
                :ref:`sorting search results <sorting_search_results>`.
                Defaults to :obj:`None`
            page (int): the page of a paginated response.
            page_length (int): how many performances are
                returned per page.
            add_dead_events (bool): when :obj:`True` the results include
                events that are dead (no longer available to purchase from).
                Defaults to :obj:`None`, which leaves them out.
            add_user_suffixes (bool): when :obj:`False` the event
                descriptions are not given the user's automatic suffixes.
                Defaults to :obj:`None`, which adds them.
            add_layout_flags (bool): when :obj:`True` each event says whether
                it has a seating layout (see :meth:`get_layout`). Defaults to
                :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            list, :class:`EventMeta <pyticketswitch.event.EventMeta>`: a list
            of :class:`Events <pyticketswitch.event.Event>` objects and meta
            information for those events.

        Raises:
            InvalidGeoParameters: when latitude, longitude, or radius is
                specified without the rest of the required geographic
                parameters.
            InvalidResponse: when the response is in an unexpected format

        .. _`/f13/events.v1`: http://docs.ingresso.co.uk/#events-list

        """

        params: dict[str, Any] = {}

        if keywords:
            params.update(keywords=",".join(keywords))

        if start_date or end_date:
            params.update(date_range=utils.date_range_str(start_date, end_date))

        if country_code:
            params.update(country_code=country_code)

        if city_code:
            params.update(city_code=city_code)

        geo = [latitude, longitude, radius]
        if all(v is not None for v in geo):
            params.update(circle=f"{latitude}:{longitude}:{radius}")
        elif any(v is not None for v in geo):
            raise exceptions.InvalidGeoParameters(
                "Geo data must include latitude, longitude, and radius",
            )

        if include_dead:
            params.update(include_dead=True)

        if sort_order:
            params.update(sort_order=sort_order)

        if page > 0:
            params.update(page_no=page)
        if page_length > 0:
            params.update(page_len=page_length)

        optional_params = {
            "add_dead_events": add_dead_events,
            "add_user_suffixes": add_user_suffixes,
            "add_layout_flags": add_layout_flags,
        }
        params.update(utils.filter_none_from_parameters(optional_params))

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("events.v1", params)

        if "results" not in response:
            raise exceptions.InvalidResponseError("got no results key in json response")

        result = response.get("results", {})
        raw_events = result.get("event", [])
        events = [Event.from_api_data(data) for data in raw_events]

        meta = EventMeta.from_api_data(response)
        return events, meta

    def get_events(
        self,
        event_ids: list[str],
        with_addons: bool = False,
        with_upsells: bool = False,
        exclude_dead_events: bool | None = None,
        add_layout_flags: bool | None = None,
        **kwargs: Any,
    ) -> tuple[dict[str, Event], EventMeta]:
        """Get events with the given id's

        Wraps `/f13/events_by_id.v1`_

        Args:
            event_ids (list): list of event IDs
            with_addons (bool): include add-on events
            with_upsells (bool): include upsell events
            exclude_dead_events (bool): when :obj:`True` events that are dead
                (no longer available to purchase from) are left out. Defaults
                to :obj:`None`, which includes them.
            add_layout_flags (bool): when :obj:`True` each event says whether
                it has a seating layout (see :meth:`get_layout`). Defaults to
                :obj:`None`.
            **kwargs:
                see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            dict, :class:`EventMeta <pyticketswitch.event.EventMeta>`:
            :class:`Events <pyticketswitch.event.Event>` indexed by event
            ID and meta information for those events.

        Raises:
            InvalidResponse: when the response is in an unexpected format

        .. _`/f13/events_by_id.v1`: http://docs.ingresso.co.uk/#events-by-id

        """
        params: dict[str, Any] = {}

        if event_ids:
            params.update(event_id_list=",".join(event_ids))

        self.add_optional_kwargs(params, **kwargs)

        if with_addons:
            params.update(add_add_ons=with_addons)

        if with_upsells:
            params.update(add_upsells=with_upsells)

        optional_params = {
            "exclude_dead_events": exclude_dead_events,
            "add_layout_flags": add_layout_flags,
        }
        params.update(utils.filter_none_from_parameters(optional_params))

        response = self.make_request("events_by_id.v1", params)

        if "events_by_id" not in response:
            raise exceptions.InvalidResponseError(
                "got no events_by_id key in json response"
            )

        events_by_id = response.get("events_by_id", {})
        events = {
            event_id: Event.from_events_by_id_api_data(raw_event)
            for event_id, raw_event in events_by_id.items()
            if raw_event.get("event")
        }

        meta = EventMeta.from_api_data(response)
        return events, meta

    def get_event(self, event_id: str, **kwargs: Any) -> tuple[Event | None, EventMeta]:
        """Get a specific event by id

        Helper method to avoid having to do something like this lots of times::

            >>> client.get_events(['6IF'])['6IF']
            <Event 6IF:Matthew Bourne's Nutcracker TEST>

        Instead this interface is much less stuttery::

            >>> client.get_event('6IF')
            <Event 6IF:Matthew Bourne's Nutcracker TEST>

        Args:
            event_id (str): ID of the event to retrieve
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            :class:`Event <pyticketswitch.event.Event>`, :class:`EventMeta <pyticketswitch.event.EventMeta>`:
            the target event and meta information about the event.

            will return :obj:`None` if the event does not exist.

        """
        events, meta = self.get_events([event_id], **kwargs)
        return events.get(event_id), meta

    def get_months(
        self,
        event_id: str,
        number_of_seats: int | None = None,
        using_seat_selection: bool | None = None,
        add_unavailable_performances: bool | None = None,
        perf_sort_order: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> list[Month]:
        """Returns a summary of availability accross months.

        Wraps `/f13/months.v1`_

        Args:
            event_id (str): ID of the event to retrieve
            number_of_seats (int): only include months with performances that
                have this many seats available. Needs **using_seat_selection**.
                Defaults to :obj:`None`.
            using_seat_selection (bool): whether the customer will choose their
                own seats, which changes how **number_of_seats** is checked.
                Required when **number_of_seats** is given.
            add_unavailable_performances (bool): when :obj:`True` include
                performances that are not currently available. Defaults to
                :obj:`None`.
            perf_sort_order (str): ``localtime_desc`` to sort latest first.
                Defaults to :obj:`None`, which sorts earliest first.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            list: :class:`Months <pyticketswitch.month.Month>` ordered chronologically

        Raises:
            InvalidParametersError: when **number_of_seats** is given without
                **using_seat_selection**.
            InvalidResponse: when the response is in an unexpected format

        .. _`/f13/months.v1`: http://docs.ingresso.co.uk/#months

        """
        params = self._performance_list_params(
            event_id,
            number_of_seats=number_of_seats,
            using_seat_selection=using_seat_selection,
            add_unavailable_performances=add_unavailable_performances,
            perf_sort_order=perf_sort_order,
            departure_date=departure_date,
            duration=duration,
        )

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("months.v1", params)

        if "results" not in response:
            raise exceptions.InvalidResponseError("got no results key in json response")

        result = response.get("results", {})
        raw_months = result.get("month", [])

        return [Month.from_api_data(data) for data in raw_months]

    def get_times(
        self,
        event_id: str,
        start_date: datetime.date | None = None,
        end_date: datetime.date | None = None,
        number_of_seats: int | None = None,
        using_seat_selection: bool | None = None,
        add_unavailable_performances: bool | None = None,
        perf_sort_order: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> list[PerformanceTime]:
        """Returns the distinct times of day an event has performances at.

        Wraps ``/f13/times.v1``

        Like :meth:`get_months` this is a summary of the performance list,
        and it is not paged.

        Args:
            event_id (str): ID of the event.
            start_date (datetime.date): only include performances after this
                date. Defaults to :obj:`None`.
            end_date (datetime.date): only include performances before this
                date. Defaults to :obj:`None`.
            number_of_seats (int): only include performances that have this
                many seats available. Needs **using_seat_selection**.
                Defaults to :obj:`None`.
            using_seat_selection (bool): whether the customer will choose their
                own seats, which changes how **number_of_seats** is checked.
                Required when **number_of_seats** is given.
            add_unavailable_performances (bool): when :obj:`True` include
                performances that are not currently available. Defaults to
                :obj:`None`.
            perf_sort_order (str): ``localtime_desc`` to sort latest first.
                Defaults to :obj:`None`, which sorts earliest first.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            list: :class:`PerformanceTimes
            <pyticketswitch.performance_time.PerformanceTime>`.

        Raises:
            InvalidParametersError: when **number_of_seats** is given without
                **using_seat_selection**.
            InvalidResponse: when the response is in an unexpected format

        """
        params = self._performance_list_params(
            event_id,
            number_of_seats=number_of_seats,
            using_seat_selection=using_seat_selection,
            add_unavailable_performances=add_unavailable_performances,
            perf_sort_order=perf_sort_order,
            departure_date=departure_date,
            duration=duration,
        )

        if start_date or end_date:
            params.update(date_range=utils.date_range_str(start_date, end_date))

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("times.v1", params)

        if "results" not in response:
            raise exceptions.InvalidResponseError("got no results key in json response")

        result = response.get("results", {})
        raw_times = result.get("time", [])

        return [PerformanceTime.from_api_data(data) for data in raw_times]

    def list_performances(
        self,
        event_id: str,
        start_date: datetime.date | None = None,
        end_date: datetime.date | None = None,
        page_length: int = 0,
        page: int = 0,
        number_of_seats: int | None = None,
        using_seat_selection: bool | None = None,
        add_unavailable_performances: bool | None = None,
        perf_sort_order: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        add_layout_flags: bool | None = None,
        **kwargs: Any,
    ) -> tuple[list[Performance], PerformanceMeta]:
        """List performances for a specified event

        Wraps `/f13/performances.v1`_

        Args:
            event_id (str): identifier for the event.
            start_date (datetime.date):
                list performances only if they occur after this date.
            end_date (datetime.date):
                list performances only if they occur before this date.
            page (int): the page of a paginated response.
            page_length (int): how many performances are
                returned per page.
            number_of_seats (int): only list performances that have this many
                seats available. Needs **using_seat_selection**. Defaults to
                :obj:`None`.
            using_seat_selection (bool): whether the customer will choose their
                own seats, which changes how **number_of_seats** is checked.
                Required when **number_of_seats** is given.
            add_unavailable_performances (bool): when :obj:`True` include
                performances that are not currently available. Defaults to
                :obj:`None`.
            perf_sort_order (str): ``localtime_desc`` to sort latest first.
                Defaults to :obj:`None`, which sorts earliest first.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            add_layout_flags (bool): when :obj:`True` the results say whether
                all the performances have a seating layout (see
                :meth:`get_layout`). Defaults to :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            list, :class:`PerformanceMeta <pyticketswitch.performance.PerformanceMeta>`:
            A list of
            :class:`Performances <pyticketswitch.performance.Performance>`
            for the given event and meta information about the performances.

        Raises:
            InvalidParametersError: when **number_of_seats** is given without
                **using_seat_selection**.
            InvalidResponse: when the response is in an unexpected format

        .. _`/f13/performances.v1`: http://docs.ingresso.co.uk/#performances-list
        """
        params = self._performance_list_params(
            event_id,
            number_of_seats=number_of_seats,
            using_seat_selection=using_seat_selection,
            add_unavailable_performances=add_unavailable_performances,
            perf_sort_order=perf_sort_order,
            departure_date=departure_date,
            duration=duration,
        )

        if add_layout_flags is not None:
            params.update(add_layout_flags=add_layout_flags)

        if page > 0:
            params.update(page_no=page)

        if page_length > 0:
            params.update(page_len=page_length)

        if start_date or end_date:
            params.update(date_range=utils.date_range_str(start_date, end_date))

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("performances.v1", params)

        if "results" not in response:
            raise exceptions.InvalidResponseError("got no results key in json response")

        result = response.get("results", {})

        raw_performances = result.get("performance", [])
        performances = [Performance.from_api_data(data) for data in raw_performances]

        meta = PerformanceMeta.from_api_data(response)

        return performances, meta

    def get_performances(
        self, performance_ids: list[str], **kwargs: Any
    ) -> tuple[dict[str, Performance], PerformanceMeta]:
        """Get performances with the given ID's

        Wraps `/f13/performances_by_id.v1`_

        Args:
            performance_ids (list): list of performance IDs to fetch.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            dict, :class:`PerformanceMeta <pyticketswitch.performance.PerformanceMeta>`:
            :class:`Performances <pyticketswitch.performance.Performance>`
            indexed by performance ID and meta information about the
            performances.

        Raises:
            InvalidResponse: when the response is in an unexpected format.

        .. _`/f13/performances_by_id.v1`: http://docs.ingresso.co.uk/#performances-by-id

        """

        params: dict[str, Any] = {
            "perf_id_list": ",".join(performance_ids),
        }

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("performances_by_id.v1", params)

        if "performances_by_id" not in response:
            raise exceptions.InvalidResponseError(
                "got no performances_by_id key in json response"
            )

        raw_performances = response.get("performances_by_id", {})
        performances = {
            performance_id: Performance.from_api_data(data)
            for performance_id, data in raw_performances.items()
        }

        meta = PerformanceMeta.from_api_data(response)

        return performances, meta

    def get_performance(
        self, performance_id: str, **kwargs: Any
    ) -> tuple[Performance | None, PerformanceMeta]:
        """Get a specific performance by id

        Helper method to avoid having to do something like this lots of times::

            >>> client.get_performances(['6IF-B1H'])['6IF-B1H']
            <Performance 6IF-B1H: 2017-06-02T19:30:00+01:00>

        Instead this interface is much less stuttery::

            >>> client.get_performance('6IF-B1H')
            <Performance 6IF-B1H: 2017-06-02T19:30:00+01:00>

        Args:
            performance_id (str): ID of the performance to retrieve
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            :class:`Performance <pyticketswitch.event.Event>`, :class:`PerformanceMeta <pyticketswitch.performance.PerformanceMeta>`:
            the target Performance and meta information about the performance.

            will return :obj:`None` if the performance does not exist.

        """
        performances, meta = self.get_performances([performance_id], **kwargs)
        return performances.get(performance_id), meta

    def get_availability(
        self,
        performance_id: str,
        number_of_seats: int | None = None,
        discounts: bool = False,
        example_seats: bool = False,
        seat_blocks: bool = False,
        user_commission: bool = False,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> tuple[list[TicketType], AvailabilityMeta]:
        """Fetch available tickets and prices for a given performance

        Wraps `/f13/availability.v1`_

        Args:
            performance_id (string): identifier of the target performance.
            number_of_seats (int): number of seats that we after,
                Defaults to :obj:`None`.
            discounts (bool): request all discount options for all
                price bands in response. Defaults to :obj:`False`.

            example_seats (bool): request example seats for seated
                events. Defaults to :obj:`False`.
            seat_blocks (bool): request seating information if
                available. Defaults to :obj:`False`.
            user_commission (bool): request user commission for each
                price band/discount. Defaults to :obj:`False`
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts. Defaults to :obj:`None`.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        .. note:: setting **discounts** or the **user_commission** arguments to
                  :obj:`True` will increase the response time of your request.

        Returns:
           list, :class:`AvailabilityMeta <pyticketswitch.availability.AvailabilityMeta>`:
           a list of :class:`TicketTypes <pyticketswitch.ticket_type.TicketType>`
           and and meta data about the response.

        Raises:
            BackendBrokenError: when the backend system is responding but
                may be under heavy load
            BackendDownError: when the backend system is not responding
            BackendThrottleError: when your call got throttled and timed out
                while waiting for a response.
            InvalidResponse: when the response is in an unexpected format.

        .. _`/f13/availability.v1`: http://docs.ingresso.co.uk/#availability
        """
        return self._get_availability(
            "availability.v1",
            performance_id,
            number_of_seats=number_of_seats,
            discounts=discounts,
            example_seats=example_seats,
            seat_blocks=seat_blocks,
            user_commission=user_commission,
            promo_code=promo_code,
            departure_date=departure_date,
            duration=duration,
            **kwargs,
        )

    def get_offline_availability(
        self,
        performance_id: str,
        number_of_seats: int | None = None,
        discounts: bool = False,
        example_seats: bool = False,
        seat_blocks: bool = False,
        user_commission: bool = False,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> tuple[list[TicketType], AvailabilityMeta]:
        """Fetch cached tickets and prices for a given performance

        Wraps ``/f13/offline_availability.v1``

        This takes the same arguments and returns the same objects as
        :meth:`get_availability`, but the data comes from Ingresso's cache
        of availability instead of a live call to the backend system. It is
        faster, but may be out of date, so use :meth:`get_availability` before
        reserving.

        Args:
            performance_id (string): identifier of the target performance.
            number_of_seats (int): number of seats that we after,
                Defaults to :obj:`None`.
            discounts (bool): request all discount options for all
                price bands in response. Defaults to :obj:`False`.
            example_seats (bool): request example seats for seated
                events. Defaults to :obj:`False`.
            seat_blocks (bool): request seating information if
                available. Defaults to :obj:`False`.
            user_commission (bool): request user commission for each
                price band/discount. Defaults to :obj:`False`
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts. Defaults to :obj:`None`.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
           list, :class:`AvailabilityMeta <pyticketswitch.availability.AvailabilityMeta>`:
           a list of :class:`TicketTypes <pyticketswitch.ticket_type.TicketType>`
           and and meta data about the response.

        Raises:
            InvalidResponse: when the response is in an unexpected format.

        """
        return self._get_availability(
            "offline_availability.v1",
            performance_id,
            number_of_seats=number_of_seats,
            discounts=discounts,
            example_seats=example_seats,
            seat_blocks=seat_blocks,
            user_commission=user_commission,
            promo_code=promo_code,
            departure_date=departure_date,
            duration=duration,
            **kwargs,
        )

    def _get_availability(
        self,
        endpoint: str,
        performance_id: str,
        number_of_seats: int | None = None,
        discounts: bool = False,
        example_seats: bool = False,
        seat_blocks: bool = False,
        user_commission: bool = False,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> tuple[list[TicketType], AvailabilityMeta]:
        """Handle the calls to the live and the offline availability."""
        params: dict[str, Any] = {"perf_id": performance_id}

        if number_of_seats:
            params.update(no_of_seats=number_of_seats)

        if discounts:
            params.update(add_discounts=True)

        if example_seats:
            params.update(add_example_seats=True)

        if seat_blocks:
            params.update(add_seat_blocks=True)

        if user_commission:
            params.update(req_predicted_commission=True)

        if promo_code is not None:
            params.update(promo_code=promo_code)

        params.update(self._departure_params(departure_date, duration))

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request(endpoint, params)

        if "availability" not in response:
            raise exceptions.InvalidResponseError(
                "got no availability key in json response"
            )

        meta = AvailabilityMeta.from_api_data(response)

        raw_availability = response.get("availability", {})

        availability = [
            TicketType.from_api_data(data)
            for data in raw_availability.get("ticket_type", [])
        ]

        return availability, meta

    def get_send_methods(
        self,
        performance_id: str,
        departure_date: datetime.date | str | None = None,
        **kwargs: Any,
    ) -> tuple[list[SendMethod], CurrencyMeta]:
        """Fetch available delivery methods for a given performance

        Wraps `/f13/send_methods.v1`_

        Args:
            performance_id (string): identifier of the target performance.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
           list, :class:`CurrencyMeta <pyticketswitch.currency.CurrencyMeta>`:
           a list of :class:`SendMethods <pyticketswitch.send_method.SendMethod>`
           and information about the currencies of the prices in the response

        Raises:
            InvalidResponse: when the response is in an unexpected format.

        .. _`/f13/send_methods.v1`: http://docs.ingresso.co.uk/#send-methods
        """
        params: dict[str, Any] = {"perf_id": performance_id}
        params.update(self._departure_params(departure_date))
        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("send_methods.v1", params)

        if "send_methods" not in response:
            raise exceptions.InvalidResponseError(
                "got no send_methods key in json response"
            )

        raw_send_methods = response.get("send_methods", {})

        send_methods = [
            SendMethod.from_api_data(data)
            for data in raw_send_methods.get("send_method", [])
        ]

        meta = CurrencyMeta.from_api_data(response)

        return send_methods, meta

    def get_layout(self, performance_id: str) -> dict[str, Any]:
        """Fetch the seating layout of a performance

        Wraps ``/f13/layout.v1``

        The layout comes from Ingresso's seating plan service and is returned
        as it is. Use ``add_layout_flags=True`` on :meth:`list_events`,
        :meth:`get_events` or :meth:`list_performances` to find out which
        events have a layout.

        Args:
            performance_id (str): identifier of the target performance.

        Returns:
            dict: the seating layout. It is empty when the performance has no
            layout, or is not visible to the user.

        Raises:
            InvalidResponseError: when the response is in an unexpected format

        """
        response = self.make_request("layout.v1", {"perf_id": performance_id})

        if "layout" not in response:
            raise exceptions.InvalidResponseError("got no layout key in json response")

        return response["layout"]

    def get_discounts(
        self,
        performance_id: str,
        ticket_type_code: str,
        price_band_code: str,
        user_commission: bool = False,
        number_of_seats: int | None = None,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> tuple[list[Discount], CurrencyMeta]:
        """Fetch available discounts for a ticket_type/price band combination

        Wraps `/f13/discounts.v1`_

        Args:
            performance_id (string): identifier of the target performance.
            ticket_type_code (string): code for the target ticket type.
            price_band_code (string): code for the target price band.
            user_commission (bool): if True then return the user_commission,
                otherwise do not return the user_commission. Defaults to False.
            number_of_seats (int): number of seats that we are after.
                Defaults to :obj:`None`.
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts. Defaults to :obj:`None`.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
           list, :class:`CurrencyMeta <pyticketswitch.currency.CurrencyMeta>`:
           a list of :class:`Discounts <pyticketswitch.discount.Discount>`
           and information about the currencies of the prices in the response.

        Raises:
            InvalidResponse: when the response is in an unexpected format.

        .. _`/f13/discounts.v1`: http://docs.ingresso.co.uk/#discounts
        """
        return self._get_discounts(
            "discounts.v1",
            performance_id,
            ticket_type_code,
            price_band_code,
            user_commission=user_commission,
            number_of_seats=number_of_seats,
            promo_code=promo_code,
            departure_date=departure_date,
            duration=duration,
            **kwargs,
        )

    def get_offline_discounts(
        self,
        performance_id: str,
        ticket_type_code: str,
        price_band_code: str,
        user_commission: bool = False,
        number_of_seats: int | None = None,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> tuple[list[Discount], CurrencyMeta]:
        """Fetch cached discounts for a ticket_type/price band combination

        Wraps ``/f13/offline_discounts.v1``

        This takes the same arguments and returns the same objects as
        :meth:`get_discounts`, but the data comes from Ingresso's cache of
        availability instead of a live call to the backend system. It is
        faster, but may be out of date.

        Args:
            performance_id (string): identifier of the target performance.
            ticket_type_code (string): code for the target ticket type.
            price_band_code (string): code for the target price band.
            user_commission (bool): if True then return the user_commission,
                otherwise do not return the user_commission. Defaults to False.
            number_of_seats (int): number of seats that we are after.
                Defaults to :obj:`None`.
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts. Defaults to :obj:`None`.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
           list, :class:`CurrencyMeta <pyticketswitch.currency.CurrencyMeta>`:
           a list of :class:`Discounts <pyticketswitch.discount.Discount>`
           and information about the currencies of the prices in the response.

        Raises:
            InvalidResponse: when the response is in an unexpected format.

        """
        return self._get_discounts(
            "offline_discounts.v1",
            performance_id,
            ticket_type_code,
            price_band_code,
            user_commission=user_commission,
            number_of_seats=number_of_seats,
            promo_code=promo_code,
            departure_date=departure_date,
            duration=duration,
            **kwargs,
        )

    def _get_discounts(
        self,
        endpoint: str,
        performance_id: str,
        ticket_type_code: str,
        price_band_code: str,
        user_commission: bool = False,
        number_of_seats: int | None = None,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> tuple[list[Discount], CurrencyMeta]:
        """Handle the calls to the live and the offline discounts."""
        params: dict[str, Any] = {
            "perf_id": performance_id,
            "ticket_type_code": ticket_type_code,
            "price_band_code": price_band_code,
            "req_predicted_commission": user_commission,
        }

        if number_of_seats:
            params.update(no_of_seats=number_of_seats)

        if promo_code is not None:
            params.update(promo_code=promo_code)

        params.update(self._departure_params(departure_date, duration))

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request(endpoint, params)

        if "discounts" not in response:
            raise exceptions.InvalidResponseError(
                "got no discounts key in json response"
            )

        raw_discounts = response.get("discounts", {})

        discounts = [
            Discount.from_api_data(data) for data in raw_discounts.get("discount", [])
        ]

        meta = CurrencyMeta.from_api_data(response)

        return discounts, meta

    def _trolley_params(
        self,
        token: str | None = None,
        number_of_seats: int | None = None,
        discounts: list[str] | None = None,
        seats: list[str] | None = None,
        send_codes: dict[str, str] | None = None,
        ticket_type_code: str | None = None,
        performance_id: str | None = None,
        price_band_code: str | None = None,
        item_numbers_to_remove: list[int] | None = None,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Handle arguments common to the
        :meth:`Client.get_trolley <pyticketswitch.client.Client.get_trolley>`
        and the
        :meth:`Client.make_reservation <pyticketswitch.client.Client.make_reservation>`
        methods.

        These two methods accept identical arguments and these resolve
        to identical parameters.

        Args:
            token (string): trolley token from a previous trolley
                call.
            number_of_seats (int): number of seats to add to the
                trolley.
            discounts (list): list containing discount codes for each
                requested seat.
            seats (list): list of seat IDs.
            send_codes (dict): send codes indexed on backend source
                code.
            ticket_type_code: (string): code of ticket type to add to
                the trolley.
            performance_id: (string): id of the performance to add to
                the trolley.
            price_band_code: (string): code of price band to add to
                the trolley
            item_numbers_to_remove: (list): list of item numbers to
                remove from trolley.
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours).
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights).
            **kwargs: arbitary additional raw keyword arguments to add the
                parameters.

        Raises:
            InvalidParametersError: when there is an issue with the provided
                parameters.

        """

        params: dict[str, Any] = {}

        if token:
            params.update(trolley_token=token)

        if performance_id:
            params.update(perf_id=performance_id)

        # TODO: check if 0 is a legit number to be passing in here.
        # for the moment I'm assuming that it isn't
        if number_of_seats:
            params.update(no_of_seats=number_of_seats)

        if ticket_type_code:
            params.update(ticket_type_code=ticket_type_code)

        if price_band_code:
            params.update(price_band_code=price_band_code)

        if item_numbers_to_remove and not token:
            raise exceptions.InvalidParametersError(
                "got item_numbers_to_remove but no token specified"
            )
        if item_numbers_to_remove:
            params.update(
                remove_items_list=",".join(
                    [str(item) for item in item_numbers_to_remove]
                )
            )

        if seats:
            params.update({f"seat{i}": seat for i, seat in enumerate(seats)})

        if discounts:
            params.update(
                {f"disc{i}": discount for i, discount in enumerate(discounts)}
            )

        if send_codes and not isinstance(send_codes, dict):
            raise exceptions.InvalidParametersError(
                "send_codes should be a dictionary"
                "in the format of `{source_code: send_code}`"
            )

        if send_codes:
            params.update(
                {
                    f"{source_code}_send_code": send_code
                    for source_code, send_code in send_codes.items()
                }
            )

        if promo_code is not None:
            params.update(promo_code=promo_code)

        params.update(self._departure_params(departure_date, duration))

        self.add_optional_kwargs(params, **kwargs)

        return params

    def get_trolley(
        self,
        token: str | None = None,
        number_of_seats: int | None = None,
        discounts: list[str] | None = None,
        seats: list[str] | None = None,
        send_codes: dict[str, str] | None = None,
        ticket_type_code: str | None = None,
        performance_id: str | None = None,
        price_band_code: str | None = None,
        item_numbers_to_remove: list[int] | None = None,
        raise_on_unavailable_order: bool = False,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> tuple[Trolley, CurrencyMeta]:
        """Retrieve the contents of a trolley from the API.

        Wraps `/f13/trolley.v1`_

        Args:
            token (string): trolley token from a previous trolley
                call.
            number_of_seats (int): number of seats to add to the
                trolley.
            discounts (list): list containing discount codes for each
                requested seat.
            seats (list): list of seat IDs.
            send_codes (dict): send codes indexed on backend source
                code.
            ticket_type_code (string): code of ticket type to add to
                the trolley.
            performance_id (string): id of the performance to add to
                the trolley.
            price_band_code (string): code of price band to add to
                the trolley.
            item_numbers_to_remove (list): list of item numbers to
                remove from trolley.
            raise_on_unavailable_order (bool): When set to ``True`` this method
                will raise an exception when the API was not able to add an
                order to the trolley as it was unavailable.
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts. Defaults to :obj:`None`.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            **kwargs: arbitary additional raw keyword arguments to add the
                parameters.

        Returns:
            :class:`Trolley <pyticketswitch.trolley.Trolley>`, :class:`CurrencyMeta <pyticketswitch.currency.CurrencyMeta>`:
            the contents of the trolley and meta data associated with the
            trolley.

        Raises:
            InvalidParametersError: when there is an issue with the provided
                parameters.
            OrderUnavailableError: when ``raise_on_unavailable_order`` is set
                to ``True`` and the requested addition to a trolley was
                unavailable.

        .. _`/f13/trolley.v1`: http://docs.ingresso.co.uk/#trolley

        """

        params = self._trolley_params(
            token=token,
            number_of_seats=number_of_seats,
            discounts=discounts,
            seats=seats,
            send_codes=send_codes,
            ticket_type_code=ticket_type_code,
            performance_id=performance_id,
            price_band_code=price_band_code,
            item_numbers_to_remove=item_numbers_to_remove,
            promo_code=promo_code,
            departure_date=departure_date,
            duration=duration,
            **kwargs,
        )

        response = self.make_request("trolley.v1", params)

        trolley = Trolley.from_api_data(response)
        meta = CurrencyMeta.from_api_data(response)

        if (
            raise_on_unavailable_order
            and trolley
            and trolley.input_contained_unavailable_order
        ):
            raise exceptions.OrderUnavailableError("inputs contained unavailable order")

        return trolley, meta

    def get_upsells(
        self,
        token: str | None = None,
        number_of_seats: int | None = None,
        discounts: list[str] | None = None,
        seats: list[str] | None = None,
        send_codes: dict[str, str] | None = None,
        ticket_type_code: str | None = None,
        performance_id: str | None = None,
        price_band_code: str | None = None,
        item_numbers_to_remove: list[int] | None = None,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        add_layout_flags: bool | None = None,
        **kwargs: Any,
    ) -> tuple[list[Event], EventMeta]:
        """Retrieve a list of upsell events related to a trolley from the API.

        Upsell events are related to a main event but can be purchased
        separately. This call accepts a trolley token or any combination of
        parameters to create a valid trolley, but does not alter any existing
        trolley (it is idempotent).

        Wraps `/f13/upsells.v1`_

        Args:
            token (string): trolley token from a previous trolley
                call.
            number_of_seats (int): trolley with number of seats added.
            discounts (list): list containing discount codes for each
                requested seat.
            seats (list): trolley with added list of seat IDs.
            send_codes (dict): send codes indexed on backend source
                code.
            ticket_type_code: (string): trolley with tickets of
                ticket type added.
            performance_id: (string): trolley with tickets from the
                specified performance added.
            price_band_code: (string): trolley with tickets from a
                specified price band added.
            item_numbers_to_remove: (list): trolley with a list of
                item numbers removed.
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours).
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights).
            add_layout_flags (bool): when :obj:`True` each event says whether
                it has a seating layout (see :meth:`get_layout`).
            **kwargs: arbitary additional raw keyword arguments to add the
                parameters.

        Returns:
            list, :class:`EventMeta <pyticketswitch.event.EventMeta>`:
            a list of :class:`Events <pyticketswitch.event.Event>` of related upsell
            events

        Raises:
            InvalidParametersError: when there is an issue with the provided
                parameters.
            InvalidResponse: when the response is in an unexpected format.

        .. _`/f13/upsells.v1`: http://docs.ingresso.co.uk/#related-events
        """

        params = self._trolley_params(
            token=token,
            number_of_seats=number_of_seats,
            discounts=discounts,
            seats=seats,
            send_codes=send_codes,
            ticket_type_code=ticket_type_code,
            performance_id=performance_id,
            price_band_code=price_band_code,
            item_numbers_to_remove=item_numbers_to_remove,
            promo_code=promo_code,
            departure_date=departure_date,
            duration=duration,
            **kwargs,
        )

        if add_layout_flags is not None:
            params.update(add_layout_flags=add_layout_flags)

        response = self.make_request("upsells.v1", params)

        if "results" not in response:
            raise exceptions.InvalidResponseError("got no results key in JSON response")

        results = response.get("results", {})

        raw_upsell_events = results.get("event", [])
        upsell_events = [Event.from_api_data(data) for data in raw_upsell_events]

        upsell_meta = EventMeta.from_api_data(response)

        return (upsell_events, upsell_meta)

    def get_addons(
        self,
        token: str | None = None,
        number_of_seats: int | None = None,
        discounts: list[str] | None = None,
        seats: list[str] | None = None,
        send_codes: dict[str, str] | None = None,
        ticket_type_code: str | None = None,
        performance_id: str | None = None,
        price_band_code: str | None = None,
        item_numbers_to_remove: list[int] | None = None,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        add_layout_flags: bool | None = None,
        **kwargs: Any,
    ) -> tuple[list[Event], EventMeta]:
        """Retrieve a list of add-on events from the API.

        Wraps `/f13/add_ons.v1`_

        Args:
            token (string): trolley token from a previous trolley
                call.
            number_of_seats (int): trolley with number of seats added.
            discounts (list): list containing discount codes for each
                requested seat.
            seats (list): trolley with added list of seat IDs.
            send_codes (dict): send codes indexed on backend source
                code.
            ticket_type_code: (string): trolley with tickets of
                ticket type added.
            performance_id: (string): trolley with tickets from the
                specified performance added.
            price_band_code: (string): trolley with tickets from a
                specified price band added.
            item_numbers_to_remove: (list): trolley with a list of
                item numbers removed.
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours).
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights).
            add_layout_flags (bool): when :obj:`True` each event says whether
                it has a seating layout (see :meth:`get_layout`).
            **kwargs: arbitrary additional raw keyword arguments to add to the
                parameters.

        Returns:
            list, :class:`EventMeta <pyticketswitch.event.EventMeta>`:
            a list of :class:`Events <pyticketswitch.event.Event>` of add-on events

        Raises:
            InvalidParametersError: when there is an issue with the provided
                parameters.
            InvalidResponse: when the response is in an unexpected format.

        .. _`/f13/add_ons.v1`: http://docs.ingresso.co.uk/#add-ons
        """

        params = self._trolley_params(
            token=token,
            number_of_seats=number_of_seats,
            discounts=discounts,
            seats=seats,
            send_codes=send_codes,
            ticket_type_code=ticket_type_code,
            performance_id=performance_id,
            price_band_code=price_band_code,
            item_numbers_to_remove=item_numbers_to_remove,
            promo_code=promo_code,
            departure_date=departure_date,
            duration=duration,
            **kwargs,
        )

        if add_layout_flags is not None:
            params.update(add_layout_flags=add_layout_flags)

        response = self.make_request("add_ons.v1", params)

        if "results" not in response:
            raise exceptions.InvalidResponseError("got no results key in json response")

        add_on_results = response.get("results", {})

        raw_add_on_events = add_on_results.get("event", [])
        add_on_events = [Event.from_api_data(data) for data in raw_add_on_events]

        add_on_meta = EventMeta.from_api_data(response)

        return (add_on_events, add_on_meta)

    def make_reservation(
        self,
        token: str | None = None,
        number_of_seats: int | None = None,
        discounts: list[str] | None = None,
        seats: list[str] | None = None,
        send_codes: dict[str, str] | None = None,
        ticket_type_code: str | None = None,
        performance_id: str | None = None,
        price_band_code: str | None = None,
        item_numbers_to_remove: list[int] | None = None,
        raise_on_unavailable_order: bool = False,
        promo_code: str | None = None,
        departure_date: datetime.date | str | None = None,
        duration: int | None = None,
        **kwargs: Any,
    ) -> tuple[Reservation, CurrencyMeta]:
        """Attempt to reserve all the items in the given trolley

        Wraps `/f13/reserve.v1`_

        This method will take all the same arguments as
        :func:`get_trolley <pyticketswitch.client.Client.get_trolley>`. You can
        either build a trolley via the
        :func:`get_trolley <pyticketswitch.client.Client.get_trolley>` method
        and pass the returned trolley token into the reservation call, or
        alternatively you can provide the trolley parameters directly to this
        method.

        .. note:: If you are interested in bundling multiple orders into a
                  single purchase then see the :ref:`Bundling <bundling>`
                  documentation for more details.

        Args:
            token (string): trolley token from a previous trolley
                call.
            number_of_seats (int): number of seats to add to the
                trolley.
            discounts (list): list containing discount codes for each
                requested seat.
            seats (list): list of seat id's.
            send_codes (dict): send codes indexed on backend source
                code.
            ticket_type_code: (string): code of ticket type to add to
                the trolley.
            performance_id: (string): id of the performance to add to
                the trolley.
            price_band_code: (string): code of price band to add to
                the trolley
            item_numbers_to_remove: (list): list of item numbers to
                remove from trolley.
            raise_on_unavailable_order (bool): When set to ``True`` this method
                will raise an exception when the API was not able to add an
                order to the trolley as it was unavailable.
            promo_code (str): a marketing promotion code, which can unlock
                extra discounts. Defaults to :obj:`None`.
            departure_date (datetime.date): the departure date, for events
                that need one (such as tours). Defaults to :obj:`None`.
            duration (int): the duration, for events that have one (such as
                hotels, where it is the number of nights). Defaults to
                :obj:`None`.
            **kwargs: arbitary additional raw keyword arguments to add the
                parameters.

        Returns:
            :class:`Reservation <pyticketswitch.reservation.Reservation>`, :class:`CurrencyMeta <pyticketswitch.currency.CurrencyMeta>`:
            Information about the reservation and meta data asscociated with
            the reservation.

        Raises:
            InvalidParametersError: when there is an issue with the provided
                parameters.
            OrderUnavailableError: when ``raise_on_unavailable_order`` is set
                to ``True`` and the requested addition to a trolley was
                unavailable.

        .. _`/f13/reserve.v1`: http://docs.ingresso.co.uk/#reserve

        """

        params = self._trolley_params(
            token=token,
            number_of_seats=number_of_seats,
            discounts=discounts,
            seats=seats,
            send_codes=send_codes,
            ticket_type_code=ticket_type_code,
            performance_id=performance_id,
            price_band_code=price_band_code,
            item_numbers_to_remove=item_numbers_to_remove,
            promo_code=promo_code,
            departure_date=departure_date,
            duration=duration,
            **kwargs,
        )

        response = self.make_request("reserve.v1", params, method=POST)

        return self.process_reservation_response(response, raise_on_unavailable_order)

    def release_reservation(self, transaction_uuid: str, **kwargs: Any) -> bool:
        """Release an existing reservation.

        Wraps `/f13/release.v1`_

        Args:
            transaction_uuid (str): the identifier of the reservaiton.
            **kwargs: arbitary additional raw keyword arguments to add the
                parameters.

        Returns:
            bool: :obj:`True` if the reservation was successfully released
            otherwise :obj:`False`.

        .. _`/f13/release.v1`: http://docs.ingresso.co.uk/#release

        """

        params: dict[str, Any] = {"transaction_uuid": transaction_uuid}
        kwargs.update(params)
        response = self.make_request("release.v1", kwargs, method=POST)

        return response.get("released_ok", False)

    def get_reservation(
        self,
        transaction_uuid: str,
        raise_on_unavailable_order: bool = False,
        **kwargs: Any,
    ) -> tuple[Reservation, CurrencyMeta]:
        """
        This method retrieves a previously made reservation response, verbatim.
        It is faster than the `get_status` method as it is not getting the
        status of the reservation, it is simply retrieving the previously sent
        reservation response, verbatim. Reservation responses are held for 24
        hours, this exceeds the length of time that reservations are valid for.
        Do not interpret this response as meaning that a reservation is still
        being held as it is simply a copy of the original reservation response.

        Wraps `/f13/reserve_page_archive.v1`_

        Args:
            transaction_uuid (string): transaction UUID from a previous
                reservation call.
            raise_on_unavailable_order (bool): When set to ``True`` this method
                will raise an exception when the API was not able to add an
                order to the trolley as it was unavailable.
            **kwargs: arbitary additional raw keyword arguments to add the
                parameters. These will be ignored.

        Returns:
            :class:`Reservation <pyticketswitch.reservation.Reservation>`, :class:`CurrencyMeta <pyticketswitch.currency.CurrencyMeta>`:
            Information about the reservation and meta data asscociated with
            the reservation.

        Raises:
            InvalidParametersError: when there is an issue with the provided
                parameters.
            OrderUnavailableError: when ``raise_on_unavailable_order`` is set
                to ``True`` and the requested addition to a trolley was
                unavailable.

        .. _`/f13/reserve_page_archive.v1`:
            http://docs.ingresso.co.uk/#reserve_page_archive

        """
        params: dict[str, Any] = {"transaction_uuid": transaction_uuid}
        response = self.make_request("reserve_page_archive.v1", params, method=GET)

        return self.process_reservation_response(response, raise_on_unavailable_order)

    def get_status(
        self,
        transaction_uuid: str | None = None,
        transaction_id: str | None = None,
        customer: bool = False,
        external_sale_page: bool = False,
        add_user_details: bool | None = None,
        **kwargs: Any,
    ) -> tuple[Status, CurrencyMeta]:
        """Get the status of reservation, purchase or transaction.

        .. note:: The **transaction_id** field is for backwards compatability
            with the old XML API. You can use either **transaction_id** or
            **transaction_uuid**, however please use the **transaction_uuid** as
            **transaction_id** will be deprecated shortly.

        Wraps `/f13/status.v1`_

        Args:
            transaction_uuid (str): identifier for the transaction.
            transaction_id (str): identifier for the old transaction ids.
                Note: one of these two must be set.
            customer (bool): include customer information if
                available. Defaults to :obj:`False`.
            external_sale_page (bool): include the saved html of the
                sale/confirmation page if you asked us to save it for you.
                Defaults to :obj:`None`
            add_user_details (bool): include details of the user that made
                the purchase. Defaults to :obj:`None`.
            **kwargs: arbitary keyword parameters to pass directly to the API.

        Returns:
            :class:`Status <pyticketswitch.status.Status>`, :class:`CurrencyMeta <pyticketswitch.currency.CurrencyMeta>`:
            the current status of the transaction and acompanying meta
            information.

        .. _`/f13/status.v1`: http://docs.ingresso.co.uk/#status

        """
        params: dict[str, Any] = {}

        if customer:
            params.update(add_customer=True)

        if external_sale_page:
            params.update(add_external_sale_page=True)

        if add_user_details is not None:
            params.update(add_user_details=add_user_details)

        self.add_optional_kwargs(params, **kwargs)

        if transaction_id:
            params.update(transaction_id=transaction_id)
            response = self.make_request("trans_id_status.v1", params)
        else:
            params.update(transaction_uuid=transaction_uuid)
            response = self.make_request("status.v1", params)

        status = Status.from_api_data(response)
        meta = CurrencyMeta.from_api_data(response)

        return status, meta

    def list_orders_sold(
        self,
        earliest_purchase_time: datetime.datetime | None = None,
        latest_purchase_time: datetime.datetime | None = None,
        event_id_list: list[str] | None = None,
        perf_id_list: list[str] | None = None,
        backend_system: str | None = None,
        supply_user: str | None = None,
        trans_id: str | None = None,
        transaction_uuid: str | None = None,
        include_purchased: bool | None = None,
        include_failed: bool | None = None,
        exclude_refunds: bool | None = None,
        add_customer: bool | None = None,
        add_user_details: bool | None = None,
        add_self_print_voucher_urls: bool | None = None,
        page: int = 0,
        page_length: int = 0,
    ) -> list[SoldOrder]:
        """List the orders sold through the calling user

        This is the seller's view: the orders the calling user purchased,
        whoever supplied them. Use :meth:`list_orders_supplied` for the orders
        other users purchased from the calling user's inventory.

        Wraps ``orders_sold.v1``

        Args:
            earliest_purchase_time (datetime.datetime): only return orders
                purchased on or after this time. Defaults to :obj:`None`.
            latest_purchase_time (datetime.datetime): only return orders
                purchased on or before this time. Defaults to :obj:`None`.
            event_id_list (list): restrict the results to these event IDs.
                Defaults to :obj:`None`.
            perf_id_list (list): restrict the results to these performance
                IDs. Defaults to :obj:`None`.
            backend_system (str): exact match on the backend system code.
                Defaults to :obj:`None`.
            supply_user (str): restrict the results to orders supplied by this
                user. Defaults to :obj:`None`.
            trans_id (str): only return the order with this transaction ID.
                Defaults to :obj:`None`.
            transaction_uuid (str): only return the order with this
                transaction UUID. Defaults to :obj:`None`.
            include_purchased (bool): include successfully purchased
                transactions. The API includes them unless this is
                :obj:`False`.
            include_failed (bool): include failed purchase transactions. The
                API excludes them unless this is :obj:`True`. Combined with
                the default for ``include_purchased`` this returns both
                kinds, so set ``include_purchased=False`` to only get failed
                purchases.
            exclude_refunds (bool): exclude transactions that have been
                refunded.
            add_customer (bool): include customer data in the results, for the
                transactions where the calling user is allowed to see it.
            add_user_details (bool): include details of the purchase user.
            add_self_print_voucher_urls (bool): include the self print voucher
                URL of each order, as ``send_method.self_print_voucher_url``.
            page (int): the page of a paginated response, starting at zero.
            page_length (int): how many orders are returned per page.

        Returns:
            list: a list of :class:`SoldOrder
            <pyticketswitch.sold_order.SoldOrder>` objects.

        Raises:
            InvalidParametersError: when ``include_purchased`` is :obj:`False`
                without ``include_failed`` being :obj:`True`. At least one
                kind of order must be included.
            InvalidResponseError: when the response is in an unexpected format

        """
        # the API includes purchased orders unless told otherwise, but does not
        # include failed orders unless asked to
        if include_purchased is False and not include_failed:
            raise exceptions.InvalidParametersError(
                "at least one of include_purchased or include_failed must be true"
            )

        params: dict[str, Any] = {}

        if earliest_purchase_time:
            params.update(earliest_purchase_time=earliest_purchase_time.isoformat())

        if latest_purchase_time:
            params.update(latest_purchase_time=latest_purchase_time.isoformat())

        if event_id_list:
            params.update(event_id_list=",".join(event_id_list))

        if perf_id_list:
            params.update(perf_id_list=",".join(perf_id_list))

        optional_params = {
            "backend_system": backend_system,
            "supply_user": supply_user,
            "trans_id": trans_id,
            "transaction_uuid": transaction_uuid,
            "include_purchased": include_purchased,
            "include_failed": include_failed,
            "exclude_refunds": exclude_refunds,
            "add_customer": add_customer,
            "add_user_details": add_user_details,
            "add_self_print_voucher_urls": add_self_print_voucher_urls,
        }
        params.update(utils.filter_none_from_parameters(optional_params))

        if page > 0:
            params.update(page_no=page)
        if page_length > 0:
            params.update(page_len=page_length)

        response = self.make_request("orders_sold.v1", params)

        if "orders" not in response:
            raise exceptions.InvalidResponseError("got no orders key in json response")

        return [SoldOrder.from_api_data(order) for order in response["orders"]]

    def list_orders_supplied(
        self,
        earliest_purchase_time: datetime.datetime | None = None,
        latest_purchase_time: datetime.datetime | None = None,
        event_id_list: list[str] | None = None,
        perf_id_list: list[str] | None = None,
        backend_system: str | None = None,
        purchase_user: str | None = None,
        trans_id: str | None = None,
        transaction_uuid: str | None = None,
        include_purchased: bool | None = None,
        include_failed: bool | None = None,
        exclude_refunds: bool | None = None,
        add_customer: bool | None = None,
        add_user_details: bool | None = None,
        add_self_print_voucher_urls: bool | None = None,
        page: int = 0,
        page_length: int = 0,
    ) -> list[SuppliedOrder]:
        """List the orders supplied by the calling user

        This is the supplier's view: the orders other users purchased from the
        calling user's inventory, whoever sold them. Use
        :meth:`list_orders_sold` for the orders the calling user purchased
        themselves.

        Wraps ``orders_supplied.v1``

        Args:
            earliest_purchase_time (datetime.datetime): only return orders
                purchased on or after this time. Defaults to :obj:`None`.
            latest_purchase_time (datetime.datetime): only return orders
                purchased on or before this time. Defaults to :obj:`None`.
            event_id_list (list): restrict the results to these event IDs.
                Defaults to :obj:`None`.
            perf_id_list (list): restrict the results to these performance
                IDs. Defaults to :obj:`None`.
            backend_system (str): exact match on the backend system code.
                Defaults to :obj:`None`.
            purchase_user (str): restrict the results to orders purchased by
                this user. Defaults to :obj:`None`.
            trans_id (str): only return the order with this transaction ID.
                Defaults to :obj:`None`.
            transaction_uuid (str): only return the order with this
                transaction UUID. Defaults to :obj:`None`.
            include_purchased (bool): include successfully purchased
                transactions. The API includes them unless this is
                :obj:`False`.
            include_failed (bool): include failed purchase transactions. The
                API excludes them unless this is :obj:`True`. Combined with
                the default for ``include_purchased`` this returns both
                kinds, so set ``include_purchased=False`` to only get failed
                purchases.
            exclude_refunds (bool): exclude transactions that have been
                refunded.
            add_customer (bool): include customer data in the results, for the
                transactions where the calling user is allowed to see it.
            add_user_details (bool): include details of the purchase user.
            add_self_print_voucher_urls (bool): include the self print voucher
                URL of each order, as ``send_method.self_print_voucher_url``.
            page (int): the page of a paginated response, starting at zero.
            page_length (int): how many orders are returned per page.

        Returns:
            list: a list of :class:`SuppliedOrder
            <pyticketswitch.supplied_order.SuppliedOrder>` objects.

        Raises:
            InvalidParametersError: when ``include_purchased`` is :obj:`False`
                without ``include_failed`` being :obj:`True`. At least one
                kind of order must be included.
            InvalidResponseError: when the response is in an unexpected format

        """
        # the API includes purchased orders unless told otherwise, but does not
        # include failed orders unless asked to
        if include_purchased is False and not include_failed:
            raise exceptions.InvalidParametersError(
                "at least one of include_purchased or include_failed must be true"
            )

        params: dict[str, Any] = {}

        if earliest_purchase_time:
            params.update(earliest_purchase_time=earliest_purchase_time.isoformat())

        if latest_purchase_time:
            params.update(latest_purchase_time=latest_purchase_time.isoformat())

        if event_id_list:
            params.update(event_id_list=",".join(event_id_list))

        if perf_id_list:
            params.update(perf_id_list=",".join(perf_id_list))

        optional_params = {
            "backend_system": backend_system,
            "purchase_user": purchase_user,
            "trans_id": trans_id,
            "transaction_uuid": transaction_uuid,
            "include_purchased": include_purchased,
            "include_failed": include_failed,
            "exclude_refunds": exclude_refunds,
            "add_customer": add_customer,
            "add_user_details": add_user_details,
            "add_self_print_voucher_urls": add_self_print_voucher_urls,
        }
        params.update(utils.filter_none_from_parameters(optional_params))

        if page > 0:
            params.update(page_no=page)
        if page_length > 0:
            params.update(page_len=page_length)

        response = self.make_request("orders_supplied.v1", params)

        if "orders" not in response:
            raise exceptions.InvalidResponseError("got no orders key in json response")

        return [SuppliedOrder.from_api_data(order) for order in response["orders"]]

    def list_cancelled_items(
        self,
        earliest_cancellation_time: datetime.datetime,
        latest_cancellation_time: datetime.datetime | None = None,
        add_full_status: bool | None = None,
        add_customer: bool | None = None,
        add_user_details: bool | None = None,
        **kwargs: Any,
    ) -> tuple[list[CancelledItem], list[Status]]:
        """List the items reserved by the calling user that have been cancelled

        Wraps ``/f13/cancelled_items.v1``

        This is meant for polling to find out whether any earlier purchases
        have since been cancelled.

        Args:
            earliest_cancellation_time (datetime.datetime): only return items
                cancelled on or after this time.
            latest_cancellation_time (datetime.datetime): only return items
                cancelled on or before this time. Defaults to :obj:`None`,
                which means up to now.
            add_full_status (bool): also return the full status of each
                transaction that has a cancelled item. This is much slower.
                Defaults to :obj:`None`.
            add_customer (bool): include the customer details in the full
                statuses. Defaults to :obj:`None`.
            add_user_details (bool): include details of the user that made the
                purchase in the full statuses. Defaults to :obj:`None`.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            list, list: a list of :class:`CancelledItems
            <pyticketswitch.cancelled_item.CancelledItem>`, in the order they
            were cancelled, and a list of :class:`Statuses
            <pyticketswitch.status.Status>`, one per transaction. The statuses
            are only returned with ``add_full_status=True``, otherwise the
            list is empty.

        Raises:
            InvalidResponseError: when the response is in an unexpected format

        """
        params: dict[str, Any] = {
            "earliest_iso8601_date_and_time": earliest_cancellation_time.isoformat(),
        }

        if latest_cancellation_time:
            params.update(
                latest_iso8601_date_and_time=latest_cancellation_time.isoformat()
            )

        optional_params = {
            "add_full_status": add_full_status,
            "add_customer": add_customer,
            "add_user_details": add_user_details,
        }
        params.update(utils.filter_none_from_parameters(optional_params))

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("cancelled_items.v1", params)

        if "cancelled_items" not in response:
            raise exceptions.InvalidResponseError(
                "got no cancelled_items key in json response"
            )

        cancelled_items = [
            CancelledItem.from_api_data(data) for data in response["cancelled_items"]
        ]
        statuses = [
            Status.from_api_data(data) for data in response.get("full_statuses", [])
        ]

        return cancelled_items, statuses

    def lookup_agent_reference(
        self,
        agent_reference: str,
        add_status: bool | None = None,
        add_customer: bool | None = None,
        add_user_details: bool | None = None,
        page: int = 0,
        page_length: int = 0,
        **kwargs: Any,
    ) -> list[AgentReferenceTransaction]:
        """Find the transactions the calling user purchased with an agent reference

        Wraps ``/f13/lookup_agent_ref.v1``

        The match is exact, and a transaction can be found as soon as it has
        been purchased, so this can be used to check on a purchase that has
        just been made.

        Args:
            agent_reference (str): the agent reference given at purchase time.
            add_status (bool): also return the full status of each
                transaction. Defaults to :obj:`None`.
            add_customer (bool): include the customer details in the full
                statuses. Defaults to :obj:`None`.
            add_user_details (bool): include details of the user that made the
                purchase in the full statuses. Defaults to :obj:`None`.
            page (int): the page of a paginated response, starting at zero.
            page_length (int): how many transactions are returned per page.
            **kwargs: see :meth:
                `add_optional_kwargs <pyticketswitch.client.Client.add_optional_kwargs>`
                for more info.

        Returns:
            list: a list of :class:`AgentReferenceTransactions
            <pyticketswitch.agent_reference_transaction.AgentReferenceTransaction>`,
            most recently purchased first.

        Raises:
            InvalidResponseError: when the response is in an unexpected format

        """
        params: dict[str, Any] = {"agent_reference": agent_reference}

        optional_params = {
            "add_status": add_status,
            "add_customer": add_customer,
            "add_user_details": add_user_details,
        }
        params.update(utils.filter_none_from_parameters(optional_params))

        if page > 0:
            params.update(page_no=page)
        if page_length > 0:
            params.update(page_len=page_length)

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("lookup_agent_ref.v1", params)

        if "results" not in response:
            raise exceptions.InvalidResponseError("got no results key in json response")

        return [
            AgentReferenceTransaction.from_api_data(data)
            for data in response["results"]
        ]

    def make_purchase(
        self,
        transaction_uuid: str,
        customer: Customer,
        payment_method: PaymentMethod | None = None,
        send_confirmation_email: bool = True,
        agent_reference: str | None = None,
        privacy_policy_version: str | None = None,
        results_page_url: str | None = None,
        **kwargs: Any,
    ) -> tuple[Status | None, Callout | None, CurrencyMeta]:
        """Purchase tickets for an existing reservation.

        Wraps `/f13/purchase.v1`_

        Args:
            transaction_uuid (str): the identifier of the existing
                reservation/transaction
            customer: `Customer <pyticketswitch.customer.Customer>`
                information.
            payment_method: the customer's payment details. Can be
                :class:`CardDetails <pyticketswitch.payment_methods.CardDetails>`
                or
                :class:
                `RedirectionDetails <pyticketswitch.payment_methods.RedirectionDetails>`.
            send_confirmation_email (bool): on a successful purchase, when this
                parameter is :obj:`True`, then we will send the customer a
                confirmation email. If you would prefer to send your own
                confirmation email then you can set this parameter to
                :obj:`False`.
            agent_reference (str): an optional custom transaction reference to be
                stored in the Ingresso platform
            privacy_policy_version (str): the version of the privacy policy the
                customer agreed to. Defaults to :obj:`None`.
            results_page_url (str): the URL of your page that shows the
                customer the result of the purchase. Must begin with
                ``http://`` or ``https://``. Defaults to :obj:`None`.
            **kwargs: arbitrary keyword arguments to send with the request.

        Returns:
            :class:`Status <pyticketswitch.status.Status>`,
            :class:`Callout <pyticketswitch.callout.Callout>`: the current
            status of the transaction and/or a potential callout to redirect
            the customer to.

            This method should only ever return either a status or a callout,
            never both.

            If this method generates a
            :class:`Callout <pyticketswitch.callout.Callout>` then the customer
            should be redirected to the specified third party payment provider.

            See :ref:`Handling callouts <handling_callouts>` for more information.

        .. _`/f13/purchase.v1`: http://docs.ingresso.co.uk/#purchase

        """

        params: dict[str, Any] = {"transaction_uuid": transaction_uuid}

        if send_confirmation_email:
            params.update(send_confirmation_email=True)

        customer_params = customer.as_api_parameters()

        if customer_params:
            params.update(customer_params)

        if payment_method:
            params.update(payment_method.as_api_parameters())

        if agent_reference:
            params.update(agent_reference=agent_reference)

        optional_params = {
            "privacy_policy_version": privacy_policy_version,
            "results_page_url": results_page_url,
        }
        params.update(utils.filter_none_from_parameters(optional_params))

        params.update(kwargs)

        response = self.make_request("purchase.v1", params, method=POST)

        return self.process_purchase_response(response)

    def get_purchase(
        self, transaction_uuid: str, **kwargs: Any
    ) -> tuple[Status | None, Callout | None, CurrencyMeta]:
        """
        This method retrieves a previously made purchase response, verbatim.
        It is faster than the `get_status` method as it is not getting the
        status of the purchase, it is simply retrieving the previously sent
        purchase response, verbatim. Purchase responses are held for one year.
        Do not interpret this response as meaning that a purchase has not been
        cancelled as it is simply a copy of the original purchase response.

        Wraps `/f13/purchase_page_archive.v1`_

        Args:
            transaction_uuid (string): transaction UUID from a previous
                purchase call.
            **kwargs: arbitary additional raw keyword arguments to add the
                parameters (these will be ignored).

        Returns:
            :class:`Status <pyticketswitch.status.Status>`,
            :class:`Callout <pyticketswitch.callout.Callout>`: the current
            status of the transaction and/or a potential callout to redirect
            the customer to.

            This method should only ever return either a status or a callout,
            never both.

            If this method generates a
            :class:`Callout <pyticketswitch.callout.Callout>` then the customer
            should be redirected to the specified third party payment provider.

            See :ref:`Handling callouts <handling_callouts>` for more information.

        .. _`/f13/purchase_page_archive.v1`:
            http://docs.ingresso.co.uk/#purchase_page_archive

        """
        params: dict[str, Any] = {"transaction_uuid": transaction_uuid}
        response = self.make_request("purchase_page_archive.v1", params, method=GET)

        return self.process_purchase_response(response)

    def next_callout(
        self,
        this_token: str,
        next_token: str,
        returned_data: dict[str, Any],
        **kwargs: Any,
    ) -> tuple[Status | None, Callout | None, CurrencyMeta]:
        """Gets the next callout in a callout chain.

        Wraps `/f13/callback.v1`_

        At the end of the callout chain the call will return the status of
        the transaction.

        See :ref:`Handling callouts <handling_callouts>` for more information.

        Args:
            this_token (str): the token for the current redirect.
            next_token (str): the token for the potential next redirect.
            returned_data (dict): dictionary of query string paramters appended
                to your return url.
            **kwargs: arbitary keyword arguments to send with the request.

        Returns:
            :class:`Status <pyticketswitch.status.Status>`,
            :class:`Callout <pyticketswitch.callout.Callout>`: the current
            status of the transaction and/or a potential callout to redirect
            the customer to.

            This method should only ever return either a status or a callout,
            never both.

        .. _`/f13/callback.v1`: http://docs.ingresso.co.uk/#purchasing-with-redirect

        """

        endpoint = f"callback.v1/this.{this_token}/next.{next_token}"

        params = returned_data
        params.update(kwargs)

        response = self.make_request(endpoint, params, method=POST)

        callout_data = response.get("callout")

        if callout_data:
            status = None
            callout = Callout.from_api_data(callout_data)
        else:
            callout = None
            status = Status.from_api_data(response)

        meta = CurrencyMeta.from_api_data(response)

        return status, callout, meta

    def process_reservation_response(
        self, response: dict[str, Any], raise_on_unavailable_order: bool
    ) -> tuple[Reservation, CurrencyMeta]:
        reservation = Reservation.from_api_data(response)
        meta = CurrencyMeta.from_api_data(response)

        if (
            raise_on_unavailable_order
            and reservation
            and reservation.input_contained_unavailable_order
        ):
            raise exceptions.OrderUnavailableError(
                "inputs contained unavailable order",
                reservation=reservation,
                meta=meta,
            )

        return reservation, meta

    def process_purchase_response(
        self, response: dict[str, Any]
    ) -> tuple[Status | None, Callout | None, CurrencyMeta]:
        callout_data = response.get("callout")

        if callout_data:
            status = None
            callout = Callout.from_api_data(callout_data)
        else:
            callout = None
            status = Status.from_api_data(response)

        meta = CurrencyMeta.from_api_data(response)

        return status, callout, meta

    def cancel_purchase(
        self,
        transaction_uuid: str,
        cancel_items_list: list[int] | None = None,
        add_customer: bool | None = None,
        add_user_details: bool | None = None,
        **kwargs: Any,
    ) -> tuple[CancellationResult, CurrencyMeta]:
        """Attempt cancellation of item numbers from the transaction, specified in
        `cancel_items_list`. If there is no `cancel_items_list` then attempt
        cancellation of entire transaction.

        Wraps `/f13/cancel.v1`_

        Args:
            transaction_uuid (str): identifier for the transaction.
            cancel_items_list (list): a list of item numbers to cancel.
            add_customer (bool): include the customer details in the status
                of the transaction. Defaults to :obj:`None`.
            add_user_details (bool): include details of the user that made
                the purchase. Defaults to :obj:`None`.
            **kwargs: arbitary keyword parameters to pass directly to the API.

        Returns:
            :class:`CancellationResult <pyticketswitch.cancellation.CancellationResult>`,
            :class:`CurrencyMeta <pyticketswitch.currency.CurrencyMeta>`:
            the result of the attempted cancellation and the accompanying meta
            information.

        .. _`/f13/cancel.v1`: http://docs.ingresso.co.uk/#cancel

        """
        params: dict[str, Any] = {
            "transaction_uuid": transaction_uuid,
        }
        if cancel_items_list:
            params.update(cancel_items_list=",".join(map(str, cancel_items_list)))

        optional_params = {
            "add_customer": add_customer,
            "add_user_details": add_user_details,
        }
        params.update(utils.filter_none_from_parameters(optional_params))

        self.add_optional_kwargs(params, **kwargs)

        response = self.make_request("cancel.v1", params, method=POST)

        result = CancellationResult.from_api_data(response)
        meta = CurrencyMeta.from_api_data(response)

        return result, meta
