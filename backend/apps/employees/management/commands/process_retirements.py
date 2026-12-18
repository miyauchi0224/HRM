"""
退職日を過ぎた退職手続きを処理する管理コマンド。
（Employee.retire_date の設定 + ログインアカウントの無効化）

使い方:
    python manage.py process_retirements
    python manage.py process_retirements --date 2027-04-01   # 指定日時点として実行（動作確認用）

毎日 1 回（例: 深夜 0:10）の定期実行を想定。同じ処理は画面（人事）からも
POST /api/v1/employees/retirements/process-due/ で手動実行できる。
誤って処理した場合は、画面の「退職処理を取り消す」で元に戻せる。
"""
from datetime import date

from django.core.management.base import BaseCommand, CommandError

from apps.employees import services


class Command(BaseCommand):
    help = '退職日を過ぎた社員の退職日設定とアカウント無効化を行う'

    def add_arguments(self, parser):
        parser.add_argument('--date', help='この日付（YYYY-MM-DD）時点として実行する。省略時は今日')

    def handle(self, *args, **options):
        today = None
        if options.get('date'):
            try:
                today = date.fromisoformat(options['date'])
            except ValueError:
                raise CommandError('--date は YYYY-MM-DD 形式で指定してください')

        processed = services.process_due_retirements(today=today)
        for procedure in processed:
            self.stdout.write(f'  退職処理: {procedure}')
        self.stdout.write(self.style.SUCCESS(f'退職処理を {len(processed)} 件実行しました'))
