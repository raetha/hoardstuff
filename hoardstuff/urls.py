from django.contrib.auth.views import LogoutView
from django.urls import path

from hoardstuff.accounts import views as accounts
from hoardstuff.inventory import views as inventory
from hoardstuff.siteconfig import views as siteconfig

urlpatterns = [
    path("", inventory.home, name="home"),
    path("search/", inventory.search, name="search"),
    path("collections/new/", inventory.collection_new, name="collection_new"),
    path("collections/<int:pk>/", inventory.collection, name="collection"),
    path("collections/<int:pk>/settings/", inventory.collection_settings, name="collection_settings"),
    path("collections/<int:pk>/sharing/", inventory.collection_sharing, name="collection_sharing"),
    path("collections/<int:pk>/delete/", inventory.collection_delete, name="collection_delete"),
    path("collections/<int:pk>/add/", inventory.item_find, name="item_find"),
    path("collections/<int:pk>/add/quick/", inventory.item_quick_add, name="item_quick_add"),
    path("collections/<int:pk>/add/form/", inventory.item_new, name="item_new"),
    path("items/<int:pk>/", inventory.item, name="item"),
    path("items/<int:pk>/edit/", inventory.item_edit, name="item_edit"),
    path("items/<int:pk>/delete/", inventory.item_delete, name="item_delete"),
    path("items/<int:pk>/cover/<str:name>", inventory.item_cover, name="item_cover"),
    path("types/", inventory.types, name="types"),
    path("types/new/", inventory.type_edit, name="type_new"),
    path("types/<int:pk>/", inventory.type_edit, name="type_edit"),
    path("types/<int:pk>/fields/", inventory.type_fields, name="type_fields"),
    path("types/<int:pk>/delete/", inventory.type_delete, name="type_delete"),
    path("people/", accounts.people, name="people"),
    path("people/<int:pk>/", accounts.person_action, name="person_action"),
    path("settings/", siteconfig.edit, name="settings"),
    path("account/", accounts.account, name="account"),
    path("account/confirm/", accounts.confirm, name="confirm"),
    path("account/authenticator/", accounts.authenticator, name="authenticator"),
    path("account/authenticator/remove/", accounts.authenticator_remove, name="authenticator_remove"),
    path("account/passkeys/new/", accounts.passkey_new, name="passkey_new"),
    path("account/passkeys/new/options/", accounts.passkey_new_options, name="passkey_new_options"),
    path("account/passkeys/<int:pk>/remove/", accounts.passkey_remove, name="passkey_remove"),
    path("account/recovery-codes/", accounts.recovery_codes, name="recovery_codes"),
    path("login/", accounts.SignIn.as_view(), name="login"),
    path("login/check/", accounts.login_check, name="login_check"),
    path("login/passkey/", accounts.passkey_use, name="passkey_use"),
    path("login/passkey/options/", accounts.passkey_options, name="passkey_options"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("setup/", accounts.setup, name="setup"),
    path("signup/", accounts.signup, name="signup"),
    path("welcome/<str:uid>/<str:token>/", accounts.welcome, name="welcome"),
    path("health/", inventory.health, name="health"),
]
