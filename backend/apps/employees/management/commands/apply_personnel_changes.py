"""
発令日が来た「予定」の人事異動を社員情報に反映する管理コマンド。

使い方:
    python manage.py apply_personnel_changes
    python manage.py apply_personnel_changes --date 2027-04-01   # 指定日時点として実行（動作確認用）

毎日 1 回（例: 深夜 0:10）の定期実行を想定。同じ処理は画面（人事）からも
POST /api/v1/employees/personnel-changes/apply-due/ で手動実行できる。
何度実行しても、反映済みのものは対象外なので二重に反映されることはない。
"""
from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.employees import services


class Command(BaseCommand):
    help = '発令日が来た予定の人事異動を社員情報に反映する'

    def add_arguments(self, parser):
        parser.add_argument('--date', help='この日付（YYYY-MM-DD）時点として実行する。省略時は今日')

    def handle(self, *args, **options):
        today = None
        if options.get('date'):
            try:
                today = date.fromisoformat(options['date'])
            except ValueError:
                raise CommandError('--date は YYYY-MM-DD 形式で指定してください')

        applied = services.apply_due_personnel_changes(today=today)
        for change in applied:
            self.stdout.write(f'  反映: {change}')
        self.stdout.write(self.style.SUCCESS(f'人事異動を {len(applied)} 件反映しました'))
