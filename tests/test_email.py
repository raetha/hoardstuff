import re
import smtplib
import ssl
from datetime import timedelta

import pytest
from django.core.management import CommandError, call_command
from django.db import IntegrityError
from django.urls import reverse

from hoardstuff import mail, siteconfig
from hoardstuff.accounts import access, addresses, guesses
from hoardstuff.accounts.models import User
from hoardstuff.https.middleware import loggable

NEW = {"new_password1": "another-long-one", "new_password2": "another-long-one"}


def _link(message) -> str:
    """The way in from an email, without the server's address."""
    return re.search(r"https://hoard\.example\.org(/\S+/\S+)", message.body)[1]


@pytest.fixture
def people(people):
    """Everyone typed an address, and nobody has confirmed one."""
    for name, person in people.items():
        person.email, person.new_email = None, f"{name}-typed@example.org"
        person.save()
    return people


@pytest.fixture
def robin(people):
    addresses.confirm(people["robin"], "robin@example.org")
    return people["robin"]


def _forgot(client, who, **more):
    return client.post(reverse("forgot"), {"who": who}, **more)


# ---- a forgotten password


@pytest.mark.parametrize("who", ["robin", "ROBIN ", "Robin@Example.org"])
def test_a_forgotten_password_is_replaced_through_email(client, robin, outbox, who):
    client.force_login(robin)  # somewhere else
    client.cookies.clear()
    assert "on its way" in _forgot(client, who).text
    assert outbox[0].to == ["robin@example.org"] and "robin" in outbox[0].body
    link = _link(outbox[0])
    assert client.get(link).status_code == 200
    assert client.post(link, NEW).url == "/"
    robin.refresh_from_db()
    assert robin.check_password("another-long-one") and robin.devices.count() == 1
    assert "Your password was changed" in outbox[1].subject
    client.logout()
    assert client.get(link).status_code == 410


def test_the_page_never_tells_who_is_here(client, robin, people, outbox):
    people["sam"].is_active = False
    people["sam"].save()
    pages = {
        re.sub(r'value="[^"]+"', "", _forgot(client, who).text) for who in ("robin", "nobody", "alex", "sam", "a@b.c")
    }
    assert len(pages) == 1 and len(outbox) == 1


def test_a_link_never_leads_where_the_request_says(client, robin, outbox):
    _forgot(client, "robin", HTTP_HOST="evil.example.com")
    assert "evil" not in str(outbox[0].message()) and "https://hoard.example.org/welcome/" in outbox[0].body


def test_only_a_confirmed_address_gets_a_new_password(client, people, outbox):
    User.objects.filter(pk=people["robin"].pk).update(new_email="stranger@example.org")
    _forgot(client, "robin")
    _forgot(client, "stranger@example.org")
    assert not outbox


def test_nobody_gets_flooded(client, robin, outbox):
    for number in range(guesses.FORGOTTEN + 5):
        _forgot(client, "robin", REMOTE_ADDR=f"203.0.113.{number}")
    assert len(outbox) == addresses.RESETS
    for _ in range(guesses.FORGOTTEN):
        assert "on its way" in _forgot(client, "nobody", REMOTE_ADDR="198.51.100.1").text
    assert "Try again in 15 minutes" in _forgot(client, "nobody", REMOTE_ADDR="198.51.100.1").text


def test_a_reset_link_lasts_an_hour_and_an_invitation_three_days(robin, monkeypatch):
    now = addresses.RESET._now()
    for kind, hours in ((addresses.RESET, 1), (addresses.INVITE, 72)):
        token = kind.make_token(robin)
        monkeypatch.setattr(kind, "_now", lambda late=hours: now.replace(microsecond=0) + timedelta(hours=late - 0.1))
        assert kind.check_token(robin, token)
        monkeypatch.setattr(kind, "_now", lambda late=hours: now.replace(microsecond=0) + timedelta(hours=late + 0.1))
        assert not kind.check_token(robin, token)


