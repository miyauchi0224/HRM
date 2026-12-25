"""
attendance/serializers.py

プロジェクト・タスク・勤怠関連のシリアライザー定義。

設計ポイント:
  - ProjectSerializer は SerializerMethodField（読み取り専用）でレスポンスを返し、
    create/update 内で self.initial_data から primary_manager_ids を取り出して
    ProjectManager 中間テーブルを操作する（M2M 管理者パターン）。
  - AttendanceRecordSerializer は project_records のネスト書き込みに対応。
    validate() でプロジェクト合計分数 ≦ 労働時間を検証する。
"""
from django.db import transaction
from rest_framework import serializers
from .models import (
    AttendanceRecord, AttendanceProjectRecord, AttendanceModRequest,
    Project, ProjectTask, ProjectManager,
)
from datetime import date


# ─── プロジェクト関連 ──────────────────────────────────────────────────────

class ManagerDetailSerializer(serializers.Serializer):
    """管理者の id / full_name を返す軽量シリアライザー"""
    id        = serializers.UUIDField()
    full_name = serializers.CharField()


class ProjectSerializer(serializers.ModelSerializer):
    """
    プロジェクトのシリアライザー。

    管理者は ProjectManager 中間テーブルで管理（M2M）。
    読み取り: SerializerMethodField で primary_managers / secondary_managers を返す。
    書き込み: create / update で self.initial_data から *_ids リストを受け取り
              ProjectManager レコードを洗い替えする。
    """

    # 主管理者・従管理者のオブジェクトリスト（画面表示用）
    primary_managers   = serializers.SerializerMethodField()
    secondary_managers = serializers.SerializerMethodField()

    # 主管理者・従管理者の ID リスト（フロントのフォーム初期値に使用）
    primary_manager_ids   = serializers.SerializerMethodField()
    secondary_manager_ids = serializers.SerializerMethodField()

    # タスク件数（一覧カードに表示）
    task_count = serializers.SerializerMethodField()

    # 後方互換: 旧 manager FK 廃止後も一部 UI が参照するため主管理者1件目を返す
    manager      = serializers.SerializerMethodField()
    manager_name = serializers.SerializerMethodField()

    class Meta:
        model  = Project
        fields = [
            'id', 'code', 'name', 'description',
            'manager', 'manager_name',
            'primary_managers', 'secondary_managers',
            'primary_manager_ids', 'secondary_manager_ids',
            'is_active', 'start_date', 'end_date', 'task_count',
        ]

    # ── SerializerMethodField 実装 ──

    def get_primary_managers(self, obj):
        """主管理者リストを [{id, full_name}] 形式で返す"""
        pms = obj.project_managers.filter(
            role=ProjectManager.Role.PRIMARY
        ).select_related('employee')
        return [{'id': str(pm.employee.id), 'full_name': pm.employee.full_name} for pm in pms]

    def get_secondary_managers(self, obj):
        """従管理者リストを [{id, full_name}] 形式で返す"""
        pms = obj.project_managers.filter(
            role=ProjectManager.Role.SECONDARY
        ).select_related('employee')
        return [{'id': str(pm.employee.id), 'full_name': pm.employee.full_name} for pm in pms]

    def get_primary_manager_ids(self, obj):
        return [str(pm.employee.id)
                for pm in obj.project_managers.filter(role=ProjectManager.Role.PRIMARY)]

    def get_secondary_manager_ids(self, obj):
        return [str(pm.employee.id)
                for pm in obj.project_managers.filter(role=ProjectManager.Role.SECONDARY)]

    def get_manager(self, obj):
        """後方互換: 主管理者1件目の ID を返す"""
        pm = obj.project_managers.filter(role=ProjectManager.Role.PRIMARY).first()
        return str(pm.employee.id) if pm else None

    def get_manager_name(self, obj):
        """後方互換: 主管理者1件目の氏名を返す"""
        pm = obj.project_managers.filter(
            role=ProjectManager.Role.PRIMARY
        ).select_related('employee').first()
        return pm.employee.full_name if pm else None

    def get_task_count(self, obj):
        return obj.tasks.count()

    # ── 書き込み処理 ──

    def create(self, validated_data):
        """
        プロジェクト作成後、*_ids を ProjectManager 中間テーブルに登録する。

        SerializerMethodField は read_only のため validated_data に含まれない。
        代わりに self.initial_data（生リクエストデータ）から取得する。
        """
        primary_ids   = self.initial_data.get('primary_manager_ids', []) or []
        secondary_ids = self.initial_data.get('secondary_manager_ids', []) or []

        with transaction.atomic():
            instance = super().create(validated_data)
            _set_project_managers(instance, primary_ids, secondary_ids)
        return instance

    @transaction.atomic
    def update(self, instance, validated_data):
        """
        プロジェクト更新時、*_ids が送られた場合は管理者を入れ替える。
        None の場合（キー未送信）はその役割の現在の管理者を維持する。
        """
        primary_ids   = self.initial_data.get('primary_manager_ids',   None)
        secondary_ids = self.initial_data.get('secondary_manager_ids', None)

        instance = super().update(instance, validated_data)

        if primary_ids is None and secondary_ids is None:
            return instance

        current = list(instance.project_managers.values_list('employee_id', 'role'))
        if primary_ids is None:
            primary_ids = [e for e, r in current if r == ProjectManager.Role.PRIMARY]
        if secondary_ids is None:
            secondary_ids = [e for e, r in current if r == ProjectManager.Role.SECONDARY]
        _set_project_managers(instance, primary_ids, secondary_ids)
        return instance


