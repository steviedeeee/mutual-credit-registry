from __future__ import annotations

from django.urls import path

from . import views

urlpatterns = [
    path("", views.listing_list, name="listing-list"),
    path("new/", views.listing_new, name="listing-new"),
    path("mine/", views.listing_mine, name="listing-mine"),
    path("<uuid:listing_id>/edit/", views.listing_edit, name="listing-edit"),
    path("<uuid:listing_id>/archive/", views.listing_archive, name="listing-archive"),
]
