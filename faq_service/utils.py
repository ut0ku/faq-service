"""Общие примеси для классовых представлений проекта."""


class DataMixin:
    """Единообразно передавать заголовки и контекст в шаблоны."""

    title_page = None
    paginate_by = 5
    extra_context = {}

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        return self.get_mixin_context(context)

    def get_mixin_context(self, context, **kwargs):
        if self.title_page:
            context["title"] = self.title_page
        context.update(kwargs)
        return context
