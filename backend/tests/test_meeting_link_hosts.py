import pytest

from apps.work.services.duplicates import extract_meeting_url, is_meeting_url


@pytest.mark.parametrize("url", [
    "https://zoom.us/j/123456789",
    "https://us02web.zoom.us/j/123?pwd=abc",
    "https://teams.microsoft.com/l/meetup-join/19%3a",
    "https://meet.google.com/abc-defg-hij",
    "https://company.webex.com/meet/alex",
    "https://ZOOM.US./j/1",
])
def test_real_meeting_hosts_are_accepted(url):
    assert is_meeting_url(url)


@pytest.mark.parametrize("url", [
    "https://evil.example/zoom.us",
    "https://evil.example/?next=meet.google.com",
    "https://zoom.us@evil.example/j/1",
    "https://zoom.us.evil.example/j/1",
    "https://notzoom.us/j/1",
    "https://evilwebex.com/meet",
    "ftp://zoom.us/j/1",
])
def test_look_alike_links_are_rejected(url):
    assert not is_meeting_url(url)


def test_extract_skips_look_alike_and_returns_the_real_link():
    text = "Join via https://evil.example/zoom.us or https://us02web.zoom.us/j/42."
    assert extract_meeting_url(text) == "https://us02web.zoom.us/j/42"


def test_extract_returns_nothing_when_only_look_alikes_exist():
    assert extract_meeting_url("see https://zoom.us.evil.example/j/1", "https://x.test/teams.microsoft.com") == ""