def _set_project_managers(project, primary_ids, secondary_ids):
    """
    プロジェクトの主・従管理者を、指定どおりの顔ぶれにする。

    ProjectManager は論理削除のため、外した人の行が (project, employee) の一意制約に残る。
    行を作り直すと「一度外した人を戻す」「主と従を入れ替える」ときに一意制約違反（500）になるので、
    既存の行（削除済みを含む）があればそれを使い回し、役割を更新して復活させる。
    両方に入っている人は主として扱う。
    """
    primary = list(dict.fromkeys(str(e) for e in primary_ids))
    secondary = [e for e in dict.fromkeys(str(e) for e in secondary_ids) if e not in primary]
    desired = {e: ProjectManager.Role.PRIMARY for e in primary}
    desired.update({e: ProjectManager.Role.SECONDARY for e in secondary})

    rows = {str(pm.employee_id): pm for pm in ProjectManager.all_objects.filter(project=project)}
    for emp_id, pm in rows.items():
        role = desired.get(emp_id)
        if role is None:
            if not pm.is_deleted:
                pm.soft_delete()
        elif pm.is_deleted or pm.role != role:
            pm.role = role
            pm.is_deleted = False
            pm.deleted_at = None
            pm.deleted_by = None
            pm.save(update_fields=['role', 'is_deleted', 'deleted_at', 'deleted_by'])
    for emp_id, role in desired.items():
        if emp_id not in rows:
            ProjectManager.objects.create(project=project, employee_id=emp_id, role=role)


class ProjectTaskSerializer(serializers.ModelSerializer):
    """プロジェクトタスクのシリアライザー"""
    assignee_name = serializers.CharField(source='assignee.full_name', read_only=True, default=None)
    status_label  = serializers.CharField(source='get_status_display', read_only=True)
    project_code  = serializers.CharField(source='project.code', read_only=True)
    project_name  = serializers.CharField(source='project.name', read_only=True)

    class Meta:
        model  = ProjectTask
        fields = [
            'id', 'project', 'project_code', 'project_name',
            'title', 'description', 'assignee', 'assignee_name',
            'status', 'status_label', 'start_date', 'end_date',
            'progress', 'order', 'created_at',
        ]
        read_only_fields = ['id', 'created_at']


# ─── 勤怠関連 ─────────────────────────────────────────────────────────────

class AttendanceProjectRecordSerializer(serializers.ModelSerializer):
    """勤怠レコードに紐づくプロジェクト別作業時間"""
    project_code = serializers.CharField(source='project.code', read_only=True)
    project_name = serializers.CharField(source='project.name', read_only=True)

    class Meta:
        model  = AttendanceProjectRecord
        fields = ['id', 'project', 'project_code', 'project_name', 'minutes']


