from celery import shared_task


@shared_task(soft_time_limit=840, time_limit=900)
def sync_connection_task(run_id, user_id):
    from apps.integrations.sync import run_sync
    run_sync(run_id, user_id=user_id)


@shared_task
def recover_source_syncs():
    from apps.integrations.sync import recover_syncs
    recover_syncs()
