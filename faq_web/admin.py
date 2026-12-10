"""Регистрация моделей FAQ в административной панели."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import Answer, Question, Section, User


@admin.register(Section)
class SectionAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = ("username", "name", "email", "is_staff", "is_active")
    list_display_links = ("username", "name")
    search_fields = ("username", "name", "email")
    ordering = ("username",)
    fieldsets = DjangoUserAdmin.fieldsets + (
        ("Профиль", {"fields": ("name",)}),
    )
    add_fieldsets = DjangoUserAdmin.add_fieldsets + (
        ("Профиль", {"fields": ("name", "email")}),
    )


class AnswerInline(admin.TabularInline):
    model = Answer
    extra = 1


@admin.register(Question)
class QuestionAdmin(admin.ModelAdmin):
    list_display = ("title", "section", "author", "created_at", "status")
    inlines = (AnswerInline,)
    # Сортировка по дате создания
    ordering = ("-created_at", "-pk")
    # фильтр
    list_filter = ("status", "section")
    # поиск
    search_fields = ("title", "text", "author__name")
    # оптимизация Json (предзагрузка fk в одном запросе)
    list_select_related = ("section", "author")
    actions = ("close_questions",)

    @admin.action(description="Закрыть выбранные вопросы")
    def close_questions(self, request, queryset):
        closed_count = queryset.exclude(
            status=Question.Status.CLOSED
        ).update(status=Question.Status.CLOSED)
        self.message_user(request, f"Закрыто вопросов: {closed_count}.")


@admin.register(Answer)
class AnswerAdmin(admin.ModelAdmin):
    list_display = ("question", "author", "created_at", "text_length")
    search_fields = ("text", "author__name", "question__title")
    list_select_related = ("question", "author")
