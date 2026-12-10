"""Представления сервиса вопросов и ответов."""

from django.contrib.auth.decorators import login_required, permission_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.db import transaction
from django.db.models import Count, F, Prefetch, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.views.decorators.http import require_POST
from django.views.generic import (
    CreateView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)

from faq_service.utils import DataMixin
from models import Answer as DomainAnswer
from models import Question as DomainQuestion
from models import Section as DomainSection
from models import User as DomainUser
from questions import create_answer, create_question

from .forms import (
    AnswerForm,
    CustomUserCreationForm,
    QuestionCreateForm,
    QuestionFilterForm,
    QuestionUpdateForm,
    UserProfileForm,
)
from .models import Answer, Question, Section


def _questions_with_answers():
    return Question.objects.select_related(
        "section",
        "author",
    ).prefetch_related(
        Prefetch(
            "answers",
            queryset=Answer.objects.select_related("author").order_by("pk"),
        )
    )


class QuestionListView(DataMixin, ListView):
    """Показать вопросы с фильтрами, сортировкой и постраничным выводом."""

    model = Question
    paginate_by = 5
    template_name = "faq_web/question_list.html"
    context_object_name = "question_list"
    title_page = "Вопросы"
    # словарь с данными, которые datamixin добавит в контекст шаблона
    extra_context = {
        "page_description": "Вопросы сообщества по тематическим разделам.",
    }

    def get_queryset(self):
        filter_data = self.request.GET.copy()
        filter_data.setdefault("sort", "date")
        self.filter_form = QuestionFilterForm(filter_data)
        self.filter_valid = self.filter_form.is_valid()
        filters = self.filter_form.cleaned_data if self.filter_valid else {}
        self.sort = filters.get("sort") or "date"
        sort_fields = {
            "date": "-created_at",
            "title": "title",
            "section": "section__name",
            "author": "author__name",
        }

        questions = _questions_with_answers().annotate(
            section_name=F("section__name"),
            author_name=F("author__name"),
            answer_count=Count("answers", distinct=True),
        )
        if not self.filter_valid:
            questions = questions.none()
        else:
            question_date = filters.get("date")
            section = filters.get("section")
            author_name = filters.get("author", "")
            search_query = filters.get("q", "")
            if question_date:
                questions = questions.filter(created_at=question_date)
            if section:
                questions = questions.filter(section=section)
            if author_name:
                questions = questions.filter(
                    author__name__icontains=author_name
                )
            if search_query:
                questions = questions.filter(
                    Q(title__icontains=search_query)
                    | Q(text__icontains=search_query)
                    | Q(section__name__icontains=search_query)
                    | Q(author__name__icontains=search_query)
                    | Q(answers__text__icontains=search_query)
                ).distinct()

        return questions.order_by(
            sort_fields.get(self.sort, "-created_at"),
            "pk",
        )

    def paginate_queryset(self, queryset, page_size):
        paginator = self.get_paginator(
            queryset,
            page_size,
            allow_empty_first_page=self.get_allow_empty(),
        )
        page = paginator.get_page(self.request.GET.get(self.page_kwarg))
        return paginator, page, page.object_list, page.has_other_pages()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["filter_form"] = self.filter_form
        context["sort"] = self.sort
        return self.get_mixin_context(context)


@method_decorator(login_required, name="post")
class QuestionDetailView(DataMixin, DetailView):
    """Показать вопрос и ответы, а также обработать отправку ответа."""

    model = Question
    template_name = "faq_web/question_detail.html"
    context_object_name = "question"
    slug_field = "slug"
    slug_url_kwarg = "slug"
    title_page = "Вопрос"

    def get_queryset(self):
        return _questions_with_answers()

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context.setdefault("answers", list(self.object.answers.all()))
        context.setdefault("answer_form", AnswerForm())
        context.setdefault("error", "")
        return self.get_mixin_context(context, title=self.object.title)

    def post(self, request, *args, **kwargs):
        self.object = self.get_object()
        answers = list(self.object.answers.all())
        answer_form = AnswerForm(request.POST)
        error = ""
        if answer_form.is_valid():
            domain_question = DomainQuestion(
                id=self.object.pk,
                section=self.object.section.name,
                title=self.object.title,
                text=self.object.text,
                author=DomainUser(self.object.author.name),
                created_at=self.object.created_at,
                status=self.object.status,
                answers=[
                    DomainAnswer(
                        DomainUser(answer.author.name),
                        answer.text,
                        answer.created_at,
                    )
                    for answer in answers
                ],
            )
            try:
                domain_answer = create_answer(
                    [domain_question],
                    role="user",
                    is_authenticated=True,
                    question_id=self.object.pk,
                    text=answer_form.cleaned_data["text"],
                    author=request.user.name,
                )
            except (LookupError, PermissionError, ValueError) as exception:
                error = str(exception)
            else:
                with transaction.atomic():
                    Answer.objects.create(
                        question=self.object,
                        author=request.user,
                        text=domain_answer.text,
                        created_at=domain_answer.created_at,
                    )
                return redirect("faq:detail", slug=self.object.slug)

        context = self.get_context_data(
            answers=answers,
            answer_form=answer_form,
            error=error,
        )
        return self.render_to_response(context, status=400)


