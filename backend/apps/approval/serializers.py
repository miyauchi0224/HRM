from django.utils import timezone
from rest_framework import serializers
from .models import (
    ApprovalRequest, ApprovalStep, ApprovalTemplate, ApprovalAttachment, ApprovalDelegation,
)
from apps.employees.models import Employee


class ApprovalAttachmentSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.CharField(source='uploaded_by.full_name', read_only=True, default=None)

    class Meta:
        model  = ApprovalAttachment
        fields = ['id', 'file', 'file_name', 'file_size', 'content_type',
                  'uploaded_by', 'uploaded_by_name', 'uploaded_at']
        read_only_fields = ['id', 'uploaded_at', 'uploaded_by_name']


class ApprovalTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ApprovalTemplate
        fields = '__all__'


class ApprovalStepSerializer(serializers.ModelSerializer):
    approver_name = serializers.CharField(source='approver.full_name', read_only=True)
    step_role_label = serializers.CharField(source='get_step_role_display', read_only=True)
    # 代理承認の記録: 実際に処理した人と「代理だったか」を画面に返す
    decided_by_name = serializers.CharField(source='decided_by.full_name', read_only=True, default=None)
    is_proxy = serializers.BooleanField(read_only=True)

    class Meta:
        model = ApprovalStep
        fields = ['id', 'approver', 'approver_name', 'step_role', 'step_role_label',
                  'order', 'decision', 'comment', 'decided_at',
                  'decided_by', 'decided_by_name', 'is_proxy']
        read_only_fields = ['decided_by']


class ApprovalRequestSerializer(serializers.ModelSerializer):
    applicant_name = serializers.CharField(source='applicant.full_name', read_only=True)
    steps = ApprovalStepSerializer(many=True, read_only=True)
    file_attachments = ApprovalAttachmentSerializer(many=True, read_only=True)
    approver_ids = serializers.ListField(
        child=serializers.UUIDField(), write_only=True, required=False
    )

    class Meta:
        model = ApprovalRequest
        fields = [
            'id', 'title', 'category', 'applicant', 'applicant_name', 'template',
            'amount', 'content', 'attachments', 'status', 'submitted_at',
            'created_at', 'updated_at', 'steps', 'approver_ids', 'file_attachments',
        ]
        read_only_fields = ['applicant', 'status', 'submitted_at', 'file_attachments']

    def create(self, validated_data):
        approver_ids = validated_data.pop('approver_ids', [])
        request_obj = super().create(validated_data)
        for i, emp_id in enumerate(approver_ids):
            try:
                emp = Employee.objects.get(id=emp_id)
                ApprovalStep.objects.create(request=request_obj, approver=emp, order=i + 1)
            except Employee.DoesNotExist:
                pass
        return request_obj


class ApprovalDelegationSerializer(serializers.ModelSerializer):
    """
    代理承認の設定（委任）用シリアライザー。

    delegator（委任元）は省略すると「ログイン中の本人」になる（views 側で補う）。
    他人の委任を登録できるのは人事だけ、というチェックも views 側で行う。
    """
    delegator = serializers.PrimaryKeyRelatedField(queryset=Employee.objects.all(), required=False)
    delegator_name = serializers.CharField(source='delegator.full_name', read_only=True)
    delegate_name = serializers.CharField(source='delegate.full_name', read_only=True)
    created_by_name = serializers.SerializerMethodField()
    # 期間の状態: scheduled=開始前 / active=有効 / expired=終了
    period_status = serializers.SerializerMethodField()
    # ログイン中のユーザーから見た向き: given=自分が任せた / received=自分が任された / other=他人同士（人事の一覧用）
    direction = serializers.SerializerMethodField()
    # ログイン中のユーザーが変更・解除できるか（委任元本人か人事）
    can_manage = serializers.SerializerMethodField()

    class Meta:
        model = ApprovalDelegation
        fields = ['id', 'delegator', 'delegator_name', 'delegate', 'delegate_name',
                  'start_date', 'end_date', 'reason', 'period_status',
                  'direction', 'can_manage', 'created_by_name', 'created_at']
        read_only_fields = ['id', 'created_at']

    def _request_user(self):
        request = self.context.get('request')
        return getattr(request, 'user', None)

    def get_direction(self, obj):
        user = self._request_user()
        if user is None:
            return 'other'
        if obj.delegator.user_id == user.id:
            return 'given'
        if obj.delegate.user_id == user.id:
            return 'received'
        return 'other'

    def get_can_manage(self, obj):
        user = self._request_user()
        if user is None:
            return False
        return bool(user.is_hr or obj.delegator.user_id == user.id)

    def get_created_by_name(self, obj):
        employee = getattr(obj.created_by, 'employee', None) if obj.created_by else None
        return employee.full_name if employee else None

    def get_period_status(self, obj):
        today = timezone.localdate()
        if today < obj.start_date:
            return 'scheduled'
        if today > obj.end_date:
            return 'expired'
        return 'active'

    def validate(self, data):
        # PATCH（一部だけ更新）のときは、送られてこなかった項目を既存の値で補って検証する
        def current(name):
            if name in data:
                return data[name]
            return getattr(self.instance, name, None) if self.instance else None

        delegator, delegate = current('delegator'), current('delegate')
        start, end = current('start_date'), current('end_date')

        if delegator and delegate and delegator.pk == delegate.pk:
            raise serializers.ValidationError({'delegate': '自分自身を代理人にすることはできません'})
        if start and end and start > end:
            raise serializers.ValidationError({'end_date': '終了日は開始日以降の日付にしてください'})
        if end and end < timezone.localdate():
            raise serializers.ValidationError({'end_date': '終了日が過去の日付です'})
        if delegate is not None and 'delegate' in data:
            # ログインできない人・社外の人には委任できない
            if delegate.user.is_customer:
                raise serializers.ValidationError({'delegate': '顧客アカウントを代理人にすることはできません'})
            if not delegate.user.is_active or delegate.retire_date is not None:
                raise serializers.ValidationError({'delegate': '退職済み・無効なアカウントを代理人にすることはできません'})
        return data
