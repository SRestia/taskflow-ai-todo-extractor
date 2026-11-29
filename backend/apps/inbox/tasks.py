from celery import shared_task


@shared_task(bind=True, soft_time_limit=900, time_limit=960)
def process_raw_item_task(self, raw_item_id: int, user_id: int) -> None:
    from apps.work.services.processing import process_raw_item

    process_raw_item(raw_item_id, user_id=user_id)


@shared_task
def recover_import_delivery():
    from apps.inbox.services.recovery import recover_pending_imports
    return recover_pending_imports()
