"""
管理コマンド: 資格の有効期限（90日前・30日前・期限切れ）を本人と上司へ通知する。

使い方（backend フォルダで実行）:
    python manage.py notify_skill_expiry             # 通知を送る
    python manage.py notify_skill_expiry --dry-run   # 通知せず対象だけ表示

毎日 1 回、定期実行（cron やタスクスケジューラ）する想定。
同じ段階の通知は 1 回しか送らないので、毎日実行しても重複しない。
"""
from django.core.management.base import BaseCommand

from apps.skills.services import send_expiry_notifications


class Command(BaseCommand):
    help = '資格の有効期限（90日前・30日前・期限切れ）を本人と上司へ通知する'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true',
                            help='通知を送らず、対象だけを表示する')

    def handle(self, *args, **options):
        result = send_expiry_notifications(dry_run=options['dry_run'])
        for n in result['notified']:
            self.stdout.write(
                f'  {n["employee_name"]}: {n["skill_name"]} 期限{n["expiry_date"]} '
                f'(残り{n["days_left"]}日 / {n["stage"]})'
            )
        prefix = '[dry-run] ' if result['dry_run'] else ''
        self.stdout.write(self.style.SUCCESS(
            f'{prefix}資格{result["notified_count"]}件を本人に、上司{result["manager_count"]}名に通知'
        ))
