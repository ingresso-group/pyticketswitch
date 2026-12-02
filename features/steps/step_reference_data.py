from behave import when, then
from hamcrest import assert_that, empty, equal_to, has_item, is_not, instance_of
from pyticketswitch.city import City
from pyticketswitch.performance_time import PerformanceTime
from pyticketswitch.source import Source

# These steps call the live API without a cassette, as they are quick
# read-only calls.


@when("I list the countries")
def when_i_list_the_countries(context):
    context.countries = context.client.list_countries()


@when("I list the cities")
def when_i_list_the_cities(context):
    context.cities = context.client.list_cities()


@when("I list the sources")
def when_i_list_the_sources(context):
    context.sources = context.client.list_sources()


@when('I fetch the performance times for the event "{event_id}"')
def when_i_fetch_the_performance_times(context, event_id):
    context.times = context.client.get_times(event_id)


@when('I check the email address "{email_address}"')
def when_i_check_the_email_address(context, email_address):
    context.email_accepted = context.client.check_email_address(email_address)


@then('I get a list of countries including "{country_code}"')
def then_i_get_a_list_of_countries_including(context, country_code):
    assert_that([country.code for country in context.countries], has_item(country_code))


@then("I get a list of cities")
def then_i_get_a_list_of_cities(context):
    assert_that(context.cities, is_not(empty()))
    assert_that(context.cities[0], instance_of(City))


@then("I get a list of sources")
def then_i_get_a_list_of_sources(context):
    assert_that(context.sources, is_not(empty()))
    assert_that(context.sources[0], instance_of(Source))


@then("I get a list of performance times")
def then_i_get_a_list_of_performance_times(context):
    assert_that(context.times, is_not(empty()))
    assert_that(context.times[0], instance_of(PerformanceTime))


@then("the email address is accepted")
def then_the_email_address_is_accepted(context):
    assert_that(context.email_accepted, equal_to(True))
