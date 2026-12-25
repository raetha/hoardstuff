import pytest

from hoardstuff.inventory import covers
from hoardstuff.lookup import http


@pytest.mark.parametrize(
    "url, address, fine",
    [
        ("https://covers.example/1.jpg", "93.184.216.34", True),
        ("http://covers.example/1.jpg", "93.184.216.34", False),
        ("https://covers.example:8443/1.jpg", "93.184.216.34", False),
        ("https://covers.example:nonsense/1.jpg", "93.184.216.34", False),
        ("https://router.example/", "192.168.1.1", False),
        ("https://router.example/", "127.0.0.1", False),
        ("https://router.example/", "::ffff:10.0.0.1", False),
        ("https://router.example/", "169.254.169.254", False),
    ],
)
def test_pictures_come_from_the_internet_only(monkeypatch, url, address, fine):
    """An address someone gives may not lead into the network that the server is in."""
    monkeypatch.setattr(http.socket, "getaddrinfo", lambda *args, **kwargs: [(0, 0, 0, "", (address, 443))])
    assert covers._public_address(url) is fine
