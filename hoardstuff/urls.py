from django.contrib.auth.views import LogoutView
from django.urls import path

from hoardstuff import languages
from hoardstuff.accounts import views as accounts
from hoardstuff.api import doors
from hoardstuff.api import views as programs
from hoardstuff.backups import views as backups
from hoardstuff.bundles import views as bundles
from hoardstuff.connections import views as connections
from hoardstuff.exporting import views as exporting
from hoardstuff.files import views as files
from hoardstuff.groups import looking_after_views as looking_after
from hoardstuff.groups import views as groups
from hoardstuff.health import health
from hoardstuff.https import views as https
from hoardstuff.importing import restoring_views as restoring
from hoardstuff.importing import views as importing
from hoardstuff.inventory import adding_views as adding
from hoardstuff.inventory import addition_views as adding_to
from hoardstuff.inventory import art_views as art
from hoardstuff.inventory import by_camera, labels, report
from hoardstuff.inventory import finding_views as finding
from hoardstuff.inventory import history_views as history
from hoardstuff.inventory import home_views as first
from hoardstuff.inventory import item_page as thing
from hoardstuff.inventory import item_views as things
from hoardstuff.inventory import moving_views as moving
from hoardstuff.inventory import parting_views as parting
from hoardstuff.inventory import photo_views as photos
from hoardstuff.inventory import picture_views as pictures
from hoardstuff.inventory import place_views as places
from hoardstuff.inventory import removing_views as removing
from hoardstuff.inventory import scanning_views as scanning
from hoardstuff.inventory import series_views as series
from hoardstuff.inventory import settings_views as setting
from hoardstuff.inventory import several_views as several
from hoardstuff.inventory import shelf_views as shelf
from hoardstuff.inventory import tag_views as tagging
from hoardstuff.inventory import type_views as types
from hoardstuff.lending import views as lending
from hoardstuff.lists import views as lists
from hoardstuff.mail import views as mail
from hoardstuff.market import views as market
from hoardstuff.notices import views as notices
from hoardstuff.phone import views as phone
from hoardstuff.plugins import pages as plugins
from hoardstuff.seeing import views as seeing
from hoardstuff.setup import views as setup
from hoardstuff.siteconfig import views as siteconfig
from hoardstuff.sso import views as sso
from hoardstuff.tracking import accounts as links
from hoardstuff.tracking import views as tracking
from hoardstuff.wishes import views as wishes

