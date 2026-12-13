"""Admin registrations for the bulletin board."""

from __future__ import annotations

from django.contrib import admin

from .models import Announcement, Listing, ListingCategory


@admin.register(ListingCategory)
class ListingCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "sort_order")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(Listing)
class ListingAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "author", "category", "published_on", "expires_on")
    list_filter = ("kind", "status", "category")
    search_fields = ("title", "body")
    date_hierarchy = "published_on"


@admin.register(Announcement)
class AnnouncementAdmin(admin.ModelAdmin):
    list_display = ("title", "published_on", "author")
    search_fields = ("title", "body")
