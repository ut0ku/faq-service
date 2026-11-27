"""Маршруты страниц вопросов и ответов."""

from django.urls import path

from . import views

# пространство имен
app_name = "faq"

urlpatterns = [
    path("", views.QuestionListView.as_view(), name="list"),
    path("new/", views.QuestionCreateView.as_view(), name="create"),
    path("sections/", views.section_list, name="sections"),
    path("statistics/", views.statistics, name="statistics"),
    path(
        "<slug:slug>/edit/",
        views.QuestionUpdateView.as_view(),
        name="edit",
    ),
    path("<slug:slug>/close/", views.question_close, name="close"),
    # маршрут для отображения деталей вопроса (с конвертером)
    path(
        "<slug:slug>/",
        views.QuestionDetailView.as_view(),
        name="detail",
    ),
]
