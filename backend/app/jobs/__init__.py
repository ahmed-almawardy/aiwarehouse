"""Background jobs: Celery app (celery_app.py), tasks (tasks.py) and their history (history.py).

Enqueue from the API with app.services.background_jobs.enqueue_job(); run the worker with
    celery -A app.jobs.celery_app worker -B --loglevel=INFO
"""
