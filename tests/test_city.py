import json

from pyticketswitch.city import City


class TestCity:
    def test_from_api_data(self):
        with open("test_data/cities.json") as file_handle:
            data = json.load(file_handle)[0]

        city = City.from_api_data(data)

        assert city.code == "london-uk"
        assert city.description == "London"
        assert city.country is not None
        assert city.country.code == "uk"
        assert city.country.description == "United Kingdom"
        assert city.latitude == 51.5072
        assert city.longitude == -0.1276
        assert city.radius == 30

    def test_from_api_data_without_country(self):
        city = City.from_api_data({"city_key": "london-uk"})

        assert city.code == "london-uk"
        assert city.country is None

    def test_repr(self):
        assert repr(City("london-uk", description="London")) == (
            "<City london-uk:'London'>"
        )