def test_one_kind_of_link_does_not_pass_for_another(client, robin):
    robin.new_email = "new@example.org"
    robin.save()
    client.force_login(robin)
    for kind in (addresses.RESET, addresses.INVITE, addresses.SHOWN):
        client.get(reverse("email_confirm", args=[kind.make_token(robin)]))
    assert not addresses.opens(robin, addresses.CONFIRM.make_token(robin))
    robin.refresh_from_db()
    assert robin.email == "robin@example.org"


def test_a_new_password_does_not_skip_the_second_step(client, robin, outbox):
    robin.totp_secret = "JBSWY3DPEHPK3PXP"
    robin.save()
    _forgot(client, "robin")
    assert client.post(_link(outbox[0]), NEW).url == reverse("login_check")
    assert client.get("/").status_code == 302


def test_without_a_mail_server_people_are_sent_to_who_runs_it(client, people):
    assert "Forgot your password?" not in client.get(reverse("login")).text
    assert client.get(reverse("forgot")).url == reverse("login")


# ---- someone's own address


def test_an_address_counts_once_its_link_is_opened(client, people, outbox):
    client.force_login(people["robin"])
    client.post(reverse("account_email"), {"address": "Robin@Example.org"})
    assert outbox[0].to == ["robin@example.org"]
    people["robin"].refresh_from_db()
    assert people["robin"].email is None
    link = _link(outbox[0])
    client.logout()
    assert client.get(link).url.startswith(reverse("login"))
    client.post(f"{reverse('login')}?next={link}", {"username": "robin", "password": "a-long-secret"})
    assert "is confirmed" in client.get(link, follow=True).text
    people["robin"].refresh_from_db()
    assert (people["robin"].email, people["robin"].new_email) == ("robin@example.org", "")


def test_someone_else_cannot_confirm_an_address(client, people, outbox):
    client.force_login(people["robin"])
    client.post(reverse("account_email"), {"address": "sam@example.org"})
    client.force_login(people["sam"])
    assert "no longer works" in client.get(_link(outbox[0]), follow=True).text
    assert not User.objects.exclude(email=None).exists()


def test_a_link_that_could_not_be_sent_is_not_said_to_be(client, people, outbox, monkeypatch):
    client.force_login(people["robin"])

    def refuse(*_):
        raise smtplib.SMTPAuthenticationError(535, b"no")

    monkeypatch.setattr(mail, "deliver", refuse)
    page = client.post(reverse("account_email"), {"address": "robin@example.org"}, follow=True).text
    assert "No email was sent to robin@example.org. The mail server refused" in page
    assert "We sent a link" not in page


def test_an_address_belongs_to_one_account(client, robin, people, outbox):
    client.force_login(people["sam"])
    page = client.post(reverse("account_email"), {"address": "robin@example.org"}, follow=True).text
    assert "already uses" not in page  # that is only for whoever reads robin's email
    assert "Another account here already uses" in client.get(_link(outbox[0]), follow=True).text
    assert not addresses.confirm(people["sam"], "ROBIN@example.org")
    with pytest.raises(IntegrityError):
        User.objects.create_user("kim", email="robin@example.org", name="Kim")


def test_the_old_address_hears_about_a_new_one(client, robin, outbox):
    client.force_login(robin)
    client.post(reverse("account_email"), {"address": "new@example.org"})
    client.get(_link(outbox[0]))
    assert outbox[1].to == ["robin@example.org"] and "new@example.org" in outbox[1].subject
    robin.refresh_from_db()
    assert robin.email == "new@example.org"


def test_a_link_stops_working_when_another_address_is_typed(client, people, outbox):
    client.force_login(people["robin"])
    for address in ("one@example.org", "two@example.org"):
        client.post(reverse("account_email"), {"address": address})
    client.get(_link(outbox[0]))
    people["robin"].refresh_from_db()
    assert people["robin"].email is None


