import json
from pathlib import Path
from django.core.management.base import BaseCommand
from apps.ai.evaluation.runner import evaluate


class Command(BaseCommand):
    help = "Evaluate fixed synthetic time cases without writing business data."

    def add_arguments(self, parser):
        parser.add_argument("--provider", choices=["rules", "gliner"], default="rules")
        parser.add_argument("--output")

    def handle(self, *args, **options):
        report = evaluate(options["provider"])
        data = json.dumps(report, indent=2, ensure_ascii=True)
        if options["output"]:
            Path(options["output"]).write_text(data + "\n", encoding="utf-8")
        else:
            self.stdout.write(data)
        self.stderr.write(f"{report['provider']}: {report['passed']}/{report['total']} exact cases passed")
