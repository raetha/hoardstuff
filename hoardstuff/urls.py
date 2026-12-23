from django.contrib.auth.views import LogoutView
from django.urls import path

from hoardstuff.accounts import views as accounts
from hoardstuff.connections import views as connections
from hoardstuff.exporting import views as exporting
from hoardstuff.groups import views as groups
from hoardstuff.https import views as https
from hoardstuff.importing import views as importing
from hoardstuff.inventory import finding_views as finding
from hoardstuff.inventory import item_views as things
from hoardstuff.inventory import place_views as places
from hoardstuff.inventory import views as inventory
from hoardstuff.siteconfig import views as siteconfig
from hoardstuff.tracking import accounts as links
from hoardstuff.tracking import views as tracking

urlpatterns = [
    path("", inventory.home, name="home"),
    path("search/", finding.search, name="search"),
    path("statistics/", finding.statistics_page, name="statistics"),
    path("collections/new/", inventory.collection_new, name="collection_new"),
    path("collections/<int:pk>/", inventory.collection, name="collection"),
    path("collections/<int:pk>/settings/", inventory.collection_settings, name="collection_settings"),
    path("collections/<int:pk>/sharing/", inventory.collection_sharing, name="collection_sharing"),
    path("collections/<int:pk>/public/", inventory.collection_public, name="collection_public"),
    path("collections/<int:pk>/delete/", inventory.collection_delete, name="collection_delete"),
    path("collections/<int:pk>/export/", exporting.export, name="collection_export"),
    path("export/", exporting.export, name="export"),
    path("export/mine/", exporting.export, {"mine": True}, name="export_mine"),
    path("export/file/", exporting.export_file, name="export_file"),
    path("collections/<int:pk>/add/", inventory.item_find, name="item_find"),
    path("collections/<int:pk>/add/quick/", inventory.item_quick_add, name="item_quick_add"),
    path("collections/<int:pk>/add/form/", inventory.item_new, name="item_new"),
    path("collections/<int:pk>/import/", importing.upload, name="import"),
    path("collections/<int:pk>/import/<uuid:upload>/", importing.check, name="import_check"),
    path("collections/<int:pk>/sync/", links.sync, name="sync"),
    path("collections/<int:pk>/sync/<slug:service>/", links.sync_change, name="sync_change"),
    path("items/<int:pk>/", inventory.item, name="item"),
    path("items/<int:pk>/yours/", tracking.personal, name="personal"),
    path("items/<int:pk>/edit/", inventory.item_edit, name="item_edit"),
    path("items/<int:pk>/delete/", inventory.item_delete, name="item_delete"),
    path("items/<int:pk>/cover/<str:name>", inventory.item_cover, name="item_cover"),
    path("items/<int:pk>/history/", things.item_history, name="item_history"),
    path("items/<int:pk>/restore/", things.item_restore, name="item_restore"),
    path("items/<int:pk>/go-back/", things.item_go_back, name="item_go_back"),
    path("items/<int:pk>/same/", things.item_same, name="item_same"),
    path("items/<int:pk>/refresh/", things.item_refresh, name="item_refresh"),
    path("items/<int:pk>/pictures/", things.picture_add, name="picture_add"),
    path("items/<int:pk>/pictures/<int:picture>/", things.picture_change, name="picture_change"),
    path("places/", places.everywhere, name="places"),
    path("places/<int:pk>/", places.place, name="place"),
    path("places/<int:pk>/edit/", places.place_edit, name="place_edit"),
    path("places/<int:pk>/fill/", places.place_fill, name="place_fill"),
    path("places/<int:pk>/delete/", places.place_delete, name="place_delete"),
    path("types/", inventory.types, name="types"),
    path("types/new/", inventory.type_edit, name="type_new"),
    path("types/<int:pk>/", inventory.type_edit, name="type_edit"),
    path("types/<int:pk>/fields/", inventory.type_fields, name="type_fields"),
    path("types/<int:pk>/delete/", inventory.type_delete, name="type_delete"),
    path("items/<int:pk>/move/", inventory.item_move, name="item_move"),
    path("shared/<str:token>/", inventory.public, name="public"),
    path("shared/<str:token>/<int:pk>/", inventory.public_item, name="public_item"),
    path("shared/<str:token>/<int:pk>/cover/<str:name>", inventory.public_cover, name="public_cover"),
    path("groups/", groups.groups, name="groups"),
    path("groups/<int:pk>/", groups.group, name="group"),
    path("groups/<int:pk>/people/", groups.group_person, name="group_person"),
    path("groups/<int:pk>/answer/", groups.group_answer, name="group_answer"),
    path("groups/<int:pk>/delete/", groups.group_delete, name="group_delete"),
    path("people/", accounts.people, name="people"),
    path("people/<int:pk>/", accounts.person_action, name="person_action"),
    path("keys/", connections.keys, name="keys"),
    path("linked/", links.linked, name="linked"),
    path("linked/finish/", links.link_finish, name="link_finish"),
    path("linked/<slug:service>/", links.link, name="link"),
    path("linked/<slug:service>/unlink/", links.unlink, name="unlink"),
    path("settings/", siteconfig.edit, name="settings"),
    path("settings/https/", https.edit, name="https"),
    path("account/", accounts.account, name="account"),
    path("account/delete/", accounts.account_delete, name="account_delete"),
    path("account/confirm/", accounts.confirm, name="confirm"),
    path("account/authenticator/", accounts.authenticator, name="authenticator"),
    path("account/authenticator/remove/", accounts.authenticator_remove, name="authenticator_remove"),
    path("account/passkeys/new/", accounts.passkey_new, name="passkey_new"),
    path("account/passkeys/new/options/", accounts.passkey_new_options, name="passkey_new_options"),
    path("account/passkeys/<int:pk>/remove/", accounts.passkey_remove, name="passkey_remove"),
    path("account/devices/others/end/", accounts.devices_end, name="devices_end"),
    path("account/devices/<int:pk>/end/", accounts.device_end, name="device_end"),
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
