"""Close expired FAQ discussions on the next FAQ request."""

from django.utils import timezone

from .models import Question


class CloseExpiredQuestionsMiddleware:
    """Close open questions after their selected closing date has passed."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/faq/"):
            Question.objects.filter(
                status=Question.Status.OPEN,
                close_at__lt=timezone.localdate(),
            ).update(status=Question.Status.CLOSED)
        return self.get_response(request)
