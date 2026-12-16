import json

from pyticketswitch.source import Source


class TestSource:
    def test_from_api_data(self):
        with open("test_data/sources.json") as file_handle:
            data = json.load(file_handle)[0]

        source = Source.from_api_data(data)

        assert source.code == "ext_test0"
        assert source.description == "External Test Backend 0"
        assert source.system_class is None
        assert source.enquiries_email is None

    def test_from_api_data_with_source_info(self):
        with open("test_data/sources_with_source_info.json") as file_handle:
            data = json.load(file_handle)[0]

        source = Source.from_api_data(data)

        assert source.code == "ext_test0"
        assert source.description == "External Test Backend 0"
        assert source.system_class == "ext_test"
        assert source.system_type == "External test system"
        assert source.terms_and_conditions == "Tickets are non-refundable."
        assert source.local_phone == "020 0000 0000"
        assert source.local_fax == ""
        assert source.international_phone == "+44 20 0000 0000"
        assert source.international_fax == ""
        assert source.enquiries_email == "enquiries@example.com"
        assert source.after_sales_email == "aftersales@example.com"
        assert source.postal_address == "1 Example Street, London"
        assert source.customer_services_url == "https://www.example.com/help"

    def test_repr(self):
        assert repr(Source("ext_test0", description="Test")) == (
            "<Source ext_test0:'Test'>"
        )
