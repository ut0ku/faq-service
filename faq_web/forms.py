"""Django forms for filtering questions and creating FAQ entries."""

from django import forms
from django.contrib.auth.forms import AuthenticationForm, UserCreationForm
from django.db.models import Q
from django.utils import timezone

from .models import Question, Section, User

MAX_QUESTION_IMAGE_SIZE = 5 * 1024 * 1024


class QuestionFilterForm(forms.Form):
    """Validate question-list filters supplied through GET parameters."""

    date = forms.DateField(
        required=False,  # поле не обязательно к заполнению
        label="Дата вопроса",
        error_messages={"invalid": "Укажите корректную дату."},
        widget=forms.DateInput(
            attrs={
                "type": "date",
                "class": "form-control",  # css-класс для оформления
                "id": "question-date",
            }
        ),
    )

    section = forms.ModelChoiceField(
        # только активные, атсортированные по имени (из бд)
        queryset=Section.objects.filter(is_active=True).order_by("name"),
        required=False,
        label="Раздел",
        empty_label="Все разделы",
        to_field_name="name",  # вывод имени вместо id раздела
        widget=forms.Select(
            attrs={"class": "form-select", "id": "question-section"}
        ),
    )
    author = forms.CharField(
        required=False,
        label="Автор",
        widget=forms.TextInput(
            attrs={"class": "form-control", "id": "question-author"}
        ),
    )
    # текстовое поле для поиска
    q = forms.CharField(
        required=False,
        label="Поиск по FAQ",
        widget=forms.TextInput(
            attrs={"class": "form-control", "id": "question-search"}
        ),
    )
    # поле сортировки с вариантами
    sort = forms.ChoiceField(
        required=False,
        label="Сортировка",
        choices=(
            ("date", "По дате"),
            ("title", "По заголовку"),
            ("section", "По разделу"),
            ("author", "По автору"),
        ),
        widget=forms.Select(
            attrs={"class": "form-select", "id": "question-sort"}
        ),
    )


class QuestionContentForm(forms.ModelForm):
    """Валидация данных для создания и редактирования вопроса."""

    section = forms.ModelChoiceField(  # обязательное по умолчанию
        queryset=Section.objects.none(),
        label="Раздел",
        empty_label="Выберите раздел",
        to_field_name="name",
        widget=forms.Select(
            attrs={"class": "form-select", "id": "question-section"}
        ),
    )

    class Meta:
        model = Question
        fields = ("section", "title", "text", "image", "close_at")
        labels = {
            "title": "Заголовок",
            "text": "Текст вопроса",
            "image": "Изображение к вопросу",
            "close_at": "Дата автоматического закрытия",
        }
        widgets = {
            "title": forms.TextInput(
                attrs={
                    "class": "form-control",
                    "id": "question-title",  # назначение id
                    # "placeholder": "Введите заголовок",
                }
            ),
            "text": forms.Textarea(
                attrs={
                    "class": "form-control",
                    "id": "question-text",
                    "rows": 5,
                }
            ),
            "image": forms.ClearableFileInput(
                attrs={"class": "form-control"}
            ),
            "close_at": forms.DateInput(
                attrs={
                    "type": "date",
                    "class": "form-control",
                    "id": "question-close-at",
                }
            ),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        sections = Section.objects.filter(is_active=True)
        if self.instance.pk:
            sections = Section.objects.filter(
                Q(is_active=True) | Q(pk=self.instance.section_id)
            )
        self.fields["section"].queryset = sections.order_by("name")

    # дополнительные проверки формы
    def clean_title(self):
        title = self.cleaned_data["title"].strip()
        if len(title) < 5:
            raise forms.ValidationError(
                "Заголовок слишком короткий (минимум 5 символов)"
            )
        return title

    def clean_image(self):
        image = self.cleaned_data.get("image")
        if image and image.size > MAX_QUESTION_IMAGE_SIZE:
            raise forms.ValidationError(
                "Размер изображения не должен превышать 5 МБ."
            )
        return image

    def clean_close_at(self):
        close_at = self.cleaned_data["close_at"]
        if close_at < timezone.localdate():
            raise forms.ValidationError(
                "Дата автоматического закрытия не может быть в прошлом."
            )
        return close_at


class QuestionCreateForm(QuestionContentForm):
    """Валидация полей, доступных при создании вопроса."""


class QuestionUpdateForm(QuestionContentForm):
    """Редактирование содержимого вопроса без смены автора и статуса."""


class AnswerForm(forms.Form):
    """Проверка текста ответа."""

    text = forms.CharField(
        label="Ответ",
        widget=forms.Textarea(
            attrs={"class": "form-control", "id": "answer-text", "rows": 4}
        ),
    )


class LoginForm(AuthenticationForm):
    """Форма входа с русскими подписями и стилями полей."""

    username = forms.CharField(
        label="Логин",
        widget=forms.TextInput(attrs={"class": "form-control"}),
    )
    password = forms.CharField(
        label="Пароль",
        strip=False,
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
    )


class CustomUserCreationForm(UserCreationForm):
    """Форма регистрации с отображаемым именем и адресом почты."""

    email = forms.EmailField(required=True, label="Электронная почта")

    class Meta:
        model = User
        fields = ("username", "name", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["username"].label = "Логин"
        self.fields["name"].label = "Имя для отображения"
        self.order_fields(
            ("username", "name", "email", "password1", "password2")
        )
        for field in self.fields.values():
            field.widget.attrs["class"] = "form-control"


class UserProfileForm(forms.ModelForm):
    """Изменение только имени для отображения и адреса почты."""

    class Meta:
        model = User
        fields = ("name", "email")
        labels = {
            "name": "Имя для отображения",
            "email": "Электронная почта",
        }