urlpatterns = [
    path("", first.home, name="home"),
    path("arrange/", first.arrange, name="home_arrange"),
    path("scan/", phone.scan, name="scan"),
    path("scan/add/", scanning.scan_add, name="scan_add"),
    path("scan/add/photo/<int:pk>/", scanning.scan_photo, name="scan_photo"),
    path("scan/refuse/", scanning.scan_refuse, name="scan_refuse"),
    path("scan/seen/<slug:plugin>/", by_camera.seen, name="camera_seen"),
    path("scan/put/", tagging.put, name="tag_put"),
    path("search/", finding.search, name="search"),
    path("search/pictures/", seeing.pictures, name="search_pictures"),
    path("search/pick/", finding.pick, name="pick"),
    path("matching/", finding.matching, name="matching"),
    path("search/list/", lists.search_to_list, name="search_to_list"),
    path("several/", several.pick, name="several"),
    path("several/change/", several.change, name="several_change"),
    path("statistics/", finding.statistics_page, name="statistics"),
    path("report/", report.report, name="report"),
    path("collections/new/", setting.collection_new, name="collection_new"),
    path("collections/<int:pk>/", shelf.collection, name="collection"),
    path("collections/<int:pk>/missing/", series.missing_page, name="missing"),
    path("collections/<int:pk>/series/", series.series_page, name="series"),
    path("collections/<int:pk>/series/change/", series.series_change, name="series_change"),
    path("collections/<int:pk>/into/<int:bundle>/", bundles.put, name="bundle_put"),
    path("collections/<int:pk>/settings/", setting.collection_settings, name="collection_settings"),
    path("collections/<int:pk>/sharing/", setting.collection_sharing, name="collection_sharing"),
    path("collections/<int:pk>/public/", setting.collection_public, name="collection_public"),
    path("collections/<int:pk>/leave/", parting.collection_leave, name="collection_leave"),
    path("collections/<int:pk>/delete/", setting.collection_delete, name="collection_delete"),
    path("collections/<int:pk>/put-back/", removing.collection_put_back, name="collection_put_back"),
    path("collections/<int:pk>/erase/", removing.collection_erase, name="collection_erase"),
    path("changes/", history.changes, name="changes"),
    path("changes/<int:pk>/", history.change, name="change"),
    path("changes/<int:pk>/undo/", history.undo, name="undo"),
    path("changes/<int:pk>/undo/one/", history.undo_one, name="change_undo_one"),
    path("removed/", removing.bin_page, name="bin"),
    path("removed/put-back/", several.put_back, name="several_put_back"),
    path("removed/let-go/", removing.let_go_page, name="let_go"),
    path("collections/<int:pk>/export/", exporting.export, name="collection_export"),
    path("export/", exporting.export, name="export"),
    path("export/mine/", exporting.export, {"mine": True}, name="export_mine"),
    path("export/file/", exporting.export_file, name="export_file"),
    path("export/everything/", exporting.export_everything, name="export_everything"),
    path("export/back/", restoring.bring_back, name="bring_back"),
    path("export/back/<uuid:pk>/", restoring.bring_back_check, name="bring_back_check"),
    path("collections/<int:pk>/add/", adding.item_find, name="item_find"),
    path("collections/<int:pk>/add/quick/", adding.item_quick_add, name="item_quick_add"),
    path("collections/<int:pk>/add/form/", adding.item_new, name="item_new"),
    path("collections/<int:pk>/import/", importing.upload, name="import"),
    path("collections/<int:pk>/import/<uuid:upload>/", importing.check, name="import_check"),
    path("collections/<int:pk>/sync/", links.sync, name="sync"),
    path("collections/<int:pk>/sync/<slug:service>/", links.sync_change, name="sync_change"),
    path("items/<int:pk>/", thing.item, name="item"),
    path("items/<int:pk>/lists/", lists.item_lists, name="item_lists"),
    path("items/<int:pk>/into/", bundles.item_into, name="item_into"),
    path("items/<int:pk>/yours/", tracking.personal, name="personal"),
    path("items/<int:pk>/edit/", things.item_edit, name="item_edit"),
    path("items/<int:pk>/remove/", removing.item_remove, name="item_remove"),
    path("items/<int:pk>/put-back/", removing.item_put_back, name="item_put_back"),
    path("items/<int:pk>/delete/", removing.item_delete, name="item_delete"),
    path("items/<int:pk>/cover/<str:name>", pictures.item_cover, name="item_cover"),
    path("items/<int:pk>/history/", history.item_history, name="item_history"),
    path("items/<int:pk>/restore/", history.item_restore, name="item_restore"),
    path("items/<int:pk>/go-back/", things.item_go_back, name="item_go_back"),
    path("items/<int:pk>/same/", things.item_same, name="item_same"),
    path("items/<int:pk>/contents/", things.item_contents, name="item_contents"),
    path("items/<int:pk>/additions/", adding_to.item_additions, name="item_additions"),
    path("items/<int:pk>/additions/change/", adding_to.additions_change, name="additions_change"),
    path("items/<int:pk>/goes-with/", adding_to.item_goes_with, name="item_goes_with"),
    path("items/<int:pk>/out/", things.item_out, name="item_out"),
    path("items/<int:pk>/one-more/", things.item_one_more, name="item_one_more"),
    path("items/<int:pk>/apart/", things.item_apart, name="item_apart"),
    path("items/<int:pk>/spread/", things.item_spread, name="item_spread"),
    path("items/<int:pk>/place/", things.item_place, name="item_place"),
    path("items/<int:pk>/photo/", photos.copy_photo, name="copy_photo"),
    path("items/<int:pk>/together/", things.item_join, name="item_join"),
    path("items/<int:pk>/refresh/", things.item_refresh, name="item_refresh"),
    path("items/<int:pk>/waiting/", things.item_waiting, name="item_waiting"),
    path("items/<int:pk>/price/", things.item_price, name="item_price"),
    path("items/<int:pk>/price/coming/", things.item_price_coming, name="item_price_coming"),
    path("items/<int:pk>/spine/", things.item_spine, name="item_spine"),
    path("items/<int:pk>/spine/<int:picture>/", things.spine_cut, name="spine_cut"),
    path("items/<int:pk>/pictures/<int:picture>/cut/", art.art_cut, name="art_cut"),
    path("items/<int:pk>/pictures/", things.picture_add, name="picture_add"),
    path("items/<int:pk>/pictures/<int:picture>/", things.picture_change, name="picture_change"),
    path("items/<int:pk>/tags/", tagging.item_tags, name="item_tags"),
    path("items/<int:pk>/keywords/", seeing.item_keywords, name="item_keywords"),
    path("items/<int:pk>/files/", files.add, name="file_add"),
    path("items/<int:pk>/files/<int:file>/", files.change, name="file_change"),
    path("items/<int:pk>/files/<int:file>.<slug:kind>", files.open_file, name="file"),
    path("places/", places.everywhere, name="places"),
    path("places/new/", places.place_new, name="place_new"),
    path("places/labels/", labels.labels, name="labels"),
    path("places/labels/things/", tagging.label_things, name="label_things"),
    path("at/<slug:code>", places.at, name="at"),
    path("places/<int:pk>/", places.place, name="place"),
    path("places/<int:pk>/edit/", places.place_edit, name="place_edit"),
    path("places/<int:pk>/scan/", moving.place_scan, name="place_scan"),
    path("places/<int:pk>/tags/", tagging.place_tags, name="place_tags"),
    path("places/<int:pk>/fill/", places.place_fill, name="place_fill"),
    path("places/<int:pk>/delete/", places.place_delete, name="place_delete"),
    path("types/", types.types, name="types"),
    path("types/new/", types.type_edit, name="type_new"),
    path("types/<int:pk>/", types.type_edit, name="type_edit"),
    path("types/<int:pk>/fields/", types.type_fields, name="type_fields"),
    path("types/<int:pk>/delete/", types.type_delete, name="type_delete"),
    path("items/<int:pk>/move/", things.item_move, name="item_move"),
    path("items/<int:pk>/lend/", lending.item_lend, name="item_lend"),
    path("items/<int:pk>/ask/", lending.item_ask, name="item_ask"),
    path("loans/", lending.loans, name="loans"),
    path("loans/past/", lending.past, name="loans_past"),
    path("loans/<int:pk>/", lending.loan_edit, name="loan"),
    path("loans/<int:pk>/back/", lending.loan_back, name="loan_back"),
    path("loans/<int:pk>/delete/", lending.loan_delete, name="loan_delete"),
    path("loans/requests/<int:pk>/", lending.request_answer, name="request_answer"),
    path("lists/", lists.lists, name="lists"),
    path("lists/<int:pk>/", lists.one, name="list"),
    path("lists/<int:pk>/settings/", lists.list_settings, name="list_settings"),
    path("lists/<int:pk>/sharing/", lists.list_sharing, name="list_sharing"),
    path("lists/<int:pk>/public/", lists.list_public, name="list_public"),
    path("lists/<int:pk>/delete/", lists.list_delete, name="list_delete"),
    path("lists/<int:pk>/things/<int:item>/", lists.list_item, name="list_item"),
    path("lists/<int:pk>/things/<int:item>/out/", lists.list_out, name="list_out"),
    path("lists/<int:pk>/things/<int:item>/cover/<str:name>", lists.list_cover, name="list_cover"),
    path("wishes/", wishes.index, name="wishes"),
    path("wishes/new/", wishes.start, name="wish_start"),
    path("wishes/<int:pk>/", wishes.one, name="wish_list"),
    path("wishes/<int:pk>/settings/", wishes.settings, name="wish_list_settings"),
    path("wishes/<int:pk>/sharing/", wishes.sharing, name="wish_list_sharing"),
    path("wishes/<int:pk>/public/", wishes.public_link, name="wish_list_public"),
    path("wishes/<int:pk>/delete/", wishes.delete, name="wish_list_delete"),
    path("wishes/<int:pk>/add/", wishes.add, name="wish_add"),
    path("wishes/<int:pk>/add/form/", wishes.edit, name="wish_new"),
    path("wishes/<int:pk>/things/<int:wish>/", wishes.edit, name="wish_edit"),
    path("wishes/<int:pk>/things/<int:wish>/got/", wishes.got, name="wish_got"),
    path("wishes/<int:pk>/things/<int:wish>/delete/", wishes.wish_delete, name="wish_delete"),
    path("wishes/<int:pk>/things/<int:wish>/links/", wishes.links, name="wish_links"),
    path("wishes/<int:pk>/things/<int:wish>/gift/", wishes.gift, name="wish_gift"),
    path("wishes/<int:pk>/things/<int:wish>/cover/<str:name>", wishes.cover, name="wish_cover"),
    path("shared/wishes/<str:token>/", wishes.public, name="public_wishes"),
    path("shared/wishes/<str:token>/<int:wish>/gift/", wishes.public_gift, name="public_gift"),
    path("shared/wishes/<str:token>/<int:wish>/cover/<str:name>", wishes.public_cover, name="public_wish_cover"),
    path("shared/list/<str:token>/", lists.public_list, name="public_list"),
    path("shared/list/<str:token>/<int:item>/", lists.public_list_item, name="public_list_item"),
    path("shared/list/<str:token>/<int:item>/cover/<str:name>", lists.public_list_cover, name="public_list_cover"),
    path("shared/<str:token>/", shelf.public, name="public"),
    path("shared/<str:token>/<int:pk>/", thing.public_item, name="public_item"),
    path("shared/<str:token>/<int:pk>/cover/<str:name>", pictures.public_cover, name="public_cover"),
    path("groups/", groups.groups, name="groups"),
    path("groups/<int:pk>/", groups.group, name="group"),
    path("groups/<int:pk>/people/", groups.group_person, name="group_person"),
    path("groups/<int:pk>/answer/", groups.group_answer, name="group_answer"),
    path("groups/<int:pk>/leave/", groups.group_leave, name="group_leave"),
    path("groups/<int:pk>/delete/", groups.group_delete, name="group_delete"),
    path("groups/<int:pk>/looked-after/", looking_after.kept_add, name="kept_add"),
    path("looked-after/<int:pk>/", looking_after.kept, name="kept"),
    path("looked-after/<int:pk>/sign-in/", looking_after.kept_open, name="kept_open"),
    path("looked-after/<int:pk>/delete/", looking_after.kept_delete, name="kept_delete"),
    path("people/", accounts.people, name="people"),
    path("people/<int:pk>/", accounts.person_action, name="person_action"),
    path("people/<int:pk>/delete/", accounts.person_delete, name="person_delete"),
    path("sources/", connections.sources, name="sources"),
    path("linked/", links.linked, name="linked"),
    path("linked/finish/", links.link_finish, name="link_finish"),
    path("linked/back/", links.link_back, name="link_back"),
    path("linked/<slug:service>/", links.link, name="link"),
    path("linked/<slug:service>/unlink/", links.unlink, name="unlink"),
    path("settings/", siteconfig.edit, name="settings"),
    path("settings/look/", siteconfig.look, name="look"),
    path("settings/marketplace/", market.every, name="packages"),
    path("settings/marketplace/wait/", market.wait, name="packages_wait"),
    path("settings/marketplace/look/", market.look, name="packages_look"),
    path("settings/marketplace/update/", market.update_all, name="packages_update"),
    path("settings/marketplace/add/", market.add, name="package_add"),
    path("settings/marketplace/several/", market.several, name="packages_several"),
    path("settings/marketplace/types/<int:pk>/", market.own_type, name="packages_type"),
    path("settings/marketplace/<slug:key>/", market.one, name="package"),
    path("settings/marketplace/<slug:key>/change/", market.change, name="package_change"),
    path("settings/database/", siteconfig.database, name="database"),
    path("site/<slug:name>.png", siteconfig.logo, name="logo"),
    path("settings/backups/", backups.backups, name="backups"),
    path("settings/backups/send/", backups.send, name="backup_send"),
    path("settings/backups/restore/", backups.restore, name="backup_restore"),
    path("settings/backups/<slug:name>/", backups.download, name="backup_download"),
    path("settings/keywords/", seeing.settings, name="keywords"),
    path("settings/email/", mail.edit, name="mail"),
    path("settings/email/google/", mail.google_start, name="mail_google"),
    path("settings/email/google/back/", mail.google_back, name="mail_google_back"),
    path("settings/https/", https.edit, name="https"),
    path("settings/sign-in/", sso.settings, name="sso_settings"),
    path("account/", accounts.account, name="account"),
    path("account/programs/new/", programs.token_new, name="token_new"),
    path("account/programs/<int:pk>/remove/", programs.token_remove, name="token_remove"),
    path("account/email/", accounts.account_email, name="account_email"),
    path("account/email/needed/", accounts.address_needed, name="address_needed"),
    path("account/email/<str:token>/", accounts.email_confirm, name="email_confirm"),
    path("account/emails/", notices.choose, name="account_emails"),
    path("account/delete/", accounts.account_delete, name="account_delete"),
    path("account/confirm/", accounts.confirm, name="confirm"),
    path("account/two-step/", accounts.two_step_needed, name="two_step_needed"),
    path("account/authenticator/", accounts.authenticator, name="authenticator"),
    path("account/authenticator/remove/", accounts.authenticator_remove, name="authenticator_remove"),
    path("account/passkeys/new/", accounts.passkey_new, name="passkey_new"),
    path("account/passkeys/new/options/", accounts.passkey_new_options, name="passkey_new_options"),
    path("account/passkeys/<int:pk>/remove/", accounts.passkey_remove, name="passkey_remove"),
    path("account/devices/others/end/", accounts.devices_end, name="devices_end"),
    path("account/devices/<int:pk>/end/", accounts.device_end, name="device_end"),
    path("account/recovery-codes/", accounts.recovery_codes, name="recovery_codes"),
    path("login/", accounts.SignIn.as_view(), name="login"),
    path("login/forgot/", accounts.forgot, name="forgot"),
    path("login/check/", accounts.login_check, name="login_check"),
    path("login/passkey/", accounts.passkey_use, name="passkey_use"),
    path("login/passkey/options/", accounts.passkey_options, name="passkey_options"),
    path("login/with/<slug:service>/", sso.start, name="sso_start"),
    path("login/with/<slug:service>/back/", sso.back, name="sso_back"),
    path("login/new/", sso.new, name="sso_new"),
    path("account/link/", sso.link, name="sso_link"),
    path("account/link/<int:pk>/remove/", sso.unlink, name="sso_unlink"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("setup/", setup.start, name="setup"),
    path("setup/database/", setup.database, name="setup_database"),
    path("setup/database/<slug:kind>/", setup.other_database, name="setup_other_database"),
    path("setup/server/", setup.server, name="setup_server"),
    path("setup/collect/", setup.choose_packages, name="setup_packages"),
    path("setup/account/", setup.account, name="setup_account"),
    path("setup/ready/", setup.ready, name="setup_ready"),
    path("signup/", accounts.signup, name="signup"),
    path("welcome/<str:uid>/<str:token>/", accounts.welcome, name="welcome"),
    path("words/<str:language>.js", languages.words, name="words"),
    path("offline/", phone.offline, name="offline"),
    path("offline/copy/", phone.offline_copy, name="offline_copy"),
    path("worker.js", phone.worker, name="worker"),
    path("app.webmanifest", phone.manifest, name="manifest"),
    *doors.addresses(),
    path("health/", health, name="health"),
    path("plugins/<slug:plugin>/<slug:mark>/<str:name>", plugins.file, name="plugin_file"),
    # Last, so that no plugin can stand in for one of our own pages.
    path("collections/<int:pk>/<slug:plugin>/<path:rest>", plugins.page, name="plugin_page"),
]
