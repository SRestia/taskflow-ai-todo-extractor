from celery import shared_task


# Optional local add-ons (apps.ai.addons): GBs on a slow connection; the progress row shows they are alive.
@shared_task(soft_time_limit=7000, time_limit=7200)
def install_local_model(download_id):
    from apps.ai.local_model_addon import run_install
    run_install(download_id)


@shared_task(soft_time_limit=7000, time_limit=7200)
def install_local_ocr(download_id):
    from apps.ai.ocr_addon import run_install
    run_install(download_id)