class QuestionCreateView(LoginRequiredMixin, DataMixin, CreateView):
    """Создать вопрос после проверки предметных правил FAQ."""

    model = Question
    form_class = QuestionCreateForm
    template_name = "faq_web/question_create.html"
    context_object_name = "question"
    title_page = "Задать вопрос"

    def form_valid(self, form):
        author = self.request.user
        selected_section = form.cleaned_data["section"]
        domain_section = DomainSection(
            selected_section.name,
            selected_section.is_active,
        )
        try:
            domain_question = create_question(
                [],
                domain_section,
                role="user",
                is_authenticated=self.request.user.is_authenticated,
                title=form.cleaned_data["title"],
                text=form.cleaned_data["text"],
                author=author.name,
            )
        except (PermissionError, ValueError) as exception:
            form.add_error(None, str(exception))
            return self.form_invalid(form)

        with transaction.atomic():
            form.instance.author = author
            form.instance.created_at = domain_question.created_at
            form.instance.status = domain_question.status
            return super().form_valid(form)

    def form_invalid(self, form):
        response = super().form_invalid(form)
        response.status_code = 400
        return response


class QuestionUpdateView(LoginRequiredMixin, DataMixin, UpdateView):
    """Редактировать вопрос, не изменяя его автора."""

    model = Question
    form_class = QuestionUpdateForm
    template_name = "faq_web/question_edit.html"
    context_object_name = "question"
    slug_field = "slug"
    slug_url_kwarg = "slug"
    title_page = "Редактировать вопрос"

    def get_queryset(self):
        return Question.objects.select_related("section", "author").filter(
            author=self.request.user
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return self.get_mixin_context(context, question=self.object)

    def form_invalid(self, form):
        response = super().form_invalid(form)
        response.status_code = 400
        return response


def section_list(request):
    """Показать активные разделы или вопросы выбранного раздела."""
    section_name = request.GET.get("section", "").strip()
    if section_name:
        selected_section = get_object_or_404(Section, name=section_name)
        section_questions = _questions_with_answers().filter(
            section=selected_section
        ).annotate(answer_count=Count("answers", distinct=True))
        sections = []
    else:
        selected_section = None
        section_questions = []
        sections = Section.objects.filter(is_active=True).annotate(
            question_count=Count("questions", distinct=True)
        ).order_by("name")
    return render(
        request,
        "faq_web/section_list.html",
        {
            "sections": sections,
            "selected_section": selected_section,
            "questions": section_questions,
        },
    )


@login_required
@require_POST
@permission_required("faq_web.close_question", raise_exception=True)
def question_close(request, slug: str):
    """Close an open question when the user has moderation permission."""
    question = get_object_or_404(
        Question.objects.open(),
        slug=slug,
    )
    question.status = Question.Status.CLOSED
    question.save(update_fields=["status"])
    return redirect("faq:detail", slug=question.slug)


def statistics(request):
    """Показать агрегированную статистику вопросов и ответов."""
    sections = Section.objects.annotate(
        questions_count=Count("questions", distinct=True),
        answers_count=Count("questions__answers", distinct=True),
    ).order_by("-questions_count", "name").values(
        "name",
        "questions_count",
        "answers_count",
    )
    question_totals = Question.objects.aggregate(
        questions_count=Count("pk"),
        closed_questions=Count("pk", filter=Q(status=Question.Status.CLOSED)),
    )
    question_totals["open_questions"] = Question.objects.open().count()
    answer_totals = Answer.objects.aggregate(answers_count=Count("pk"))
    totals = {**question_totals, **answer_totals}
    return render(
        request,
        "faq_web/statistics.html",
        {"sections": sections, "totals": totals},
    )


class RegisterView(CreateView):
    """Регистрация пользователя."""

    form_class = CustomUserCreationForm
    template_name = "registration/register.html"
    success_url = reverse_lazy("users:register_done")


class RegisterDoneView(TemplateView):
    """Подтверждение успешной регистрации."""

    template_name = "registration/register_done.html"


class ProfileUpdateView(LoginRequiredMixin, UpdateView):
    """Редактирование профиля только текущего пользователя."""

    form_class = UserProfileForm
    template_name = "registration/profile.html"
    success_url = reverse_lazy("users:profile")

    def get_object(self, queryset=None):
        return self.request.user
