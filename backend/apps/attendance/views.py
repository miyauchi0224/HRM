import csv
import io
import os
import calendar
from datetime import date, datetime, time, timedelta
from rest_framework import viewsets, status
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.parsers import MultiPartParser, FormParser
from rest_framework.permissions import IsAuthenticated
from apps.accounts.permissions import IsNotCustomer
from rest_framework.response import Response
from django.http import HttpResponse
from django.utils import timezone
from django.shortcuts import get_object_or_404
from .models import AttendanceRecord, AttendanceProjectRecord, AttendanceModRequest, Project, ProjectTask, ProjectManager
from .serializers import (
    AttendanceRecordSerializer, ClockInSerializer, ClockOutSerializer,
    AttendanceModRequestSerializer, ProjectSerializer, AttendanceSummarySerializer,
    ProjectTaskSerializer, WorksheetCommitSerializer,
)
from .worksheet_import import parse_worksheet, build_preview, commit_worksheet
from apps.notifications.models import Notification
from apps.common.mixins import SoftDeleteViewSetMixin
from .closing import (
    MonthLockedError, closing_status, ensure_month_editable, locked_message, locked_months,
)
from .worktime import (
    MIN_REST_INTERVAL_MINUTES, japan_holidays, month_range, monthly_worktime_stats,
)


OVERTIME_WARNING_MINUTES        = 45 * 60   # 45時間（36協定 一般上限）
OVERTIME_ALERT_MINUTES          = 60 * 60   # 60時間（特別条項 月上限）
OVERTIME_ANNUAL_WARNING_MINUTES = 320 * 60  # 320時間（年360h の手前警告）
OVERTIME_ANNUAL_ALERT_MINUTES   = 360 * 60  # 360時間（36協定 年間上限）


class ProjectViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    """
    社員がプロジェクトを作成・編集・削除できる。
    GET /api/v1/attendance/projects/          - 一覧（アクティブのみ）
    POST /api/v1/attendance/projects/         - 作成
    PATCH /api/v1/attendance/projects/{id}/   - 更新
    DELETE /api/v1/attendance/projects/{id}/  - 削除（論理削除）
    GET /api/v1/attendance/projects/{id}/gantt/ - ガントチャートデータ
    """
    serializer_class   = ProjectSerializer
    permission_classes = [IsNotCustomer]

    def get_queryset(self):
        return Project.objects.prefetch_related('tasks').filter(is_active=True)

    @action(detail=True, methods=['get'], url_path='gantt')
    def gantt(self, request, pk=None):
        """プロジェクト＋タスク一覧（ガントチャート用）"""
        project = self.get_object()
        tasks = ProjectTask.objects.filter(project=project).select_related('assignee')
        return Response({
            'project': ProjectSerializer(project, context={'request': request}).data,
            'tasks': ProjectTaskSerializer(tasks, many=True, context={'request': request}).data,
        })

    @action(detail=True, methods=['get'], url_path='template-csv')
    def template_csv(self, request, pk=None):
        """タスクのCSVテンプレートをダウンロード"""
        project = self.get_object()
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['タスク名', '担当者社員番号', 'ステータス', '開始予定日(YYYY-MM-DD)', '終了予定日(YYYY-MM-DD)', '進捗率(0-100)', '表示順', '詳細'])
        # 既存タスクをサンプルとして出力
        for task in ProjectTask.objects.filter(project=project).select_related('assignee'):
            writer.writerow([
                task.title,
                task.assignee.employee_number if task.assignee else '',
                task.status,
                task.start_date or '',
                task.end_date or '',
                task.progress,
                task.order,
                task.description,
            ])
        content = '﻿' + output.getvalue()
        response = HttpResponse(content, content_type='text/csv; charset=utf-8-sig')
        response['Content-Disposition'] = f'attachment; filename="tasks_{project.code}.csv"'
        return response

    @action(detail=True, methods=['post'], url_path='import-tasks',
            parser_classes=[MultiPartParser, FormParser])
    def import_tasks(self, request, pk=None):
        """タスクのCSV一括登録"""
        project = self.get_object()
        file = request.FILES.get('file')
        if not file:
            return Response({'error': 'ファイルが必要です'}, status=status.HTTP_400_BAD_REQUEST)
        decoded = file.read().decode('utf-8-sig')
        reader = csv.DictReader(io.StringIO(decoded))
        from apps.employees.models import Employee
        created = 0
        errors = []
        for i, row in enumerate(reader, 1):
            try:
                assignee = None
                emp_no = row.get('担当者社員番号', '').strip()
                if emp_no:
                    assignee = Employee.objects.filter(employee_number=emp_no).first()
                ProjectTask.objects.create(
                    project=project,
                    title=row.get('タスク名', '').strip(),
                    assignee=assignee,
                    status=row.get('ステータス', 'todo').strip() or 'todo',
                    start_date=row.get('開始予定日(YYYY-MM-DD)', '').strip() or None,
                    end_date=row.get('終了予定日(YYYY-MM-DD)', '').strip() or None,
                    progress=int(row.get('進捗率(0-100)', 0) or 0),
                    order=int(row.get('表示順', i) or i),
                    description=row.get('詳細', '').strip(),
                )
                created += 1
            except Exception as e:
                errors.append({'row': i, 'error': str(e)})
        return Response({'created': created, 'errors': errors})


    @action(detail=False, methods=['get'], url_path='projects-template-csv')
    def projects_template_csv(self, request):
        """プロジェクト一括登録用CSVテンプレートダウンロード"""
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['件番', 'プロジェクト名', '主管理者社員番号', '従管理者社員番号（複数はセミコロン区切り）', '開始日(YYYY-MM-DD)', '終了日(YYYY-MM-DD)', '概要'])
        writer.writerow(['PJ001', 'サンプルプロジェクト', 'EMP001', 'EMP002;EMP003', '2026-04-01', '2026-09-30', 'プロジェクト概要'])
        content = '﻿' + output.getvalue()
        response = HttpResponse(content, content_type='text/csv; charset=utf-8-sig')
        response['Content-Disposition'] = 'attachment; filename="projects_template.csv"'
        return response

    @action(detail=False, methods=['post'], url_path='import-projects',
            parser_classes=[MultiPartParser, FormParser])
    def import_projects(self, request):
        """プロジェクトのCSV一括登録"""
        file = request.FILES.get('file')
        if not file:
            return Response({'error': 'ファイルが必要です'}, status=status.HTTP_400_BAD_REQUEST)
        decoded = file.read().decode('utf-8-sig')
        reader = csv.DictReader(io.StringIO(decoded))
        from apps.employees.models import Employee
        created = 0
        updated = 0
        errors = []
        for i, row in enumerate(reader, 1):
            try:
                code = row.get('件番', '').strip()
                name = row.get('プロジェクト名', '').strip()
                if not code or not name:
                    errors.append({'row': i, 'error': '件番・プロジェクト名は必須です'})
                    continue
                # 主管理者
                primary_emp = None
                main_emp_no = row.get('主管理者社員番号', '').strip()
                if main_emp_no:
                    primary_emp = Employee.objects.filter(employee_number=main_emp_no).first()
                # 従管理者
                secondary_emps = []
                sub_emp_nos = row.get('従管理者社員番号（複数はセミコロン区切り）', '').strip()
                if sub_emp_nos:
                    for emp_no in sub_emp_nos.split(';'):
                        emp = Employee.objects.filter(employee_number=emp_no.strip()).first()
                        if emp:
                            secondary_emps.append(emp)
                start_date = row.get('開始日(YYYY-MM-DD)', '').strip() or None
                end_date   = row.get('終了日(YYYY-MM-DD)', '').strip() or None
                description = row.get('概要', '').strip()
                proj, is_new = Project.objects.update_or_create(
                    code=code,
                    defaults={
                        'name': name,
                        'start_date': start_date,
                        'end_date': end_date,
                        'description': description,
                    }
                )
                # M2M 管理者を ProjectManager に設定
                if primary_emp:
                    ProjectManager.objects.update_or_create(
                        project=proj, employee=primary_emp,
                        defaults={'role': ProjectManager.Role.PRIMARY}
                    )
                for emp in secondary_emps:
                    ProjectManager.objects.update_or_create(
                        project=proj, employee=emp,
                        defaults={'role': ProjectManager.Role.SECONDARY}
                    )
                if is_new:
                    created += 1
                else:
                    updated += 1
            except Exception as e:
                errors.append({'row': i, 'error': str(e)})
        return Response({'created': created, 'updated': updated, 'errors': errors})


class ProjectTaskViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    """プロジェクトタスク（チケット）CRUD"""
    serializer_class   = ProjectTaskSerializer
    permission_classes = [IsNotCustomer]

    def get_queryset(self):
        qs = ProjectTask.objects.select_related('project', 'assignee').all()
        project_id = self.request.query_params.get('project')
        if project_id:
            qs = qs.filter(project_id=project_id)
        return qs


class AttendanceViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    serializer_class   = AttendanceRecordSerializer
    permission_classes = [IsNotCustomer]
    # PUT・DELETE は勤怠レコードに不要。POST は clock-in / upload などのアクション用に許可
    http_method_names  = ['get', 'post', 'patch', 'head', 'options']

    def get_queryset(self):
        user = self.request.user
        qs   = AttendanceRecord.objects.select_related('employee').prefetch_related(
            'project_records__project'
        )
        year_month = self.request.query_params.get('year_month')

        # 管理職・人事は部下/全員を参照可
        emp_id = self.request.query_params.get('employee_id')
        if user.is_manager and emp_id:
            qs = qs.filter(employee_id=emp_id)
        else:
            qs = qs.filter(employee__user=user)

        if year_month:
            year, month = year_month.split('-')
            qs = qs.filter(date__year=year, date__month=month)
        return qs.order_by('-date')

    def perform_update(self, serializer):
        """自分のレコードのみ編集可。保存時に status を MODIFIED にセット"""
        obj = self.get_object()
        if obj.employee.user != self.request.user and not self.request.user.is_manager:
            from rest_framework.exceptions import PermissionDenied
            raise PermissionDenied('自身の打刻記録のみ編集できます')
        # 月締めの申請中・承認済の月は編集不可（日付を別の月へ動かす場合は移動先の月も確認）
        ensure_month_editable(obj.employee, obj.date)
        new_date = serializer.validated_data.get('date')
        if new_date and new_date != obj.date:
            ensure_month_editable(obj.employee, new_date)
        serializer.save(status=AttendanceRecord.Status.MODIFIED)

    @action(detail=False, methods=['post'], url_path='clock-in')
    def clock_in(self, request):
        """POST /api/v1/attendance/clock-in/"""
        serializer = ClockInSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        employee = getattr(request.user, 'employee', None)
        if not employee:
            return Response({'error': '社員情報が登録されていません。管理者にお問い合わせください。'},
                            status=status.HTTP_404_NOT_FOUND)
        today    = date.today()
        ensure_month_editable(employee, today)   # 締め申請中・承認済の月には打刻できない

        # 当日の記録が既にあればエラー
        if AttendanceRecord.objects.filter(employee=employee, date=today).exists():
            return Response({'error': '本日はすでに出勤打刻済みです'}, status=status.HTTP_409_CONFLICT)

        now_time = timezone.localtime().time()
        record = AttendanceRecord.objects.create(
            employee         = employee,
            date             = today,
            clock_in         = now_time,
            stamped_clock_in = now_time,
            note             = serializer.validated_data.get('note', ''),
        )
        return Response(AttendanceRecordSerializer(record).data, status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['post'], url_path='clock-out')
    def clock_out(self, request):
        """POST /api/v1/attendance/clock-out/"""
        serializer = ClockOutSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        employee = getattr(request.user, 'employee', None)
        if not employee:
            return Response({'error': '社員情報が登録されていません。管理者にお問い合わせください。'},
                            status=status.HTTP_404_NOT_FOUND)
        today    = date.today()
        ensure_month_editable(employee, today)   # 締め申請中・承認済の月には打刻できない
        record   = AttendanceRecord.objects.filter(
            employee=employee, date=today
        ).first()

        if not record:
            return Response({'error': '出勤記録がありません。先に出勤打刻を行ってください。'},
                            status=status.HTTP_404_NOT_FOUND)

        now_time = timezone.localtime().time()
        record.clock_out          = now_time
        record.stamped_clock_out  = now_time
        record.break_minutes      = serializer.validated_data['break_minutes']
        record.status             = AttendanceRecord.Status.CONFIRMED
        record.save()

        # 残業アラートチェック
        self._check_overtime_alert(employee, record)

        return Response(AttendanceRecordSerializer(record).data)

    def _check_overtime_alert(self, employee, record):
        """月間・年間残業時間が36協定閾値を超えたら通知"""
        year  = record.date.year
        month = record.date.month

        # 月間チェック
        monthly_records = list(AttendanceRecord.objects.filter(
            employee=employee, date__year=year, date__month=month,
        ))
        monthly_overtime = sum(r.overtime_minutes for r in monthly_records)

        if monthly_overtime >= OVERTIME_ALERT_MINUTES:
            Notification.send(
                user=employee.user,
                type_=Notification.NotificationType.OVERTIME_ALERT,
                title='【緊急】月間残業 60時間超',
                message=f'今月の残業が{monthly_overtime // 60}時間に達しました。36協定の特別条項上限（60h）を超えています。',
                related_url='/attendance',
            )
        elif monthly_overtime >= OVERTIME_WARNING_MINUTES:
            Notification.send(
                user=employee.user,
                type_=Notification.NotificationType.OVERTIME_ALERT,
                title='月間残業 45時間超 警告',
                message=f'今月の残業が{monthly_overtime // 60}時間になりました。36協定の一般上限（45h）を超えています。',
                related_url='/attendance',
            )

        # 年間チェック（当年1月〜現在月）
        annual_records = list(AttendanceRecord.objects.filter(
            employee=employee, date__year=year,
        ))
        annual_overtime = sum(r.overtime_minutes for r in annual_records)

        if annual_overtime >= OVERTIME_ANNUAL_ALERT_MINUTES:
            Notification.send(
                user=employee.user,
                type_=Notification.NotificationType.OVERTIME_ANNUAL_ALERT,
                title='【緊急】年間残業 360時間超',
                message=f'今年の残業累計が{annual_overtime // 60}時間に達しました。36協定の年間上限（360h）を超えています。',
                related_url='/attendance',
            )
        elif annual_overtime >= OVERTIME_ANNUAL_WARNING_MINUTES:
            Notification.send(
                user=employee.user,
                type_=Notification.NotificationType.OVERTIME_ANNUAL_ALERT,
                title='年間残業 320時間超 警告',
                message=f'今年の残業累計が{annual_overtime // 60}時間になりました。年間上限（360h）まで残り{(OVERTIME_ANNUAL_ALERT_MINUTES - annual_overtime) // 60}時間です。',
                related_url='/attendance',
            )

    @action(detail=False, methods=['get'], url_path='summary')
    def summary(self, request):
        """GET /api/v1/attendance/summary/?year_month=2026-04"""
        year_month = request.query_params.get('year_month',
                                               date.today().strftime('%Y-%m'))
        year, month = year_month.split('-')
        employee    = getattr(request.user, 'employee', None)
        if not employee:
            return Response({'error': '社員情報が登録されていません。管理者にお問い合わせください。'},
                            status=status.HTTP_404_NOT_FOUND)
        # list() で一度だけDBに問い合わせ（queryset の多重評価を防ぐ）
        records_list = list(AttendanceRecord.objects.filter(
            employee=employee, date__year=year, date__month=month,
            clock_in__isnull=False, clock_out__isnull=False,
        ))
        total_work     = sum(r.work_minutes for r in records_list)
        total_overtime = sum(r.overtime_minutes for r in records_list)

        # 深夜・休日労働と勤務間インターバル。
        # 1 日のインターバル判定に前月末日の終業が必要なので、月初の前日から取得する。
        first_day, last_day = month_range(int(year), int(month))
        stats_records = list(AttendanceRecord.objects.filter(
            employee=employee, date__gte=first_day - timedelta(days=1), date__lte=last_day,
        ))
        stats = monthly_worktime_stats(stats_records, int(year), int(month))

        return Response({
            'year_month':             year_month,
            'total_work_days':        len(records_list),
            'total_work_minutes':     total_work,
            'total_overtime_minutes': total_overtime,
            'overtime_alert':         total_overtime >= OVERTIME_ALERT_MINUTES,
            'night_minutes':              stats['night_minutes'],
            'holiday_work_minutes':       stats['holiday_work_minutes'],
            'interval_shortage_count':    stats['interval_shortage_count'],
            'interval_shortages':         stats['interval_shortages'],
            'interval_threshold_minutes': stats['interval_threshold_minutes'],
            # 月締めの状態（未提出 / 申請中 / 承認済 / 差戻し）
            'closing_status':         closing_status(employee, int(year), int(month)),
        })

    def _overtime_rows(self, year, month):
        """
        36協定ダッシュボードの 1 行 = 社員 1 人分のデータを作る（画面表示と CSV 出力で共用）。
        残業時間に加えて、深夜・休日労働時間と勤務間インターバルの不足回数も集計する。
        """
        from apps.employees.models import Employee
        employees = Employee.objects.select_related('user').prefetch_related('managers').all()

        # 部署ごとの代表者（最初のmanager）を事前構築
        dept_representative: dict = {}
        for emp in employees:
            managers = list(emp.managers.all())
            if managers and emp.department not in dept_representative:
                dept_representative[emp.department] = managers[0].full_name

        # 社員ごとに問い合わせると人数分の SQL が走るので、全社員分を 1 回で取得して社員別に振り分ける。
        # 範囲は「その年の 1/1（年間残業用）と 対象月の前日（インターバル用）の早いほう」〜「対象月の末日」。
        first_day, last_day = month_range(year, month)
        range_start = min(date(year, 1, 1), first_day - timedelta(days=1))
        records_by_emp: dict = {}
        for r in AttendanceRecord.objects.filter(date__gte=range_start, date__lte=date(year, 12, 31)):
            records_by_emp.setdefault(r.employee_id, []).append(r)
        jp_holidays = japan_holidays(year)

        result = []
        for emp in employees:
            records = records_by_emp.get(emp.id, [])
            monthly = [r for r in records if r.date.year == year and r.date.month == month]
            annual  = [r for r in records if r.date.year == year]
            monthly_ot = sum(r.overtime_minutes for r in monthly)
            annual_ot  = sum(r.overtime_minutes for r in annual)

            if monthly_ot >= OVERTIME_ALERT_MINUTES or annual_ot >= OVERTIME_ANNUAL_ALERT_MINUTES:
                risk = 'red'
            elif monthly_ot >= OVERTIME_WARNING_MINUTES or annual_ot >= OVERTIME_ANNUAL_WARNING_MINUTES:
                risk = 'yellow'
            else:
                risk = 'green'

            # 対象月とその前日のレコードだけを渡す（前日はインターバル判定用）
            stats = monthly_worktime_stats(
                [r for r in records if first_day - timedelta(days=1) <= r.date <= last_day],
                year, month, jp_holidays,
            )

            result.append({
                'employee_id':             str(emp.id),
                'employee_number':         emp.employee_number,
                'full_name':               emp.full_name,
                'department':              emp.department,
                'representative':          dept_representative.get(emp.department, ''),
                'monthly_overtime_hours':  round(monthly_ot / 60, 1),
                'annual_overtime_hours':   round(annual_ot / 60, 1),
                'risk_level':              risk,
                'night_hours':             round(stats['night_minutes'] / 60, 1),
                'holiday_work_hours':      round(stats['holiday_work_minutes'] / 60, 1),
                'interval_shortage_count': stats['interval_shortage_count'],
            })

        result.sort(key=lambda x: x['monthly_overtime_hours'], reverse=True)
        return result

    @action(detail=False, methods=['get'], url_path='overtime-dashboard')
    def overtime_dashboard(self, request):
        """
        GET /api/v1/attendance/overtime-dashboard/?year_month=2026-04
        HR専用: 全社員の月間・年間残業時間一覧（36協定状況モニタリング）
        深夜・休日労働時間と勤務間インターバル不足回数も返す。
        """
        if not request.user.is_manager:
            return Response({'error': '権限がありません'}, status=status.HTTP_403_FORBIDDEN)

        year_month = request.query_params.get('year_month', date.today().strftime('%Y-%m'))
        year, month = map(int, year_month.split('-'))
        return Response({
            'year_month': year_month,
            'interval_threshold_hours': MIN_REST_INTERVAL_MINUTES // 60,
            'employees': self._overtime_rows(year, month),
        })

    @action(detail=False, methods=['get'], url_path='overtime-dashboard-csv')
    def overtime_dashboard_csv(self, request):
        """
        GET /api/v1/attendance/overtime-dashboard-csv/?year_month=2026-04
        36協定ダッシュボードと同じ内容を CSV でダウンロード
        """
        if not request.user.is_manager:
            return Response({'error': '権限がありません'}, status=status.HTTP_403_FORBIDDEN)

        year_month = request.query_params.get('year_month', date.today().strftime('%Y-%m'))
        year, month = map(int, year_month.split('-'))
        risk_label = {'green': '正常', 'yellow': '警告', 'red': '超過'}

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['対象月', year_month])
        writer.writerow([])
        writer.writerow(['社員番号', '氏名', '部署', '代表者', '月間残業(h)', '年間残業(h)', '状態',
                         '深夜労働(h)', '休日労働(h)', 'インターバル不足(回)'])
        for row in self._overtime_rows(year, month):
            writer.writerow([
                row['employee_number'], row['full_name'], row['department'], row['representative'],
                row['monthly_overtime_hours'], row['annual_overtime_hours'], risk_label[row['risk_level']],
                row['night_hours'], row['holiday_work_hours'], row['interval_shortage_count'],
            ])

        # BOM（Excel 文字化け防止の目印）は charset=utf-8-sig の指定で Django が自動的に付ける
        content  = output.getvalue()
        response = HttpResponse(content, content_type='text/csv; charset=utf-8-sig')
        response['Content-Disposition'] = f'attachment; filename="overtime_{year_month}.csv"'
        return response

    @action(detail=False, methods=['get'], url_path='template')
    def template(self, request):
        """
        GET /api/v1/attendance/template/?year=2026[&employee_id=xxx]
        OC 作業表テンプレートに勤怠データを書き込んで XLSX でダウンロード
        """
        import openpyxl

        year   = int(request.query_params.get('year', date.today().year))
        emp_id = request.query_params.get('employee_id')
        if emp_id and request.user.is_manager:
            from apps.employees.models import Employee
            employee = Employee.objects.filter(id=emp_id).first()
        else:
            employee = getattr(request.user, 'employee', None)
        if not employee:
            return Response({'error': '社員情報が見つかりません'}, status=status.HTTP_404_NOT_FOUND)

        # テンプレートを読み込む（ボリュームマウントで /app/template/ に配置済み）
        template_path = os.path.join(os.path.dirname(__file__), '..', '..', 'template', 'OC作業表（名前）2026年度.xlsx')
        template_path = os.path.normpath(template_path)
        try:
            wb = openpyxl.load_workbook(template_path)
        except FileNotFoundError:
            return Response({'error': 'テンプレートが見つかりません: ' + template_path},
                            status=status.HTTP_500_INTERNAL_SERVER_ERROR)

        # 全勤怠データを日付→レコードのマップに変換（年をまたぐ可能性があるため全件取得）
        existing: dict[date, AttendanceRecord] = {
            r.date: r
            for r in AttendanceRecord.objects.filter(employee=employee)
        }

        # OC作業表 カラム位置（1始まり Excel 列番号）
        COL_DATE      = 2   # B: 日付
        COL_CLOCK_IN  = 22  # V: 始業
        COL_CLOCK_OUT = 23  # W: 終業
        COL_BREAK     = 24  # X: 休憩
        COL_NOTE      = 21  # U: 備考
        DATA_START    = 6   # 6行目からデータ
        SKIP_SHEETS   = {'件番'}

        for sheet_name in wb.sheetnames:
            if sheet_name in SKIP_SHEETS:
                continue
            ws = wb[sheet_name]
            for row_num in range(DATA_START, ws.max_row + 1):
                cell_date = ws.cell(row=row_num, column=COL_DATE).value
                if cell_date is None:
                    continue
                # セル値が datetime または date のときのみ処理
                if isinstance(cell_date, datetime):
                    d = cell_date.date()
                elif isinstance(cell_date, date):
                    d = cell_date
                else:
                    continue

                rec = existing.get(d)
                if rec:
                    ws.cell(row=row_num, column=COL_CLOCK_IN).value  = rec.clock_in  or None
                    ws.cell(row=row_num, column=COL_CLOCK_OUT).value = rec.clock_out or None
                    if rec.break_minutes:
                        h, m = divmod(rec.break_minutes, 60)
                        ws.cell(row=row_num, column=COL_BREAK).value = time(h, m)
                    pj_codes = ' / '.join(pr.project.code for pr in rec.project_records.all())
                    ws.cell(row=row_num, column=COL_NOTE).value = pj_codes or rec.note or None
                else:
                    # データがない日はクリア
                    ws.cell(row=row_num, column=COL_CLOCK_IN).value  = None
                    ws.cell(row=row_num, column=COL_CLOCK_OUT).value = None
                    ws.cell(row=row_num, column=COL_BREAK).value     = None
                    ws.cell(row=row_num, column=COL_NOTE).value      = None

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        filename = f'OC作業表（{employee.full_name}）{year}年度.xlsx'
        response = HttpResponse(
            buf.read(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    @action(detail=False, methods=['get'], url_path='csv-export')
    def csv_export(self, request):
        """
        GET /api/v1/attendance/csv-export/?year_month=2026-04
        OC作業表と同じ列構造で CSV 出力（件番・始業・終業・休憩・就業時間・備考）
        """
        year_month = request.query_params.get('year_month', date.today().strftime('%Y-%m'))
        year, month = map(int, year_month.split('-'))
        employee = getattr(request.user, 'employee', None)
        if not employee:
            return Response({'error': '社員情報が登録されていません。'}, status=status.HTTP_404_NOT_FOUND)

        days_in_month = calendar.monthrange(year, month)[1]
        records_map   = {
            r.date: r
            for r in AttendanceRecord.objects.filter(
                employee=employee, date__year=year, date__month=month,
            )
        }
        weekdays = ['月', '火', '水', '木', '金', '土', '日']

        # 深夜・休日労働と勤務間インターバル（前月末日の終業も判定に使うので 1 日前から取得）
        first_day, last_day = month_range(year, month)
        prev_day_records = list(AttendanceRecord.objects.filter(
            employee=employee, date=first_day - timedelta(days=1),
        ))
        stats = monthly_worktime_stats(list(records_map.values()) + prev_day_records, year, month)
        hours = lambda minutes: round(minutes / 60, 2) if minutes else ''

        output = io.StringIO()
        writer = csv.writer(output)

        # ===== ヘッダー（OC作業表と同じ項目 ＋ 右端に深夜・休日・インターバル） =====
        writer.writerow(['氏名', employee.full_name])
        writer.writerow(['社員番号', employee.employee_number])
        writer.writerow(['部署', employee.department])
        writer.writerow([])
        writer.writerow(['日付', '曜日', '件番', '始業', '終業', '休憩', '就業時間(h)', '備考',
                         '深夜労働(h)', '休日労働(h)', '勤務間インターバル(h)', 'インターバル不足'])

        total_work = 0
        work_days  = 0
        for day in range(1, days_in_month + 1):
            d  = date(year, month, day)
            wd = weekdays[d.weekday()]
            r  = records_map.get(d)
            if r:
                ci   = r.clock_in.strftime('%H:%M')  if r.clock_in  else ''
                co   = r.clock_out.strftime('%H:%M') if r.clock_out else ''
                brk  = f'{r.break_minutes // 60}:{r.break_minutes % 60:02d}' if r.break_minutes else ''
                work = round(r.work_minutes / 60, 2) if r.work_minutes else ''
                pj   = ' / '.join(f'{pr.project.code}({pr.minutes}m)' for pr in r.project_records.all())
                note = r.note or ''
                if r.clock_in and r.clock_out:
                    total_work += r.work_minutes
                    work_days  += 1
            else:
                ci = co = brk = work = pj = note = ''
            day_stats = stats['per_day'].get(d, {})
            rest = day_stats.get('rest_minutes')
            writer.writerow([
                d.strftime('%Y/%m/%d'), wd, pj, ci, co, brk, work, note,
                hours(day_stats.get('night_minutes')), hours(day_stats.get('holiday_minutes')),
                round(rest / 60, 2) if rest is not None else '',
                '不足' if rest is not None and rest < stats['interval_threshold_minutes'] else '',
            ])

        writer.writerow([])
        writer.writerow(['出勤日数', f'{work_days}日',
                         '就業時間合計', f'{total_work // 60}:{total_work % 60:02d}'])
        fmt = lambda minutes: f'{minutes // 60}:{minutes % 60:02d}'
        writer.writerow(['深夜労働合計', fmt(stats['night_minutes']),
                         '休日労働合計', fmt(stats['holiday_work_minutes']),
                         'インターバル不足', f'{stats["interval_shortage_count"]}回'])

        # BOM（Excel 文字化け防止の目印）は charset=utf-8-sig の指定で Django が自動的に付ける
        content  = output.getvalue()
        filename = f'OC作業表（{employee.full_name}）{year_month}.csv'
        response = HttpResponse(content, content_type='text/csv; charset=utf-8-sig')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    @action(detail=False, methods=['get'], url_path='pdf-export')
    def pdf_export(self, request):
        """
        GET /api/v1/attendance/pdf-export/?year_month=2026-04
        OC作業表と同じ列構造で PDF 出力
        """
        from reportlab.lib.pagesizes import A4, landscape
        from reportlab.lib import colors
        from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from config.pdf_fonts import register_fonts
        register_fonts()  # 起動時登録済みだが冪等なので安全

        year_month = request.query_params.get('year_month', date.today().strftime('%Y-%m'))
        year, month = map(int, year_month.split('-'))
        employee = getattr(request.user, 'employee', None)
        if not employee:
            return Response({'error': '社員情報が登録されていません。'}, status=status.HTTP_404_NOT_FOUND)

        days_in_month = calendar.monthrange(year, month)[1]
        records_map   = {
            r.date: r
            for r in AttendanceRecord.objects.filter(
                employee=employee, date__year=year, date__month=month,
            )
        }
        weekdays = ['月', '火', '水', '木', '金', '土', '日']

        FONT = 'HeiseiKakuGo-W5'

        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf, pagesize=landscape(A4),
            leftMargin=12 * mm, rightMargin=12 * mm,
            topMargin=12 * mm, bottomMargin=12 * mm,
        )

        title_s = ParagraphStyle('t', fontName=FONT, fontSize=13, leading=18, spaceAfter=4)
        sub_s   = ParagraphStyle('s', fontName=FONT, fontSize=9,  leading=13)

        # 集計
        records_list  = list(records_map.values())
        total_work    = sum(r.work_minutes    for r in records_list)
        work_days     = sum(1 for r in records_list if r.clock_in and r.clock_out)

        elements = [
            Paragraph(f'OC作業表　{year}年{month}月', title_s),
            Paragraph(
                f'氏名: {employee.full_name}　社員番号: {employee.employee_number}　部署: {employee.department}',
                sub_s,
            ),
            Paragraph(
                f'出勤日数: {work_days}日　就業時間合計: {total_work // 60}:{total_work % 60:02d}',
                sub_s,
            ),
            Spacer(1, 5 * mm),
        ]

        # ===== テーブル（OC作業表と同じ列） =====
        header = ['日付', '曜', '件番', '始業', '終業', '休憩', '就業時間', '備考']
        rows   = [header]

        HEADER_BG  = colors.HexColor('#2E75B6')
        SAT_BG     = colors.HexColor('#D6E4FF')
        SUN_BG     = colors.HexColor('#FFE4E4')

        for day in range(1, days_in_month + 1):
            d  = date(year, month, day)
            wd = weekdays[d.weekday()]
            r  = records_map.get(d)
            if r:
                ci   = r.clock_in.strftime('%H:%M')  if r.clock_in  else ''
                co   = r.clock_out.strftime('%H:%M') if r.clock_out else ''
                brk  = f'{r.break_minutes // 60}:{r.break_minutes % 60:02d}' if r.break_minutes else ''
                work = f'{r.work_minutes // 60}:{r.work_minutes % 60:02d}' if r.work_minutes else ''
                pj   = ' / '.join(f'{pr.project.code}({pr.minutes}m)' for pr in r.project_records.all())
                note = r.note or ''
            else:
                ci = co = brk = work = pj = note = ''
            rows.append([d.strftime('%m/%d'), wd, pj, ci, co, brk, work, note])

        # 月次合計行
        rows.append([
            '合計', '', '', '', '', '',
            f'{total_work // 60}:{total_work % 60:02d}',
            f'{work_days}日出勤',
        ])

        col_widths = [16*mm, 10*mm, 28*mm, 16*mm, 16*mm, 14*mm, 16*mm, 60*mm]
        tbl = Table(rows, colWidths=col_widths, repeatRows=1)

        ts = [
            ('FONTNAME',   (0, 0), (-1, -1), FONT),
            ('FONTSIZE',   (0, 0), (-1,  0), 8),
            ('FONTSIZE',   (0, 1), (-1, -1), 7),
            ('TEXTCOLOR',  (0, 0), (-1,  0), colors.white),
            ('BACKGROUND', (0, 0), (-1,  0), HEADER_BG),
            ('ALIGN',      (0, 0), (-1, -1), 'CENTER'),
            ('ALIGN',      (7, 1), (7,  -1), 'LEFT'),
            ('VALIGN',     (0, 0), (-1, -1), 'MIDDLE'),
            ('GRID',       (0, 0), (-1, -1), 0.4, colors.HexColor('#AAAAAA')),
            ('ROWHEIGHT',  (0, 0), (-1, -1), 6.5 * mm),
            # 合計行
            ('BACKGROUND', (0, -1), (-1, -1), colors.HexColor('#E2EFDA')),
            ('FONTSIZE',   (0, -1), (-1, -1), 8),
            ('FONTNAME',   (0, -1), (-1, -1), FONT),
        ]
        for i, day in enumerate(range(1, days_in_month + 1), start=1):
            d = date(year, month, day)
            if d.weekday() == 5:
                ts.append(('BACKGROUND', (0, i), (-1, i), SAT_BG))
            elif d.weekday() == 6:
                ts.append(('BACKGROUND', (0, i), (-1, i), SUN_BG))

        tbl.setStyle(TableStyle(ts))
        elements.append(tbl)

        doc.build(elements)
        buf.seek(0)

        filename = f'OC作業表（{employee.full_name}）{year}-{month:02d}.pdf'
        response = HttpResponse(buf.read(), content_type='application/pdf')
        response['Content-Disposition'] = f'attachment; filename="{filename}"'
        return response

    @action(detail=False, methods=['post'], url_path='upload',
            parser_classes=[MultiPartParser, FormParser])
    def upload(self, request):
        """
        POST /api/v1/attendance/upload/
        XLSX または CSV をアップロードして勤怠データを一括登録・更新
        CSV 列順: 日付, 曜日, 出勤時刻, 退勤時刻, 休憩(分), 労働時間(分), 残業時間(分), プロジェクト, 備考
        """
        import openpyxl

        file = request.FILES.get('file')
        if not file:
            return Response({'error': 'ファイルが指定されていません'}, status=status.HTTP_400_BAD_REQUEST)

        emp_id = request.data.get('employee_id')
        if emp_id and request.user.is_manager:
            from apps.employees.models import Employee
            employee = Employee.objects.filter(id=emp_id).first()
        else:
            employee = getattr(request.user, 'employee', None)

        if not employee:
            return Response({'error': '社員情報が見つかりません'}, status=status.HTTP_404_NOT_FOUND)

        # ロック中（締め申請中・承認済）の年月。行ごとに DB を見なくて済むよう最初に 1 回だけ取得する
        locked = locked_months(employee)

        # 時刻パース共通関数
        def parse_time(val):
            if not val:
                return None
            if isinstance(val, time):
                return val
            if isinstance(val, datetime):
                return val.time()
            s = str(val).strip()
            if ':' in s:
                parts = s.split(':')
                return time(int(parts[0]), int(parts[1]))
            return None

        # 1行分のデータを DB に登録/更新する共通関数
        def upsert_row(date_val, clock_in_str, clock_out_str, break_min, project_code, note, context=''):
            if isinstance(date_val, datetime):
                d = date_val.date()
            elif isinstance(date_val, date):
                d = date_val
            elif isinstance(date_val, (int, float)):
                # Excel シリアル日付番号 → date に変換
                # openpyxl の data_only=True でフォーミュラキャッシュが整数のとき
                try:
                    from openpyxl.utils.datetime import from_excel
                    converted = from_excel(int(date_val))
                    d = converted.date() if hasattr(converted, 'date') else converted
                    # 1900年代など明らかに不正な場合はスキップ
                    if d.year < 2000:
                        return None
                except Exception:
                    raise ValueError(f'日付形式が不正: {date_val}')
            else:
                date_str = str(date_val).strip()
                for fmt in ('%Y/%m/%d', '%Y-%m-%d', '%m/%d/%Y', '%m/%d'):
                    try:
                        d = datetime.strptime(date_str, fmt).date()
                        break
                    except ValueError:
                        continue
                else:
                    raise ValueError(f'日付形式が不正: {date_val}')

            # 締め申請中・承認済の月の行は登録しない（エラー一覧に理由を出す）
            if (d.year, d.month) in locked:
                raise ValueError(f'{d:%Y/%m/%d}: ' + locked_message(d.year, d.month))

            ci = parse_time(clock_in_str)
            co = parse_time(clock_out_str)
            bm = int(float(str(break_min))) if break_min not in (None, '', '-') else 60

            project = None
            if project_code and str(project_code).strip() not in ('', '-'):
                project = Project.objects.filter(code=str(project_code).strip()).first()

            record, is_created = AttendanceRecord.objects.update_or_create(
                employee=employee,
                date=d,
                defaults=dict(
                    clock_in=ci,
                    clock_out=co,
                    break_minutes=bm,
                    note=str(note) if note else '',
                    status=AttendanceRecord.Status.CONFIRMED if ci and co else AttendanceRecord.Status.DRAFT,
                )
            )
            # プロジェクトコードがあれば作業時間を全労働時間として登録
            if project and ci and co:
                from datetime import datetime as _dt, date as _d
                _ci = _dt.combine(_d.today(), ci)
                _co = _dt.combine(_d.today(), co)
                work = max(0, int((_co - _ci).total_seconds() / 60) - bm)
                AttendanceProjectRecord.objects.update_or_create(
                    attendance=record,
                    project=project,
                    defaults={'minutes': work},
                )
            return is_created

        created = 0
        updated = 0
        errors  = []

        filename = file.name.lower()

        # ===== CSV =====
        if filename.endswith('.csv'):
            try:
                content = file.read().decode('utf-8-sig')  # BOM 付きも対応
                reader  = csv.reader(io.StringIO(content))
                for line_no, row in enumerate(reader, start=1):
                    if line_no == 1:
                        continue  # ヘッダー行をスキップ
                    if not row or not row[0].strip():
                        continue
                    try:
                        # 列: 日付, 曜日, 出勤, 退勤, 休憩(分), 労働(分), 残業(分), PJ, 備考
                        date_val     = row[0]
                        clock_in_str = row[2] if len(row) > 2 else ''
                        clock_out_str= row[3] if len(row) > 3 else ''
                        break_min    = row[4] if len(row) > 4 else 60
                        project_code = row[7] if len(row) > 7 else ''
                        note         = row[8] if len(row) > 8 else ''
                        result = upsert_row(date_val, clock_in_str, clock_out_str,
                                           break_min, project_code, note,
                                           context=f'行{line_no}')
                        if result is None:
                            pass  # 変換不可な日付（1900年代等）はスキップ
                        elif result:
                            created += 1
                        else:
                            updated += 1
                    except Exception as e:
                        errors.append(f'CSV {line_no}行目: {str(e)}')
            except UnicodeDecodeError:
                return Response({'error': 'CSV のエンコードは UTF-8 または Shift-JIS にしてください'}, status=status.HTTP_400_BAD_REQUEST)

        # ===== XLSX (OC作業表テンプレート対応) =====
        else:
            try:
                wb = openpyxl.load_workbook(file, data_only=True)
            except Exception:
                return Response({'error': '無効なXLSXファイルです'}, status=status.HTTP_400_BAD_REQUEST)

            def safe(row, idx, default=None):
                """tuple/list の安全なインデックスアクセス"""
                try:
                    return row[idx]
                except (IndexError, TypeError):
                    return default

            def parse_break_minutes(val):
                """
                休憩欄の値を分に変換
                '01:15:00' → 75, datetime.time(1,15) → 75, 1.25 → 75 など
                """
                if val is None or str(val).strip() in ('', '0', '0.0'):
                    return 60  # デフォルト60分
                if isinstance(val, (time, datetime)):
                    t = val.time() if isinstance(val, datetime) else val
                    return t.hour * 60 + t.minute
                s = str(val).strip()
                if ':' in s:
                    parts = s.split(':')
                    try:
                        return int(parts[0]) * 60 + int(parts[1])
                    except (ValueError, IndexError):
                        pass
                try:
                    # 時間数（小数）として解釈 e.g. 1.25 → 75分
                    return round(float(s) * 60)
                except ValueError:
                    return 60

            # OC作業表のカラム定義（0始まりインデックス）
            # 件番シートはプロジェクト一覧なので読み飛ばす
            OC_SKIP_SHEETS   = {'件番'}
            OC_DATE_COL      = 1   # B列: 日付
            OC_CLOCK_IN_COL  = 21  # V列: 始業
            OC_CLOCK_OUT_COL = 22  # W列: 終業
            OC_BREAK_COL     = 23  # X列: 休憩
            OC_NOTE_COL      = 20  # U列: 備考
            OC_PJCODE_ROW    = 3   # 件番ヘッダー行（0始まり → 実際の行3 = インデックス2）
            OC_DATA_START    = 6   # データ開始行（OC作業表は6行目から）

            for sheet in wb.worksheets:
                # 件番シート（プロジェクト一覧）はスキップ
                if sheet.title in OC_SKIP_SHEETS:
                    continue

                # プロジェクトコードを件番ヘッダー行から取得（行3=インデックス2）
                pj_header = list(sheet.iter_rows(
                    min_row=OC_PJCODE_ROW, max_row=OC_PJCODE_ROW, values_only=True
                ))
                project_code = ''
                if pj_header:
                    # 件番が入っているセルを探す（B列以降の最初の非Noneかつ文字列）
                    for cell_val in (pj_header[0] or []):
                        if cell_val and isinstance(cell_val, str) and len(cell_val) >= 4:
                            project_code = str(cell_val).strip()
                            break

                # データ行を処理
                for row in sheet.iter_rows(min_row=OC_DATA_START, values_only=True):
                    try:
                        date_val = safe(row, OC_DATE_COL)
                        if not date_val:
                            continue
                        # 曜日セルがNoneや空なら集計行なのでスキップ
                        weekday = safe(row, 2)
                        if weekday is None:
                            continue

                        clock_in_str  = safe(row, OC_CLOCK_IN_COL)
                        clock_out_str = safe(row, OC_CLOCK_OUT_COL)
                        break_min     = parse_break_minutes(safe(row, OC_BREAK_COL))
                        note          = str(safe(row, OC_NOTE_COL, '') or '')

                        # 出勤時刻も退勤時刻もなければスキップ（休日・空白行）
                        if not clock_in_str and not clock_out_str:
                            continue

                        result = upsert_row(
                            date_val, clock_in_str, clock_out_str,
                            break_min, project_code, note,
                            context=f'シート「{sheet.title}」',
                        )
                        if result is None:
                            pass  # 変換不可な日付はスキップ
                        elif result:
                            created += 1
                        else:
                            updated += 1
                    except Exception as e:
                        errors.append(f'シート「{sheet.title}」: {str(e)}')

        return Response({'created': created, 'updated': updated, 'errors': errors})

    # ── 作業表取り込み（解析 → 確認画面 → 登録 の 2 ステップ） ──────────────

    def _target_employee(self, request):
        """取り込み対象の社員。管理職だけが employee_id で他の社員を指定できる。"""
        emp_id = request.data.get('employee_id')
        if emp_id and request.user.is_manager:
            from apps.employees.models import Employee
            return Employee.objects.filter(id=emp_id).first()
        return getattr(request.user, 'employee', None)

    @action(detail=False, methods=['post'], url_path='worksheet-preview',
            parser_classes=[MultiPartParser, FormParser])
    def worksheet_preview(self, request):
        """
        POST /api/v1/attendance/worksheet-preview/
        OC作業表（XLSX）を解析し、登録される内容の一覧を返す。この時点では DB に何も書き込まない。
        """
        file = request.FILES.get('file')
        if not file:
            return Response({'error': 'ファイルが指定されていません'}, status=status.HTTP_400_BAD_REQUEST)
        if not file.name.lower().endswith('.xlsx'):
            return Response({'error': '作業表は XLSX 形式でアップロードしてください'},
                            status=status.HTTP_400_BAD_REQUEST)

        employee = self._target_employee(request)
        if not employee:
            return Response({'error': '社員情報が見つかりません'}, status=status.HTTP_404_NOT_FOUND)

        try:
            parsed = parse_worksheet(file)
        except Exception:
            return Response({'error': '無効なXLSXファイルです'}, status=status.HTTP_400_BAD_REQUEST)

        if not parsed['projects'] and not parsed['attendance']:
            return Response({'error': '登録できるデータが見つかりません。OC作業表の形式か確認してください。'},
                            status=status.HTTP_400_BAD_REQUEST)
        return Response(build_preview(parsed, employee))

    @action(detail=False, methods=['post'], url_path='worksheet-commit')
    def worksheet_commit(self, request):
        """
        POST /api/v1/attendance/worksheet-commit/
        確認画面でチェックが付いたプロジェクト・管理者・勤怠だけを登録する。
        """
        employee = self._target_employee(request)
        if not employee:
            return Response({'error': '社員情報が見つかりません'}, status=status.HTTP_404_NOT_FOUND)

        serializer = WorksheetCommitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        # 締め申請中・承認済の月が 1 日でも含まれていたら、何も登録せずにエラーにする
        # （一部だけ登録されると、どこまで入ったか分かりにくくなるため）
        locked = locked_months(employee)
        blocked = sorted({
            (a['date'].year, a['date'].month)
            for a in serializer.validated_data.get('attendance', [])
            if (a['date'].year, a['date'].month) in locked
        })
        if blocked:
            months = '、'.join(f'{y}年{m}月' for y, m in blocked)
            raise MonthLockedError(
                f'{months}の勤怠は締め申請中または承認済のため取り込めません。'
                '該当する月のチェックを外すか、差戻し・承認取消のあとに取り込んでください。'
            )

        result = commit_worksheet(serializer.validated_data, employee)
        return Response(result)


class AttendanceModRequestViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    serializer_class   = AttendanceModRequestSerializer
    permission_classes = [IsNotCustomer]

    def get_queryset(self):
        user = self.request.user
        if user.is_manager:
            return AttendanceModRequest.objects.all()
        return AttendanceModRequest.objects.filter(applicant__user=user)

    def perform_create(self, serializer):
        # 締め申請中・承認済の月の勤怠には打刻修正申請を出せない
        attendance = serializer.validated_data['attendance']
        ensure_month_editable(attendance.employee, attendance.date)
        serializer.save(applicant=self.request.user.employee)
        employee = self.request.user.employee
        for manager in employee.managers.all():
            Notification.send(
                user=manager.user,
                type_=Notification.NotificationType.ATTENDANCE_MOD,
                title='打刻修正申請',
                message=f'{employee.full_name}さんから打刻修正申請が届きました。',
                related_url='/attendance/modification',
            )

    @action(detail=True, methods=['patch'], url_path='approve')
    def approve(self, request, pk=None):
        """PATCH /api/v1/attendance/modification-requests/{id}/approve/"""
        if not request.user.is_manager:
            return Response({'error': '権限がありません'}, status=status.HTTP_403_FORBIDDEN)
        mod = self.get_object()
        if mod.status != AttendanceModRequest.Status.PENDING:
            return Response({'error': '申請中のものだけ承認できます'}, status=status.HTTP_400_BAD_REQUEST)

        action_type = request.data.get('action', 'approve')
        if action_type == 'approve':
            # 承認すると勤怠が書き換わるので、締め申請中・承認済の月は承認できない（却下は可能）
            ensure_month_editable(mod.attendance.employee, mod.attendance.date)
            mod.status      = AttendanceModRequest.Status.APPROVED
            mod.approver    = request.user.employee
            mod.approved_at = timezone.now()
            mod.save()
            # 勤怠記録に反映
            mod.attendance.clock_in  = mod.requested_clock_in
            mod.attendance.clock_out = mod.requested_clock_out
            mod.attendance.status    = AttendanceRecord.Status.MODIFIED
            mod.attendance.save()
            msg = '打刻修正申請が承認されました'
        else:
            mod.status = AttendanceModRequest.Status.REJECTED
            mod.save()
            msg = '打刻修正申請が却下されました'

        Notification.send(
            user=mod.applicant.user,
            type_=Notification.NotificationType.ATTENDANCE_MOD,
            title=msg,
            message=msg,
            related_url='/attendance/calendar',
        )
        return Response(AttendanceModRequestSerializer(mod).data)
