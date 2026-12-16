Feature: reference data
    In order to build search filters and forms for my customers
    As a developer
    I want to list the countries, cities, sources and performance times

    Scenario: list countries
        Given an API client with valid credentials
        When I list the countries
        Then I get a list of countries including "uk"

    Scenario: list cities
        Given an API client with valid credentials
        When I list the cities
        Then I get a list of cities

    Scenario: list sources
        Given an API client with valid credentials
        When I list the sources
        Then I get a list of sources

    Scenario: list performance times
        Given an API client with valid credentials
        When I fetch the performance times for the event "7AB"
        Then I get a list of performance times

    Scenario: check a valid email address
        Given an API client with valid credentials
        When I check the email address "someone@example.com"
        Then the email address is accepted
