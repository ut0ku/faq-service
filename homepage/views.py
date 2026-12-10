"""Представления главной страницы и ошибки 404."""

from django.shortcuts import render
from django.views.generic import TemplateView

from faq_service.utils import DataMixin
from faq_web.models import Question, Section


class HomePageView(DataMixin, TemplateView):
    """Показать главную страницу с краткой информацией о FAQ."""

    template_name = "homepage/index.html"
    title_page = "Главная"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return self.get_mixin_context(
            context,
            section_count=Section.objects.count(),
            question_count=Question.objects.count(),
        )


def page_not_found(request, exception):
    """Показать общую страницу ошибки 404."""
    return render(request, "404.html", status=404)
