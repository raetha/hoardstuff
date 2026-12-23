import re
from datetime import timedelta

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from hoardstuff.accounts import devices
from hoardstuff.accounts.models import Device

FIREFOX = "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:140.0) Gecko/20100101 Firefox/140.0"
IPHONE = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 18_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
    "Version/18.5 Mobile/15E148 Safari/604.1"
)
CHROME = "Mozilla/5.0 (Linux; Android 10; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Safari/537.36"


def sign_in(name="robin", agent=FIREFOX, address="192.168.1.20") -> Client:
    browser = Client(HTTP_USER_AGENT=agent, REMOTE_ADDR=address)
    browser.post(reverse("login"), {"username": name, "password": "a-long-secret"})
    assert signed_in(browser)
    return browser


def signed_in(browser) -> bool:
    return browser.get("/").status_code == 200


@pytest.mark.parametrize(
    ("agent", "name"),
    [
        (FIREFOX, "Firefox on Windows"),
        (IPHONE, "Safari on iPhone"),
        (CHROME, "Chrome on Android"),
        (CHROME + " EdgA/140.0", "Edge on Android"),
        ("curl/8", "Unknown browser"),
        ("", "Unknown browser"),
    ],
)
def test_browsers_get_a_name_people_know(agent, name):
    assert devices.describe(agent) == name


def test_ending_one_device_signs_out_only_that_one(people):
    here, phone, sams = sign_in(), sign_in(agent=IPHONE, address="192.168.1.31"), sign_in("sam")
    page = here.get(reverse("account")).text
    assert "Firefox on Windows" in page and "Safari on iPhone" in page and "192.168.1.31" in page
    here.post(reverse("device_end", args=[Device.objects.get(name="Safari on iPhone").pk]))
    assert not signed_in(phone) and signed_in(here) and signed_in(sams)


def test_nobody_can_see_or_end_someone_elses_device(people):
    robins, sams = sign_in(address="192.168.1.77"), sign_in("sam")
    assert "192.168.1.77" not in sams.get(reverse("account")).text
    device = people["robin"].devices.get()
    assert sams.post(reverse("device_end", args=[device.pk])).status_code == 404
    sams.post(reverse("devices_end"))
    assert signed_in(robins)


def test_signing_out_everywhere_else(people):
    here, others = sign_in(), [sign_in(), sign_in(agent=IPHONE)]
    assert "Sign out everywhere else" in here.get(reverse("account")).text
    here.post(reverse("devices_end"))
    assert signed_in(here) and not any(map(signed_in, others))
    assert "Sign out everywhere else" not in here.get(reverse("account")).text


def test_signing_out_removes_the_device(people):
    here = sign_in()
    here.post(reverse("logout"))
    assert not Device.objects.exists()
    here = sign_in()
    here.post(reverse("device_end", args=[Device.objects.get().pk]))
    assert not Device.objects.exists() and not signed_in(here)


def test_a_new_password_ends_the_other_devices(people):
    here, other, admin = sign_in(), sign_in(), sign_in("alex")
    new = {"new_password1": "another-long-one", "new_password2": "another-long-one"}
    here.post(reverse("account"), {"form": "password", "old_password": "a-long-secret", **new})
    assert signed_in(here) and not signed_in(other)
    assert people["robin"].devices.count() == 1

    page = admin.post(reverse("person_action", args=[people["robin"].pk]), {"action": "link"}).text
    visitor = Client()
    visitor.post(re.search(r"http://testserver(/welcome/[^\"]+)", page)[1], new)
    assert signed_in(visitor) and not signed_in(here)
    assert people["robin"].devices.count() == 1


def test_use_is_noted_and_keeps_the_session_going(people):
    here = sign_in()
    before = timezone.now() - timedelta(days=30)
    Device.objects.update(last_seen=before)
    answer = here.get("/", REMOTE_ADDR="10.0.0.9")
    device = Device.objects.get()
    assert device.last_seen > before + timedelta(days=29) and device.address == "10.0.0.9"
    assert "sessionid" in answer.cookies
    assert "sessionid" not in here.get("/").cookies  # nothing to save again so soon


def test_devices_whose_session_ran_out_are_not_listed_and_get_cleared(people):
    sign_in(agent=IPHONE)
    Device.objects.update(last_seen=timezone.now() - timedelta(days=61))
    here = sign_in()
    assert "iPhone" not in here.get(reverse("account")).text
    assert Device.objects.count() == 1
