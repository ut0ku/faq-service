"""Проверки страниц Django-приложения FAQ."""

from io import BytesIO
from email import message_from_bytes
from email.header import decode_header, make_header
from pathlib import Path
import random
import re
import tempfile
from datetime import date, timedelta
from unittest.mock import patch
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group, Permission
from django.contrib.auth import authenticate
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import resolve, reverse
from django.views.generic import (
    CreateView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)
from django.utils import timezone
from PIL import Image

from faq_web.models import (
    Answer,
    Question,
    Section,
    User,
    default_close_date,
)
from faq_service.utils import DataMixin
from storage import load_data


class FaqPagesTests(TestCase):
    """Проверить ORM-модели и основные маршруты FAQ."""

    @classmethod
    def setUpTestData(cls):
        sections, questions = load_data(
            settings.BASE_DIR / "data" / "faq.json"
        )
        section_models = {
            section.name: Section.objects.create(
                name=section.name,
                is_active=section.is_active,
            )
            for section in sections
        }
        user_names = {
            question.author.name
            for question in questions
        }
        user_names.update(
            answer.author.name
            for question in questions
            for answer in question.answers
        )
        users = {
            name: User.objects.create_user(
                username=name,
                name=name,
                password="test-password",
            )
            for name in user_names
        }
        for question in questions:
            question_model = Question.objects.create(
                pk=question.id,
                section=section_models[question.section],
                author=users[question.author.name],
                title=question.title,
                text=question.text,
                created_at=question.created_at,
                status=question.status,
            )
            Answer.objects.bulk_create(
                [
                    Answer(
                        question=question_model,
                        author=users[answer.author.name],
                        text=answer.text,
                        created_at=answer.created_at,
                    )
                    for answer in question.answers
                ]
            )

    def setUp(self):
        self.client = Client()

    def test_homepage_shows_service_summary(self):
        response = self.client.get("/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["title"], "Главная")
        self.assertContains(response, "Сервис вопросов и ответов")
        self.assertContains(response, "Перейти к вопросам")

    def test_authentication_pages_and_login_required_views(self):
        login_response = self.client.get(reverse("users:login"))
        self.assertEqual(login_response.status_code, 200)
        self.assertEqual(
            self.client.get(reverse("users:register")).status_code,
            200,
        )
        self.assertEqual(
            self.client.get(reverse("users:password_reset")).status_code,
            200,
        )
        for url in (
            reverse("users:profile"),
            reverse("users:password_change"),
            reverse("faq:create"),
        ):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("users:login"), response.url)

    def test_registration_login_and_post_logout(self):
        response = self.client.post(
            reverse("users:register"),
            {
                "username": "new_faq_user",
                "name": "Новый участник",
                "email": "new-faq-user@example.com",
                "password1": "Strong-test-password-903!",
                "password2": "Strong-test-password-903!",
            },
        )

        self.assertRedirects(response, reverse("users:register_done"))
        user = get_user_model().objects.get(username="new_faq_user")
        self.assertTrue(user.check_password("Strong-test-password-903!"))
        self.assertTrue(user.is_active)

        response = self.client.post(
            reverse("users:login"),
            {
                "username": "new_faq_user",
                "password": "Strong-test-password-903!",
            },
        )
        self.assertRedirects(response, reverse("homepage:index"))
        self.assertTrue(authenticate(
            username="new_faq_user",
            password="Strong-test-password-903!",
        ))
        self.assertContains(self.client.get("/"), "Новый участник")

        response = self.client.post(reverse("users:logout"))
        self.assertRedirects(response, reverse("homepage:index"))
        self.assertNotContains(self.client.get("/"), "Новый участник")

    def test_profile_only_updates_display_name_and_email(self):
        user = User.objects.get(username="ivan_petrov")
        self.client.force_login(user)

        response = self.client.get(reverse("users:profile"))
        self.assertContains(response, 'id="profile-username"')
        self.assertContains(response, 'value="ivan_petrov"')
        self.assertNotIn("username", response.context["form"].fields)

        response = self.client.post(
            reverse("users:profile"),
            {
                "username": "changed_login",
                "name": "Новое имя",
                "email": "updated@example.com",
            },
        )
        self.assertRedirects(response, reverse("users:profile"))
        user.refresh_from_db()
        self.assertEqual(user.username, "ivan_petrov")
        self.assertEqual(user.name, "Новое имя")
        self.assertEqual(user.email, "updated@example.com")

    def test_password_change_requires_login_and_updates_password(self):
        user = User.objects.get(username="ivan_petrov")
        response = self.client.get(reverse("users:password_change"))
        self.assertEqual(response.status_code, 302)

        self.client.force_login(user)
        response = self.client.post(
            reverse("users:password_change"),
            {
                "old_password": "test-password",
                "new_password1": "Changed-test-password-904!",
                "new_password2": "Changed-test-password-904!",
            },
        )
        self.assertRedirects(
            response,
            reverse("users:password_change_done"),
        )
        user.refresh_from_db()
        self.assertTrue(user.check_password("Changed-test-password-904!"))

    def test_password_reset_email_uses_file_backend(self):
        user = User.objects.get(username="ivan_petrov")
        user.email = "ivan@example.com"
        user.save(update_fields=["email"])
        self.assertTrue(user.is_active)
        self.assertTrue(user.has_usable_password())

        with tempfile.TemporaryDirectory() as email_dir:
            with override_settings(
                EMAIL_BACKEND=(
                    "django.core.mail.backends.filebased.EmailBackend"
                ),
                EMAIL_FILE_PATH=email_dir,
            ):
                response = self.client.post(
                    reverse("users:password_reset"),
                    {"email": user.email},
                )
                self.assertRedirects(
                    response,
                    reverse("users:password_reset_done"),
                )
                email_files = list(Path(email_dir).iterdir())
                email_message = message_from_bytes(
                    email_files[0].read_bytes()
                )

        self.assertEqual(len(email_files), 1)
        subject = str(
            make_header(decode_header(email_message["Subject"]))
        )
        self.assertEqual(subject, "Восстановление пароля FAQ Service")
        email_body = email_message.get_payload(decode=True).decode("utf-8")
        self.assertIn("сброс пароля", email_body)
        reset_url = re.search(
            r"http://\S+/users/password-reset/\S+",
            email_body,
        )
        self.assertIsNotNone(reset_url)
        reset_path = urlparse(reset_url.group()).path
        response = self.client.get(reset_path, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["validlink"])
        reset_path = response.request["PATH_INFO"]
        response = self.client.post(
            reset_path,
            {
                "new_password1": "Reset-test-password-905!",
                "new_password2": "Reset-test-password-905!",
            },
        )
        self.assertRedirects(
            response,
            reverse("users:password_reset_complete"),
        )
        user.refresh_from_db()
        self.assertTrue(user.check_password("Reset-test-password-905!"))

    def test_homepage_summary_uses_database_counts(self):
        question = Question.objects.get(pk=1)
        Question.objects.create(
            section=question.section,
            author=question.author,
            title="Вопрос только в базе данных",
            text="Проверка счётчика главной страницы",
        )
        Section.objects.create(name="Новый раздел в базе данных")

        response = self.client.get("/")

        self.assertEqual(
            response.context["question_count"],
            Question.objects.count(),
        )
        self.assertEqual(
            response.context["section_count"],
            Section.objects.count(),
        )

    def test_main_pages_use_class_based_views_and_data_mixin(self):
        view_types = (
            ("/", TemplateView),
            ("/faq/", ListView),
            ("/faq/new/", CreateView),
            ("/faq/questions/", DetailView),
            ("/faq/questions/edit/", UpdateView),
        )
        for path, view_type in view_types:
            with self.subTest(path=path):
                view_class = resolve(path).func.view_class
                self.assertTrue(issubclass(view_class, view_type))
                self.assertTrue(issubclass(view_class, DataMixin))

    def test_question_list_links_to_dynamic_detail_pages(self):
        response = self.client.get("/faq/")
        question = Question.objects.get(pk=1)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Как преобразовать строку в число?")
        self.assertContains(response, f'href="{question.get_absolute_url()}"')

    def test_question_slugs_are_unique_and_open_their_detail_pages(self):
        question = Question.objects.get(pk=1)
        duplicate = Question.objects.create(
            section=question.section,
            author=question.author,
            title=question.title,
            text="Похожий вопрос",
        )

        self.assertNotEqual(question.slug, duplicate.slug)
        self.assertEqual(duplicate.status, Question.Status.OPEN)
        self.assertEqual(
            self.client.get(question.get_absolute_url()).status_code,
            200,
        )

    @patch(
        "faq_web.models.timezone.localdate",
        return_value=date(2026, 1, 31),
    )
    def test_default_question_close_date_is_one_calendar_month_later(
        self,
        _mock_localdate,
    ):
        self.assertEqual(default_close_date(), date(2026, 2, 28))

    def test_create_question_form_prefills_default_close_date(self):
        self.client.force_login(User.objects.get(username="ivan_petrov"))
        response = self.client.get("/faq/new/")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.context["form"]["close_at"].value(),
            default_close_date(),
        )

    def test_expired_open_questions_close_on_the_next_faq_request(self):
        expired_question = Question.objects.get(pk=2)
        expired_question.close_at = timezone.localdate() - timedelta(days=1)
        expired_question.save(update_fields=["close_at"])
        closing_today_question = Question.objects.get(pk=4)
        closing_today_question.close_at = timezone.localdate()
        closing_today_question.save(update_fields=["close_at"])

        response = self.client.get("/faq/")

        self.assertEqual(response.status_code, 200)
        expired_question.refresh_from_db()
        closing_today_question.refresh_from_db()
        self.assertEqual(expired_question.status, Question.Status.CLOSED)
        self.assertEqual(closing_today_question.status, Question.Status.OPEN)

    def test_question_list_can_filter_by_creation_date(self):
        response = self.client.get("/faq/", {"date": "2026-10-01"})

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Python · ivan_petrov")
        self.assertNotContains(response, "Как преобразовать строку в число?")

    def test_question_list_filters_by_section_author_and_search(self):
        response = self.client.get(
            "/faq/",
            {
                "date": "2026-10-01",
                "section": "Python",
                "author": "ivan",
                "q": "Python",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Python · ivan_petrov")
        self.assertNotContains(response, "Как преобразовать строку в число?")

    def test_question_list_sorts_and_handles_invalid_parameters(self):
        response = self.client.get("/faq/", {"sort": "title"})

        self.assertEqual(response.context["question_list"][0].pk, 3)
        author_sorted = self.client.get("/faq/", {"sort": "author"})
        author_names = [
            question.author.name
            for question in author_sorted.context["question_list"]
        ]
        self.assertEqual(author_names, sorted(author_names))
        invalid_sort = self.client.get("/faq/", {"sort": "not-a-field"})
        self.assertEqual(invalid_sort.context["sort"], "date")
        self.assertIn("sort", invalid_sort.context["filter_form"].errors)
        invalid_date = self.client.get("/faq/", {"date": "not-a-date"})
        self.assertContains(invalid_date, "Укажите корректную дату.")
        self.assertContains(invalid_date, "Пока нет вопросов.")
        invalid_section = self.client.get(
            "/faq/",
            {"section": "Несуществующий раздел"},
        )
        self.assertEqual(invalid_section.status_code, 200)
        self.assertIn("section", invalid_section.context["filter_form"].errors)

    def test_pagination_keeps_filters_and_sorting(self):
        author = User.objects.get(name="ivan_petrov")
        section = Section.objects.get(name="Python")
        for number in range(6):
            Question.objects.create(
                section=section,
                author=author,
                title=f"Дополнительный вопрос {number}",
                text="Тестовый текст",
                created_at="2026-10-11",
            )

        response = self.client.get(
            "/faq/",
            {
                "section": "Python",
                "author": "ivan",
                "sort": "title",
                "page": "2",
            },
        )

        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertContains(
            response,
            'href="?section=Python&amp;author=ivan&amp;sort=title&amp;page=1"',
        )
        invalid_page = self.client.get("/faq/", {"page": "abc"})
        self.assertEqual(invalid_page.context["page_obj"].number, 1)

    def test_question_detail_shows_answers(self):
        question = Question.objects.get(pk=1)
        response = self.client.get(question.get_absolute_url())

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Как из str получить int?")
        self.assertContains(response, "Используйте функцию int()")

    def test_section_page_lists_sections_and_questions(self):
        sections_response = self.client.get("/faq/sections/")

        self.assertEqual(sections_response.status_code, 200)
        self.assertContains(sections_response, "Тематические разделы")
        self.assertContains(
            sections_response,
            'href="/faq/sections/?section=Python"',
        )

        questions_response = self.client.get(
            "/faq/sections/",
            {"section": "Python"},
        )
        self.assertEqual(questions_response.status_code, 200)
        self.assertContains(
            questions_response,
            "Вопросы раздела «Python»",
        )
        self.assertContains(
            questions_response,
            "Как преобразовать строку в число?",
        )

    def test_section_page_handles_empty_sections(self):
        Section.objects.create(name="Новый раздел")

        response = self.client.get(
            "/faq/sections/",
            {"section": "Новый раздел"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "В этом разделе пока нет вопросов.")

    def test_sections_and_statistics_are_public_for_guest_and_user(self):
        authenticated_client = Client()
        authenticated_client.force_login(
            User.objects.get(username="ivan_petrov")
        )
        public_urls = (
            reverse("faq:sections"),
            reverse("faq:statistics"),
        )

        for url in public_urls:
            with self.subTest(url=url, visitor="guest"):
                self.assertEqual(Client().get(url).status_code, 200)
            with self.subTest(url=url, visitor="authenticated"):
                self.assertEqual(
                    authenticated_client.get(url).status_code,
                    200,
                )

    def test_models_expose_related_objects_and_reverse_relations(self):
        question = Question.objects.select_related(
            "section",
            "author",
        ).get(pk=1)

        self.assertEqual(question.section.name, "Python")
        self.assertEqual(question.author.name, "maria_smirnova")
        self.assertEqual(question.answers.count(), 1)
        self.assertEqual(question.author.authored_questions.count(), 1)

    def test_question_queryset_filters_open_and_closed_questions(self):
        self.assertEqual(
            set(Question.objects.open().values_list("pk", flat=True)),
            {2, 4, 5},
        )
        self.assertEqual(
            set(Question.objects.closed().values_list("pk", flat=True)),
            {1, 3},
        )

    def test_answer_text_length_is_computed_and_updated_by_database(self):
        answer = Answer.objects.get(question_id=1)

        self.assertEqual(answer.text_length, len(answer.text))

        Answer.objects.filter(pk=answer.pk).update(text="Короткий ответ")
        answer.refresh_from_db()
        self.assertEqual(answer.text_length, len("Короткий ответ"))

    def test_admin_can_update_and_delete_questions(self):
        admin_user = get_user_model().objects.create_superuser(
            username="faq_admin",
            name="FAQ Administrator",
            email="admin@example.com",
            password="test-password",
        )
        self.client.force_login(admin_user)

        response = self.client.post(
            reverse("admin:faq_web_question_changelist"),
            {
                "action": "close_questions",
                "_selected_action": ["2"],
            },
        )

        self.assertEqual(response.status_code, 302)
        question = Question.objects.get(pk=2)
        self.assertEqual(question.status, Question.Status.CLOSED)
        Answer.objects.filter(question=question).delete()

        response = self.client.post(
            reverse("admin:faq_web_question_delete", args=[question.pk]),
            {"post": "yes"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Question.objects.filter(pk=question.pk).exists())

    def test_question_author_can_edit_content_but_not_status(self):
        question = Question.objects.get(pk=2)
        original_author = question.author
        self.client.force_login(original_author)
        detail_response = self.client.get(question.get_absolute_url())
        self.assertContains(detail_response, "Редактировать вопрос")
        self.assertNotContains(detail_response, "Закрыть вопрос")

        response = self.client.get(reverse("faq:edit", args=[question.slug]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, question.title)
        self.assertNotContains(response, 'name="status"')
        response = self.client.post(
            reverse("faq:edit", args=[question.slug]),
            {
                "section": question.section.name,
                "title": "Изменённый заголовок",
                "text": "Изменённый текст вопроса",
                "close_at": question.close_at.isoformat(),
                "status": Question.Status.CLOSED,
            },
        )

        self.assertRedirects(response, question.get_absolute_url())
        question.refresh_from_db()
        self.assertEqual(question.title, "Изменённый заголовок")
        self.assertEqual(question.text, "Изменённый текст вопроса")
        self.assertEqual(question.author, original_author)
        self.assertEqual(question.status, Question.Status.OPEN)

    def test_other_user_cannot_edit_question(self):
        question = Question.objects.get(pk=2)
        other_user = User.objects.exclude(pk=question.author_id).first()
        self.client.force_login(other_user)

        response = self.client.get(
            reverse("faq:edit", args=[question.slug])
        )

        self.assertEqual(response.status_code, 404)

    def test_two_accounts_can_view_faq_but_only_author_can_edit(self):
        question = Question.objects.get(pk=2)
        owner = question.author
        other_user = User.objects.exclude(pk=owner.pk).first()
        owner_client = Client()
        other_client = Client()
        owner_client.force_login(owner)
        other_client.force_login(other_user)
        detail_url = question.get_absolute_url()
        edit_url = reverse("faq:edit", args=[question.slug])

        self.assertEqual(owner_client.get(detail_url).status_code, 200)
        self.assertEqual(other_client.get(detail_url).status_code, 200)
        self.assertEqual(owner_client.get(edit_url).status_code, 200)
        self.assertEqual(other_client.get(edit_url).status_code, 404)

        update_response = other_client.post(
            edit_url,
            {
                "section": question.section.name,
                "title": "Изменение чужого вопроса",
                "text": question.text,
                "close_at": question.close_at.isoformat(),
            },
        )
        self.assertEqual(update_response.status_code, 404)
        question.refresh_from_db()
        self.assertNotEqual(question.title, "Изменение чужого вопроса")

    def test_anonymous_user_cannot_create_questions_or_answers(self):
        question = Question.objects.get(pk=2)
        answer_count = question.answers.count()

        create_response = self.client.post(
            reverse("faq:create"),
            {
                "section": question.section.name,
                "title": "Вопрос без входа",
                "text": "Этот вопрос не должен сохраниться",
            },
        )
        answer_response = self.client.post(
            question.get_absolute_url(),
            {"text": "Ответ без входа"},
        )

        self.assertEqual(create_response.status_code, 302)
        self.assertEqual(answer_response.status_code, 302)
        self.assertFalse(
            Question.objects.filter(title="Вопрос без входа").exists()
        )
        self.assertEqual(question.answers.count(), answer_count)

    def test_user_without_close_permission_cannot_close_questions(self):
        question = Question.objects.get(pk=2)
        self.client.force_login(question.author)

        close_response = self.client.post(
            reverse("faq:close", args=[question.slug])
        )

        self.assertEqual(close_response.status_code, 403)
        question.refresh_from_db()
        self.assertEqual(question.status, Question.Status.OPEN)

    def test_staff_edit_and_close_forms_require_csrf_tokens(self):
        question = Question.objects.get(pk=2)
        staff_user = get_user_model().objects.create_user(
            username="faq_csrf_staff",
            name="CSRF Staff",
            password="test-password",
            is_staff=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="faq_web",
            codename="close_question",
        )
        staff_user.user_permissions.add(permission)
        client = Client(enforce_csrf_checks=True)
        client.force_login(staff_user)

        edit_response = client.post(
            reverse("faq:edit", args=[question.slug]),
            {
                "section": question.section.name,
                "title": question.title,
                "text": question.text,
            },
        )
        close_response = client.post(
            reverse("faq:close", args=[question.slug])
        )

        self.assertEqual(edit_response.status_code, 403)
        self.assertEqual(close_response.status_code, 403)
        question.refresh_from_db()
        self.assertEqual(question.status, Question.Status.OPEN)

    def test_staff_can_close_questions_only_with_post(self):
        question = Question.objects.get(pk=2)
        staff_user = get_user_model().objects.create_user(
            username="faq_moderator",
            name="FAQ Moderator",
            password="test-password",
            is_staff=True,
        )
        group = Group.objects.create(name="FAQ moderators")
        permission = Permission.objects.get(
            content_type__app_label="faq_web",
            codename="close_question",
        )
        group.permissions.add(permission)
        staff_user.groups.add(group)
        self.client.force_login(staff_user)

        get_response = self.client.get(
            reverse("faq:close", args=[question.slug])
        )
        self.assertEqual(get_response.status_code, 405)
        question.refresh_from_db()
        self.assertEqual(question.status, Question.Status.OPEN)

        response = self.client.post(
            reverse("faq:close", args=[question.slug])
        )

        self.assertRedirects(response, question.get_absolute_url())
        question.refresh_from_db()
        self.assertEqual(question.status, Question.Status.CLOSED)
        self.assertNotContains(
            self.client.get(question.get_absolute_url()),
            "Закрыть вопрос",
        )

    def test_edit_and_close_return_404_for_missing_question(self):
        staff_user = get_user_model().objects.create_user(
            username="faq_staff_missing",
            name="Missing Question Moderator",
            password="test-password",
            is_staff=True,
        )
        permission = Permission.objects.get(
            content_type__app_label="faq_web",
            codename="close_question",
        )
        staff_user.user_permissions.add(permission)
        self.client.force_login(staff_user)

        edit_response = self.client.get(
            reverse("faq:edit", args=["unknown-question"])
        )
        close_response = self.client.post(
            reverse("faq:close", args=["unknown-question"])
        )

        self.assertEqual(edit_response.status_code, 404)
        self.assertEqual(close_response.status_code, 404)

    def test_statistics_page_shows_question_and_answer_counts(self):
        response = self.client.get("/faq/statistics/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Статистика FAQ")
        self.assertContains(response, "Всего вопросов: 5")
        self.assertContains(response, "Всего ответов: 5")
        self.assertContains(response, "Открытых вопросов: 3")
        self.assertContains(response, "Закрытых вопросов: 2")
        self.assertContains(response, "Python")

    def test_shared_template_context_contains_service_summary(self):
        response = self.client.get("/")

        self.assertEqual(response.context["site_name"], "FAQ Service")
        self.assertEqual(response.context["open_questions_count"], 3)
        self.assertContains(response, "Вопросы")
        self.assertContains(response, ">3</span>")

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_missing_section_uses_custom_404_page(self):
        response = self.client.get(
            "/faq/sections/",
            {"section": "Несуществующий раздел"},
        )

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Страница не найдена", status_code=404)

    def test_user_can_create_question(self):
        author = User.objects.get(username="ivan_petrov")
        self.client.force_login(author)
        response = self.client.post(
            "/faq/new/",
            {
                "section": "Python",
                "title": "Новый вопрос",
                "text": "Текст нового вопроса",
                "close_at": default_close_date().isoformat(),
            },
        )

        self.assertEqual(response.status_code, 302)
        self.assertRegex(response.url, r"^/faq/[a-z0-9-]+/$")
        question_response = self.client.get(response.url)
        self.assertContains(question_response, "Новый вопрос")
        self.assertContains(question_response, author.name)
        question = Question.objects.get(slug=response.url.split("/")[-2])
        self.assertEqual(question.status, Question.Status.OPEN)
        self.assertEqual(question.author, author)

    def test_user_can_upload_image_with_question(self):
        image_buffer = BytesIO()
        Image.new("RGB", (10, 10), color="blue").save(
            image_buffer,
            format="PNG",
        )
        image = SimpleUploadedFile(
            "question.png",
            image_buffer.getvalue(),
            content_type="image/png",
        )

        with tempfile.TemporaryDirectory() as media_root:
            with override_settings(MEDIA_ROOT=media_root):
                self.client.force_login(
                    User.objects.get(username="ivan_petrov")
                )
                response = self.client.post(
                    "/faq/new/",
                    {
                        "section": "Python",
                        "title": "Вопрос с изображением",
                        "text": "Текст вопроса с изображением",
                        "image": image,
                        "close_at": default_close_date().isoformat(),
                    },
                )

                self.assertEqual(response.status_code, 302)
                question = Question.objects.get(
                    title="Вопрос с изображением"
                )
                self.assertTrue(question.image.name.startswith("questions/"))
                self.assertTrue(
                    question.image.storage.exists(question.image.name)
                )
                detail_response = self.client.get(question.get_absolute_url())
                self.assertContains(detail_response, question.image.url)

    def test_question_image_must_be_an_image_and_within_size_limit(self):
        invalid_image = SimpleUploadedFile(
            "not-an-image.png",
            b"not an image",
            content_type="image/png",
        )
        self.client.force_login(User.objects.get(username="ivan_petrov"))
        invalid_response = self.client.post(
            "/faq/new/",
            {
                "section": "Python",
                "title": "Некорректное изображение",
                "text": "Текст вопроса",
                "image": invalid_image,
            },
        )
        self.assertEqual(invalid_response.status_code, 400)
        self.assertIn("image", invalid_response.context["form"].errors)

        image_buffer = BytesIO()
        image_size = (1400, 1300)
        image_bytes = random.Random(0).randbytes(
            image_size[0] * image_size[1] * 3
        )
        Image.frombytes("RGB", image_size, image_bytes).save(
            image_buffer, format="PNG"
        )
        large_image = SimpleUploadedFile(
            "large.png",
            image_buffer.getvalue(),
            content_type="image/png",
        )
        self.assertGreater(len(large_image), 5 * 1024 * 1024)
        large_response = self.client.post(
            "/faq/new/",
            {
                "section": "Python",
                "title": "Слишком большое изображение",
                "text": "Текст вопроса",
                "image": large_image,
            },
        )
        self.assertEqual(large_response.status_code, 400)
        self.assertIn("image", large_response.context["form"].errors)

    def test_question_creation_form_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(User.objects.get(username="ivan_petrov"))
        response = client.get("/faq/new/")

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        response = client.post(
            "/faq/new/",
            {
                "section": "Python",
                "title": "Новый вопрос",
                "text": "Текст нового вопроса",
            },
        )
        self.assertEqual(response.status_code, 403)

    def test_invalid_or_past_question_close_date_is_rejected(self):
        self.client.force_login(User.objects.get(username="ivan_petrov"))
        form_data = {
            "section": "Python",
            "title": "Вопрос со сроком",
            "text": "Текст вопроса",
        }
        invalid_date_response = self.client.post(
            "/faq/new/",
            {**form_data, "close_at": "not-a-date"},
        )
        self.assertEqual(invalid_date_response.status_code, 400)
        self.assertIn(
            "close_at",
            invalid_date_response.context["form"].errors,
        )

        past_date_response = self.client.post(
            "/faq/new/",
            {
                **form_data,
                "close_at": (
                    timezone.localdate() - timedelta(days=1)
                ).isoformat(),
            },
        )
        self.assertEqual(past_date_response.status_code, 400)
        self.assertIn(
            "close_at",
            past_date_response.context["form"].errors,
        )

    def test_invalid_question_is_not_saved(self):
        self.client.force_login(User.objects.get(username="ivan_petrov"))
        response = self.client.post(
            "/faq/new/",
            {
                "section": "Python",
                "title": "Нет",
                "text": "Текст",
            },
        )

        self.assertEqual(response.status_code, 400)
        self.assertContains(
            response,
            "Заголовок слишком короткий",
            status_code=400,
        )
        self.assertIn("title", response.context["form"].errors)
        list_response = self.client.get("/faq/")
        self.assertNotContains(list_response, "Нет")

    def test_user_can_answer_open_question(self):
        Question.objects.filter(pk=1).update(status=Question.Status.OPEN)

        question = Question.objects.get(pk=1)
        author = User.objects.get(username="ivan_petrov")
        self.client.force_login(author)
        response = self.client.post(
            question.get_absolute_url(),
            {"text": "  Новый ответ  "},
        )

        self.assertRedirects(response, question.get_absolute_url())
        detail_response = self.client.get(question.get_absolute_url())
        self.assertContains(detail_response, "Новый ответ")
        self.assertContains(detail_response, author.name)
        self.assertEqual(
            Answer.objects.get(text="Новый ответ").author,
            author,
        )

    def test_closed_question_rejects_new_answer(self):
        question = Question.objects.get(pk=3)
        self.client.force_login(User.objects.get(username="ivan_petrov"))
        response = self.client.post(
            question.get_absolute_url(),
            {"text": "Ответ к закрытому вопросу"},
        )

        self.assertEqual(response.status_code, 400)
        self.assertContains(
            response,
            "Вопрос закрыт",
            status_code=400,
        )
        detail_response = self.client.get(question.get_absolute_url())
        self.assertNotContains(detail_response, "Ответ к закрытому вопросу")

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_missing_question_uses_custom_404_page(self):
        response = self.client.get("/faq/unknown-question/")

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "Страница не найдена", status_code=404)

    @override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver"])
    def test_unknown_url_uses_custom_404_page(self):
        response = self.client.get("/unknown/")

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, "На главную", status_code=404)
