"""Корневые маршруты Django-проекта FAQ Service."""

from django.contrib import admin
from django.conf import settings
from django.conf.urls.static import static
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("homepage.urls")),
    path("users/", include("faq_web.auth_urls")),
    # подключение приложения faq_web
    path("faq/", include("faq_web.urls")),
]

handler404 = "homepage.views.page_not_found"

if settings.DEBUG:
    urlpatterns += [
        path("__debug__/", include("debug_toolbar.urls")),
    ] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
