from django.contrib.auth.views import LogoutView
from django.urls import path

from hoardstuff.accounts import views as accounts
from hoardstuff.groups import views as groups
from hoardstuff.inventory import views as inventory
from hoardstuff.siteconfig import views as siteconfig

urlpatterns = [
    path("", inventory.home, name="home"),
    path("search/", inventory.search, name="search"),
    path("collections/new/", inventory.collection_new, name="collection_new"),
    path("collections/<int:pk>/", inventory.collection, name="collection"),
    path("collections/<int:pk>/settings/", inventory.collection_settings, name="collection_settings"),
    path("collections/<int:pk>/sharing/", inventory.collection_sharing, name="collection_sharing"),
    path("collections/<int:pk>/public/", inventory.collection_public, name="collection_public"),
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
    path("items/<int:pk>/move/", inventory.item_move, name="item_move"),
    path("shared/<str:token>/", inventory.public, name="public"),
    path("shared/<str:token>/<int:pk>/", inventory.public_item, name="public_item"),
    path("shared/<str:token>/<int:pk>/cover/<str:name>", inventory.public_cover, name="public_cover"),
    path("groups/", groups.groups, name="groups"),
    path("groups/<int:pk>/", groups.group, name="group"),
    path("groups/<int:pk>/people/", groups.group_person, name="group_person"),
    path("groups/<int:pk>/delete/", groups.group_delete, name="group_delete"),
    path("people/", accounts.people, name="people"),
    path("people/<int:pk>/", accounts.person_action, name="person_action"),
    path("settings/", siteconfig.edit, name="settings"),
    path("account/", accounts.account, name="account"),
    path("login/", accounts.SignIn.as_view(), name="login"),
    path("logout/", LogoutView.as_view(), name="logout"),
    path("setup/", accounts.setup, name="setup"),
    path("signup/", accounts.signup, name="signup"),
    path("welcome/<str:uid>/<str:token>/", accounts.welcome, name="welcome"),
    path("health/", inventory.health, name="health"),
]