class AttendanceRecordSerializer(serializers.ModelSerializer):
    """
    勤怠レコード（1社員 × 1日）シリアライザー。

    project_records のネスト書き込みに対応。
    validate() でプロジェクト合計分数 ≦ 実労働時間を検証する。
    """
    project_records  = AttendanceProjectRecordSerializer(many=True, required=False)
    work_minutes     = serializers.IntegerField(read_only=True)
    overtime_minutes = serializers.IntegerField(read_only=True)
    holiday_work_minutes = serializers.IntegerField(read_only=True)
    late_night_minutes   = serializers.IntegerField(read_only=True)

    class Meta:
        model  = AttendanceRecord
        fields = [
            'id', 'date', 'clock_in', 'clock_out',
            'stamped_clock_in', 'stamped_clock_out',
            'break_minutes', 'status', 'note', 'project_records',
            'work_minutes', 'overtime_minutes', 'holiday_work_minutes', 'late_night_minutes',
            'day_type', 'rest_interval_minutes',
            'clock_in_ip', 'clock_out_ip',
            'clock_in_latitude', 'clock_in_longitude', 'clock_out_latitude', 'clock_out_longitude',
        ]
        read_only_fields = [
            'id', 'status', 'rest_interval_minutes', 'clock_in_ip', 'clock_out_ip',
            'clock_in_latitude', 'clock_in_longitude', 'clock_out_latitude', 'clock_out_longitude',
        ]

    def validate_day_type(self, value):
        """日の区分は割増賃金に影響するため、管理職以上のみ変更できる"""
        request = self.context.get('request')
        current = getattr(self.instance, 'day_type', None)
        if value != current and not (request and request.user.is_manager):
            raise serializers.ValidationError('日の区分は管理職以上のみ変更できます')
        return value

    def validate(self, data):
        """プロジェクト作業合計が実労働時間を超えないことを検証"""
        project_records = data.get('project_records')
        if not project_records:
            return data

        # 更新中の値 or 既存値を使って実労働時間を計算
        clock_in  = data.get('clock_in')  or getattr(self.instance, 'clock_in',  None)
        clock_out = data.get('clock_out') or getattr(self.instance, 'clock_out', None)
        break_min = data.get('break_minutes') or getattr(self.instance, 'break_minutes', 60)

        if clock_in and clock_out:
            from datetime import datetime, date as d
            ci = datetime.combine(d.today(), clock_in)
            co = datetime.combine(d.today(), clock_out)
            work_min  = max(0, int((co - ci).total_seconds() / 60) - break_min)
            total_pj  = sum(pr['minutes'] for pr in project_records)
            if total_pj > work_min:
                raise serializers.ValidationError(
                    f'プロジェクト合計（{total_pj}分）が労働時間（{work_min}分）を超えています。'
                )
        return data

    @transaction.atomic
    def update(self, instance, validated_data):
        """
        project_records は一旦全削除して再登録（洗い替え）。
        論理削除だと (attendance, project) の一意制約に古い行が残り、
        同じプロジェクトで 2 回目に保存したときに 500 になるため、明細は物理削除する。
        """
        project_records_data = validated_data.pop('project_records', None)
        instance = super().update(instance, validated_data)
        if project_records_data is not None:
            AttendanceProjectRecord.all_objects.filter(attendance=instance).hard_delete()
            for pr in project_records_data:
                AttendanceProjectRecord.objects.create(attendance=instance, **pr)
        return instance


class LocationSerializer(serializers.Serializer):
    """打刻時の位置（ブラウザで許可された場合のみ送られる）。7桁以上の小数は6桁に丸める"""
    latitude  = serializers.FloatField(required=False, allow_null=True, min_value=-90, max_value=90)
    longitude = serializers.FloatField(required=False, allow_null=True, min_value=-180, max_value=180)

    def validate(self, data):
        from decimal import Decimal
        for key in ('latitude', 'longitude'):
            if data.get(key) is not None:
                data[key] = Decimal(str(round(data[key], 6)))
        return data


class ClockInSerializer(LocationSerializer):
    """出勤打刻リクエスト用シリアライザー"""
    note = serializers.CharField(required=False, allow_blank=True)


class ClockOutSerializer(LocationSerializer):
    """退勤打刻リクエスト用シリアライザー（休憩時間を受け取る）"""
    break_minutes = serializers.IntegerField(default=60, min_value=0)


class AttendanceModRequestSerializer(serializers.ModelSerializer):
    """打刻修正申請シリアライザー"""
    applicant_name = serializers.CharField(source='applicant.full_name', read_only=True)
    # 申請対象日を日付として返す（勤怠レコード経由）
    date = serializers.DateField(source='attendance.date', read_only=True)

    class Meta:
        model  = AttendanceModRequest
        fields = [
            'id', 'attendance', 'date', 'applicant_name',
            'requested_clock_in', 'requested_clock_out',
            'reason', 'status', 'approved_at', 'created_at',
        ]
        read_only_fields = ['id', 'status', 'approved_at', 'created_at']


class AttendanceSummarySerializer(serializers.Serializer):
    """月次勤怠サマリー（集計値）シリアライザー"""
    year_month             = serializers.CharField()
    total_work_days        = serializers.IntegerField()
    total_work_minutes     = serializers.IntegerField()
    total_overtime_minutes = serializers.IntegerField()
    overtime_alert         = serializers.BooleanField()  # 36協定超過フラグ
