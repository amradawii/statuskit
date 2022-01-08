import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "statuskit.settings.dev")

app = Celery("statuskit", include=["statuskit.tasks"])
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