def test_one_person_cannot_send_many_emails(client, people, outbox):
    client.force_login(people["robin"])
    for number in range(addresses.CONFIRMATIONS + 3):
        client.post(reverse("account_email"), {"address": f"someone{number}@example.org"})
    assert len(outbox) == addresses.CONFIRMATIONS


def test_an_address_waits_until_the_server_can_send(client, people):
    client.force_login(people["robin"])
    page = client.post(reverse("account_email"), {"address": "robin@example.org"}, follow=True).text
    assert "can&#x27;t be confirmed until" in page and "robin@example.org" in page


def test_changing_an_address_needs_a_recent_sign_in(client, robin):
    client.force_login(robin)
    session = client.session
    session["confirmed_at"] = 0
    session.save()
    assert client.post(reverse("account_email"), {"address": "x@example.org"}).url == reverse("confirm")


def test_signing_in_with_an_address(client, robin):
    client.post(reverse("login"), {"username": "ROBIN@example.org", "password": "a-long-secret"})
    assert client.get("/").status_code == 200


def test_a_username_cannot_take_an_address_over(robin):
    User.objects.create_user("robin@example.org", password="a-long-secret", name="Mallory")
    assert addresses.find("robin@example.org") == robin


def test_guesses_at_an_address_count_for_the_name(client, robin):
    for who in ["robin", "robin@example.org"] * (guesses.HERE_AT_NAME // 2):
        client.post(reverse("login"), {"username": who, "password": "wrong"})
    answer = client.post(reverse("login"), {"username": "robin", "password": "a-long-secret"})
    assert "Too many wrong passwords" in answer.text


def test_new_accounts_can_give_an_address(client, db, outbox):
    form = {"name": "Alex", "username": "alex", "password": "a-long-secret", "address": "alex@example.org"}
    client.post(reverse("setup"), {"code": access.setup_code()})
    client.post(reverse("setup_account"), form)
    client.logout()
    siteconfig.save("open_signup", "true")
    client.post(reverse("signup"), {**form, "username": "kim", "name": "Buy at evil.example"})
    assert User.objects.filter(email=None, new_email="alex@example.org").count() == 2
    assert "evil" not in str(outbox[0].message())


# ---- for who runs the server


def test_an_invitation_by_email_confirms_the_address(client, people, outbox):
    client.force_login(people["alex"])
    page = client.post(reverse("people"), {"name": "Kim", "username": "kim", "address": "kim@example.org"}, follow=True)
    assert "sent to kim@example.org" in page.text and "/welcome/" not in page.text
    client.logout()
    assert client.post(_link(outbox[0]), NEW).url == "/"
    kim = User.objects.get(username="kim")
    assert (kim.email, kim.new_email) == ("kim@example.org", "")


def test_a_link_passed_on_by_hand_does_not_confirm_the_address(client, people):
    client.force_login(people["alex"])
    page = client.post(reverse("people"), {"name": "Kim", "username": "kim", "address": "kim@example.org"}).text
    client.logout()
    client.post(re.search(r"http://testserver(/welcome/[^\"]+)", page)[1], NEW)
    assert User.objects.get(username="kim").email is None


def test_an_invitation_never_takes_an_address_from_someone(client, robin, people, outbox):
    client.force_login(people["alex"])
    client.post(reverse("people"), {"name": "Kim", "username": "kim", "address": "robin@example.org"})
    client.logout()
    assert client.post(_link(outbox[0]), NEW).url == "/"
    assert User.objects.get(username="kim").email is None


def test_who_runs_the_server_can_start_a_new_password(client, robin, people, outbox):
    client.force_login(people["alex"])
    page = client.get(reverse("people")).text
    assert page.count('value="email_link"') == 1  # nobody else has a confirmed address
    client.post(reverse("person_action", args=[robin.pk]), {"action": "email_link"})
    assert outbox[0].to == ["robin@example.org"]
    client.logout()
    assert client.post(_link(outbox[0]), NEW).url == "/"


def test_a_link_never_goes_to_an_address_that_was_only_typed(client, people, outbox):
    User.objects.filter(pk=people["robin"].pk).update(new_email="stranger@example.org")
    client.force_login(people["alex"])
    answer = client.post(reverse("person_action", args=[people["robin"].pk]), {"action": "email_link"})
    assert answer.status_code == 404 and not outbox


def test_an_email_that_fails_leaves_a_link_to_pass_on(client, robin, people, outbox, monkeypatch):
    def refuse(message, current):
        raise ConnectionRefusedError

    monkeypatch.setattr(mail, "deliver", refuse)
    client.force_login(people["alex"])
    page = client.post(reverse("person_action", args=[robin.pk]), {"action": "email_link"}).text
    assert "answer on port 587" in page and "/welcome/" in page
    assert "The last email" in client.get(reverse("mail")).text


def test_people_hear_when_someone_turns_their_second_step_off(client, robin, people, outbox):
    client.force_login(people["alex"])
    client.post(reverse("person_action", args=[robin.pk]), {"action": "two_step_off"})
    assert outbox[0].to == ["robin@example.org"] and "By: Alex" in outbox[0].body


# ---- the mail server


def test_setting_it_up_in_the_browser(client, people, outbox):
    client.force_login(people["alex"])
    given = {"mail_host": "smtp.example.net", "mail_port": "465", "mail_security": "tls", "mail_user": "me",
             "mail_password": "hunter2-hunter2", "mail_from": "me@example.net", "mail_through": "server"}  # fmt: skip
    client.post(reverse("mail"), given)
    page = client.get(reverse("mail")).text
    assert 'value="smtp.example.net"' in page and "hunter2-hun" not in page and '<option value="tls" selected>' in page
    client.post(reverse("mail"), {**given, "mail_port": "many"})
    client.post(reverse("mail"), {**given, "mail_from": "me@example.net, you@example.net"})
    client.post(reverse("mail"), {**given, "mail_security": "maybe"})
    current = siteconfig.values()
    assert {key: current[key] for key in given} == given
    client.post(reverse("mail"), {"action": "test", "to": "me@example.net"})
    assert outbox[0].to == ["me@example.net"]


def test_only_who_runs_the_server_sets_it_up(client, people):
    client.force_login(people["robin"])
    assert client.get(reverse("mail")).status_code == 403


@pytest.mark.parametrize(("chosen", "tls", "starttls"), [("tls", True, False), ("starttls", False, True),
                                                         ("none", False, False), ("nnoe", False, True)])  # fmt: skip
def test_encryption_is_only_left_out_when_asked(db, chosen, tls, starttls):
    server = mail._server({**siteconfig.values(), "mail_host": "smtp.example.org", "mail_security": chosen})
    assert (server.use_ssl, server.use_tls) == (tls, starttls)
    assert server.ssl_context.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.parametrize(
    ("error", "words"),
    [
        (smtplib.SMTPAuthenticationError(535, b"no"), "app password"),
        (smtplib.SMTPSenderRefused(550, b"no", "hoard@example.org"), "send from hoard@example.org"),
        (TimeoutError(), "answer on port 587"),
        (ssl.SSLError("wrong version number"), "fit this port"),
        (RuntimeError(), "container's log"),
    ],
)
def test_a_refusal_says_what_to_do(outbox, monkeypatch, error, words):
    def refuse(message, current):
        raise error

    monkeypatch.setattr(mail, "deliver", refuse)
    with pytest.raises(mail.Unsent, match=words):
        mail.send("robin@example.org", "test")
    assert words in mail.problem()


def test_a_server_name_cannot_add_headers(outbox):
    siteconfig.save("site_name", "Attic\r\nBcc: stranger@example.org")
    mail.send("robin@example.org", "test")
    assert "Bcc" not in outbox[0].message() and outbox[0].message()["To"] == "robin@example.org"


def test_tokens_stay_out_of_the_log():
    assert loggable("/account/email/abc-def/") == "/account/email/…"


# ---- every account has an address


@pytest.fixture
def without(people):
    """Robin's account is from before that."""
    User.objects.filter(pk=people["robin"].pk).update(email=None, new_email="")
    people["robin"].refresh_from_db()
    return people["robin"]


def test_no_account_without_an_address(client, people):
    siteconfig.save("open_signup", "true")
    form = {"name": "Kim", "username": "kim", "password": "a-long-secret"}
    for address in ("", "kim", "kim@"):
        assert "errorlist" in client.post(reverse("signup"), {**form, "address": address}).text
    client.force_login(people["alex"])
    assert "errorlist" in client.post(reverse("people"), form).text
    assert not User.objects.filter(username="kim").exists()


def test_someone_without_an_address_is_asked_and_goes_on(client, without, outbox):
    client.force_login(without)
    page = f"{reverse('search')}?q=hobbit"
    asked = client.get(page).url
    assert asked.startswith(reverse("address_needed"))
    assert "errorlist" in client.post(asked, {"address": ""}).text
    assert client.post(asked, {"address": "Robin@Example.org"}).url == page
    assert client.get(page).status_code == 200
    assert "Confirm your email address" in client.get("/").text
    client.get(_link(outbox[0]))
    assert "Confirm your email address" not in client.get("/").text
    without.refresh_from_db()
    assert without.email == "robin@example.org"
    assert client.get(asked).url == page


def test_a_server_without_email_asks_too_and_lets_people_in(client, without):
    client.force_login(without)
    assert "send email yet" in client.get("/", follow=True).text
    client.post(reverse("address_needed"), {"address": "robin@example.org"})
    page = client.get("/")
    assert page.status_code == 200 and "Confirm your email address" not in page.text


def test_whoever_is_asked_can_still_leave_and_loses_nothing_typed(client, without):
    client.force_login(without)
    assert client.get(reverse("account_delete")).status_code == 200
    made = client.post(reverse("collection_new"), {"name": "Books", "type": "books"})
    assert "needed" not in made.get("Location", "")
    assert client.post(reverse("logout")).status_code == 302


def test_asking_never_leads_to_another_site(client, without):
    client.force_login(without)
    asked = f"{reverse('address_needed')}?next=https://evil.example.com/"
    assert client.post(asked, {"address": "robin@example.org"}).url == "/"


def test_an_open_browser_is_not_enough_to_confirm_an_address(client, without, outbox):
    """Or whoever finds one could add their own address, and choose a new password through it."""
    client.force_login(without)
    session = client.session
    session["confirmed_at"] = 0
    session.save()
    assert client.post(reverse("address_needed"), {"address": "stranger@example.org"}).url == "/"
    assert client.get(_link(outbox[0])).url == reverse("confirm")
    without.refresh_from_db()
    assert without.email is None


def test_an_address_cannot_be_taken_away(client, robin, people):
    client.force_login(robin)
    for action in ("remove", "drop"):
        client.post(reverse("account_email"), {"action": action})
    robin.refresh_from_db()
    assert robin.email == "robin@example.org"
    client.force_login(people["sam"])
    client.post(reverse("account_email"), {"action": "drop"})
    people["sam"].refresh_from_db()
    assert people["sam"].new_email


def test_an_account_made_in_the_container_has_an_address(db, monkeypatch):
    monkeypatch.setenv("DJANGO_SUPERUSER_PASSWORD", "a-long-secret")
    with pytest.raises(CommandError, match="new_email"):
        call_command("createsuperuser", interactive=False, username="alex", name="Alex")
    call_command("createsuperuser", interactive=False, username="alex", name="Alex", new_email="Alex@Example.org")
    alex = User.objects.get()
    assert alex.is_staff and (alex.email, alex.new_email) == (None, "alex@example.org")
