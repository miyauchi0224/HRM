"""
管理コマンド: 有給の年5日取得が不足している本人と上司へ通知する。

使い方（backend フォルダで実行）:
    python manage.py notify_leave_obligation              # 今年度を対象に通知
    python manage.py notify_leave_obligation --dry-run    # 通知せず対象者だけ表示
    python manage.py notify_leave_obligation --fiscal-year 2026

毎日 1 回、定期実行（cron やタスクスケジューラ）する想定。
同じ段階の通知は 1 回しか送らないので、毎日実行しても重複しない。
"""
from django.core.management.base import BaseCommand

from apps.leave.obligation import send_obligation_notifications


class Command(BaseCommand):
    help = '有給の年5日取得が不足している本人と上司へ通知する'

    def add_arguments(self, parser):
        parser.add_argument('--fiscal-year', type=int, default=None,
                            help='対象の年度（省略時は今日の属する年度）')
        parser.add_argument('--dry-run', action='store_true',
                            help='通知を送らず、対象者だけを表示する')

    def handle(self, *args, **options):
        result = send_obligation_notifications(
            fiscal_year=options['fiscal_year'], dry_run=options['dry_run'],
        )
        for n in result['notified']:
            self.stdout.write(
                f'  {n["employee_name"]}: 不足{n["shortage_days"]:g}日 / 残り{n["days_left"]}日 ({n["stage"]})'
            )
        prefix = '[dry-run] ' if result['dry_run'] else ''
        self.stdout.write(self.style.SUCCESS(
            f'{prefix}{result["fiscal_year"]}年度: 本人{result["notified_count"]}名、'
            f'上司{result["manager_count"]}名に通知'
        ))
