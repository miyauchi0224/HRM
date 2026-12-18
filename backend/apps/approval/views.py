from django.db.models import Q
from django.utils import timezone
from django.http import FileResponse
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied, ValidationError
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.parsers import MultiPartParser, FormParser

from .models import (
    ApprovalRequest, ApprovalStep, ApprovalTemplate, ApprovalAttachment, ApprovalDelegation,
)
from .serializers import (
    ApprovalRequestSerializer, ApprovalTemplateSerializer, ApprovalAttachmentSerializer,
    ApprovalDelegationSerializer,
)
from .delegation import acting_approver_ids, get_active_delegates, get_delegators
from apps.employees.models import Employee
from apps.notifications.models import Notification
from apps.accounts.permissions import IsNotCustomer
from apps.common.mixins import SoftDeleteViewSetMixin


def notify_step_approver(step, title, message):
    """
    承認ステップの承認者に「承認依頼」を通知する。
    承認者に有効な代理人がいる場合は、代理人にも同じ依頼を送る（不在でも承認が止まらないように）。
    """
    Notification.send(
        user=step.approver.user,
        type_=Notification.NotificationType.EXPENSE_REQUEST,
        title=title, message=message, related_url='/approval',
    )
    for delegate in get_active_delegates(step.approver).select_related('user'):
        Notification.send(
            user=delegate.user,
            type_=Notification.NotificationType.EXPENSE_REQUEST,
            title=f'{title}（代理）',
            message=f'{message}（{step.approver.full_name}さんの代理）',
            related_url='/approval',
        )


class ApprovalTemplateViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    queryset = ApprovalTemplate.objects.filter(is_active=True)
    serializer_class = ApprovalTemplateSerializer
    permission_classes = [IsNotCustomer]


class ApprovalRequestViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    serializer_class = ApprovalRequestSerializer
    permission_classes = [IsNotCustomer]

    def get_queryset(self):
        user = self.request.user
        qs = ApprovalRequest.objects.select_related('applicant', 'template').prefetch_related('steps')
        if user.is_manager:
            return qs.all()
        # 一般社員: 自分の申請 + 自分（または代理している承認者）が承認ルートに入っている申請。
        # 代理人が管理職でなくても、代理している案件は開けるようにする。
        return qs.filter(
            Q(applicant__user=user) | Q(steps__approver_id__in=acting_approver_ids(user))
        ).distinct()

    def perform_create(self, serializer):
        serializer.save(applicant=self.request.user.employee)

    @action(detail=False, methods=['post'], url_path='build-default-steps')
    def build_default_steps(self, request):
        """
        申請者の組織階層から承認ルートを自動構築して返す。
        フロー: 上司(supervisor) → 部門長(manager) → 財務(accounting)
        """
        try:
            employee = request.user.employee
        except Exception:
            return Response({'error': '社員情報が見つかりません'}, status=status.HTTP_403_FORBIDDEN)

        steps = []
        # 1. 上司（直属マネージャーの中で最初の supervisor/manager）
        for mgr in employee.managers.select_related('user').all():
            if mgr.user.role in ('supervisor', 'manager', 'hr', 'accounting', 'admin'):
                steps.append({
                    'employee_id': str(mgr.id),
                    'name': mgr.full_name,
                    'step_role': 'supervisor',
                    'order': 1,
                })
                break

        # 2. 部門長（上司の上司、または manager ロール）
        from apps.employees.models import Employee as EmployeeModel
        managers_of_managers = EmployeeModel.objects.filter(
            subordinates__in=employee.managers.all(),
            user__role__in=('manager', 'hr', 'admin'),
        ).distinct()
        for mgr in managers_of_managers:
            if not any(s['employee_id'] == str(mgr.id) for s in steps):
                steps.append({
                    'employee_id': str(mgr.id),
                    'name': mgr.full_name,
                    'step_role': 'manager',
                    'order': 2,
                })
                break

        # 3. 財務（accounting または hr ロールを持つ社員）
        accounting_emp = EmployeeModel.objects.filter(
            user__role__in=('accounting', 'hr')
        ).first()
        if accounting_emp and not any(s['employee_id'] == str(accounting_emp.id) for s in steps):
            steps.append({
                'employee_id': str(accounting_emp.id),
                'name': accounting_emp.full_name,
                'step_role': 'accounting',
                'order': 3,
            })

        return Response({'steps': steps})

    @action(detail=True, methods=['post'], url_path='submit')
    def submit(self, request, pk=None):
        """下書きを申請中に変更"""
        obj = self.get_object()
        if obj.status != ApprovalRequest.Status.DRAFT:
            return Response({'error': '下書きのみ申請できます'}, status=status.HTTP_400_BAD_REQUEST)
        obj.status = ApprovalRequest.Status.PENDING
        obj.submitted_at = timezone.now()
        obj.save()
        for step in obj.steps.filter(order=1):
            notify_step_approver(
                step, '稟議申請',
                f'{obj.applicant.full_name}さんから稟議申請「{obj.title}」が届きました',
            )
        return Response(ApprovalRequestSerializer(obj).data)

    @action(detail=False, methods=['get'], url_path='pending-for-me')
    def pending_for_me(self, request):
        """
        GET /api/v1/approval/requests/pending-for-me/
        「いま自分の承認番になっている」審査中の申請を返す。
        自分が承認者のものに加えて、代理している承認者の分も含む。
        各申請には my_step（どのステップを・誰の代理で処理するか）を付ける。
        """
        employee = getattr(request.user, 'employee', None)
        if employee is None:
            return Response([])

        acting_ids = set(acting_approver_ids(request.user))
        qs = (ApprovalRequest.objects
              .filter(status=ApprovalRequest.Status.PENDING,
                      steps__approver_id__in=acting_ids,
                      steps__decision=ApprovalStep.Decision.PENDING)
              .select_related('applicant', 'template')
              .prefetch_related('steps__approver', 'steps__decided_by', 'file_attachments')
              .distinct())

        results = []
        for obj in qs:
            # 「現在の承認番」= まだ未決のステップのうち順番が一番早いもの
            pending_steps = [s for s in obj.steps.all() if s.decision == ApprovalStep.Decision.PENDING]
            current = min(pending_steps, key=lambda s: s.order, default=None)
            if current is None or current.approver_id not in acting_ids:
                continue  # まだ前の承認者の番
            is_proxy = current.approver_id != employee.pk
            if is_proxy and obj.applicant_id == employee.pk:
                continue  # 自分の申請は代理承認できないので一覧にも出さない
            data = ApprovalRequestSerializer(obj, context={'request': request}).data
            data['my_step'] = {
                'step_id': str(current.id),
                'order': current.order,
                'is_proxy': is_proxy,
                'approver': str(current.approver_id),
                'approver_name': current.approver.full_name,
            }
            results.append(data)
        return Response(results)

    @action(detail=True, methods=['patch'], url_path='decide')
    def decide(self, request, pk=None):
        """承認者が承認/却下する"""
        obj = self.get_object()
        if obj.status != ApprovalRequest.Status.PENDING:
            return Response({'error': '審査中の申請のみ操作できます'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            employee = request.user.employee
        except Exception:
            return Response({'error': '社員情報が見つかりません'}, status=status.HTTP_403_FORBIDDEN)

        # 自分が承認者のステップ、または「代理している承認者」のステップを探す（順番が早いものを優先）
        step = (obj.steps
                .filter(approver_id__in=acting_approver_ids(request.user),
                        decision=ApprovalStep.Decision.PENDING)
                .select_related('approver__user')
                .order_by('order')
                .first())
        if not step:
            return Response({'error': 'この申請の承認者ではありません'}, status=status.HTTP_403_FORBIDDEN)

        # 代理承認かどうか（承認者本人ではない人が処理する場合）
        is_proxy = step.approver_id != employee.pk
        if is_proxy and obj.applicant_id == employee.pk:
            # 自分で出した申請を、上司の代理として自分で通すことはできない（不正防止）
            return Response({'error': '自分の申請を代理で承認・却下することはできません'},
                            status=status.HTTP_403_FORBIDDEN)

        decision = request.data.get('decision', 'approved')
        if decision not in (ApprovalStep.Decision.APPROVED, ApprovalStep.Decision.REJECTED):
            return Response({'error': 'decision は approved か rejected を指定してください'},
                            status=status.HTTP_400_BAD_REQUEST)
        step.decision = decision
        step.comment = request.data.get('comment', '')
        step.decided_at = timezone.now()
        step.decided_by = employee  # 「誰が処理したか」を履歴に残す（代理なら代理人）
        step.save()

        if is_proxy:
            # 委任元（本来の承認者）に、代理で処理されたことを知らせる
            decision_label = '承認' if decision == ApprovalStep.Decision.APPROVED else '却下'
            Notification.send(
                user=step.approver.user,
                type_=Notification.NotificationType.SYSTEM,
                title=f'代理{decision_label}のお知らせ',
                message=f'{employee.full_name}さんがあなたの代理で稟議「{obj.title}」を{decision_label}しました',
                related_url='/approval',
            )

        if decision == 'rejected':
            obj.status = ApprovalRequest.Status.REJECTED
            obj.save()
            Notification.send(
                user=obj.applicant.user,
                type_=Notification.NotificationType.EXPENSE_REQUEST,
                title='稟議が却下されました',
                message=f'「{obj.title}」が却下されました',
                related_url='/approval',
            )
        else:
            next_step = obj.steps.filter(order=step.order + 1, decision=ApprovalStep.Decision.PENDING).first()
            if next_step:
                notify_step_approver(next_step, '稟議承認依頼', f'「{obj.title}」の承認をお願いします')
            else:
                obj.status = ApprovalRequest.Status.APPROVED
                obj.save()
                Notification.send(
                    user=obj.applicant.user,
                    type_=Notification.NotificationType.EXPENSE_REQUEST,
                    title='稟議が承認されました',
                    message=f'「{obj.title}」が承認されました',
                    related_url='/approval',
                )

        # obj.steps は処理前に読み込んだ内容がキャッシュ（一時保存）されているので、
        # 最新の承認結果・代理の記録を返すために取り直す
        obj = ApprovalRequest.objects.prefetch_related('steps').get(pk=obj.pk)
        return Response(ApprovalRequestSerializer(obj).data)

    @action(detail=True, methods=['post'], url_path='withdraw')
    def withdraw(self, request, pk=None):
        """申請を取り下げる"""
        obj = self.get_object()
        if obj.applicant.user != request.user:
            return Response({'error': '申請者のみ取り下げできます'}, status=status.HTTP_403_FORBIDDEN)
        if obj.status not in [ApprovalRequest.Status.DRAFT, ApprovalRequest.Status.PENDING]:
            return Response({'error': '取り下げできないステータスです'}, status=status.HTTP_400_BAD_REQUEST)
        obj.status = ApprovalRequest.Status.WITHDRAWN
        obj.save()
        return Response(ApprovalRequestSerializer(obj).data)

    @action(detail=True, methods=['post'], url_path='attachments',
            parser_classes=[MultiPartParser, FormParser])
    def upload_attachment(self, request, pk=None):
        """
        POST /api/v1/approval/requests/{id}/attachments/
        見積書などのファイルをアップロード
        """
        obj = self.get_object()
        file = request.FILES.get('file')
        if not file:
            return Response({'error': 'ファイルが指定されていません'}, status=status.HTTP_400_BAD_REQUEST)

        attach = ApprovalAttachment.objects.create(
            request      = obj,
            file         = file,
            file_name    = file.name,
            file_size    = file.size,
            content_type = file.content_type or 'application/octet-stream',
            uploaded_by  = request.user,
        )
        return Response(ApprovalAttachmentSerializer(attach).data, status=status.HTTP_201_CREATED)

    @action(detail=True, methods=['delete'], url_path='attachments/(?P<attach_id>[^/.]+)')
    def delete_attachment(self, request, pk=None, attach_id=None):
        """
        DELETE /api/v1/approval/requests/{id}/attachments/{attach_id}/
        添付ファイルを削除
        """
        obj = self.get_object()
        try:
            attach = ApprovalAttachment.objects.get(id=attach_id, request=obj)
        except ApprovalAttachment.DoesNotExist:
            return Response({'error': '添付ファイルが見つかりません'}, status=status.HTTP_404_NOT_FOUND)
        attach.file.delete(save=False)
        attach.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)

    @action(detail=True, methods=['get'], url_path='attachments/(?P<attach_id>[^/.]+)/download')
    def download_attachment(self, request, pk=None, attach_id=None):
        """
        GET /api/v1/approval/requests/{id}/attachments/{attach_id}/download/
        添付ファイルをダウンロード
        """
        obj = self.get_object()
        try:
            attach = ApprovalAttachment.objects.get(id=attach_id, request=obj)
        except ApprovalAttachment.DoesNotExist:
            return Response({'error': '添付ファイルが見つかりません'}, status=status.HTTP_404_NOT_FOUND)
        response = FileResponse(attach.file.open('rb'), content_type=attach.content_type)
        response['Content-Disposition'] = f'attachment; filename="{attach.file_name}"'
        return response


class ApprovalDelegationViewSet(SoftDeleteViewSetMixin, viewsets.ModelViewSet):
    """
    代理承認の設定（委任）の CRUD。

    - 本人: 自分の委任を登録・変更・解除できる
    - 人事: 誰の委任でも登録・変更・解除できる（急な不在への対応）
    - 代理人: 自分が指名された委任を一覧で見られる（変更はできない）
    解除（DELETE）は論理削除なので、過去の委任の記録は残る。
    """
    serializer_class = ApprovalDelegationSerializer
    permission_classes = [IsNotCustomer]
    http_method_names = ['get', 'post', 'patch', 'delete', 'head', 'options']

    def get_queryset(self):
        user = self.request.user
        qs = ApprovalDelegation.objects.select_related('delegator', 'delegate', 'created_by')
        # ?scope=all は人事だけが使える（全社員の委任を一覧）
        if user.is_hr and self.request.query_params.get('scope') == 'all':
            return qs
        if user.is_hr and self.action not in ('list',):
            return qs  # 詳細・変更・解除は人事なら誰のものでも可
        return qs.filter(Q(delegator__user=user) | Q(delegate__user=user))

    def _can_manage(self, delegator):
        """委任元本人か人事だけが登録・変更・解除できる"""
        user = self.request.user
        return user.is_hr or delegator.user_id == user.id

    def perform_create(self, serializer):
        user = self.request.user
        employee = getattr(user, 'employee', None)
        delegator = serializer.validated_data.get('delegator') or employee
        if delegator is None:
            raise ValidationError({'delegator': '社員情報が見つかりません'})
        if not self._can_manage(delegator):
            raise PermissionDenied('他の社員の代理設定は人事のみ登録できます')
        if delegator.pk == serializer.validated_data['delegate'].pk:
            raise ValidationError({'delegate': '自分自身を代理人にすることはできません'})

        obj = serializer.save(delegator=delegator, created_by=user)

        period = f'{obj.start_date}〜{obj.end_date}'
        # 代理人に指名されたことを通知
        Notification.send(
            user=obj.delegate.user,
            type_=Notification.NotificationType.SYSTEM,
            title='代理承認者に指名されました',
            message=f'{obj.delegator.full_name}さんの代理承認者に指名されました（{period}）',
            related_url='/approval',
        )
        # 人事が本人の代わりに設定した場合は、委任元にも知らせる
        if obj.delegator.user_id != user.id:
            Notification.send(
                user=obj.delegator.user,
                type_=Notification.NotificationType.SYSTEM,
                title='代理承認が設定されました',
                message=f'人事により、{obj.delegate.full_name}さんがあなたの代理承認者に設定されました（{period}）',
                related_url='/approval',
            )

    def perform_update(self, serializer):
        if not self._can_manage(serializer.instance.delegator):
            raise PermissionDenied('この代理設定を変更する権限がありません')
        # 委任元の付け替えは不可（別の人の委任にしたい場合は登録し直す）
        serializer.save(delegator=serializer.instance.delegator)

    def destroy(self, request, *args, **kwargs):
        """解除: 委任元本人か人事のみ。代理人に解除を通知する"""
        obj = self.get_object()
        if not self._can_manage(obj.delegator):
            return Response({'error': 'この代理設定を解除する権限がありません'},
                            status=status.HTTP_403_FORBIDDEN)
        response = super().destroy(request, *args, **kwargs)
        Notification.send(
            user=obj.delegate.user,
            type_=Notification.NotificationType.SYSTEM,
            title='代理承認が解除されました',
            message=f'{obj.delegator.full_name}さんの代理承認（{obj.start_date}〜{obj.end_date}）が解除されました',
            related_url='/approval',
        )
        return response

    @action(detail=True, methods=['post'], url_path='restore')
    def restore(self, request, *args, **kwargs):
        """
        解除した委任を元に戻す。共通ミックスインの restore は権限を見ないため、
        ここで「委任元本人か人事だけ」に絞る（元代理人が勝手に復活させられないように）。
        """
        obj = ApprovalDelegation.all_objects.filter(pk=kwargs.get('pk'), is_deleted=True).first()
        if obj is None:
            return Response({'detail': '削除済みレコードが見つかりません'}, status=status.HTTP_404_NOT_FOUND)
        if not self._can_manage(obj.delegator):
            return Response({'error': 'この代理設定を復元する権限がありません'},
                            status=status.HTTP_403_FORBIDDEN)
        return super().restore(request, *args, **kwargs)

    @action(detail=False, methods=['get'], url_path='acting')
    def acting(self, request):
        """
        GET /api/v1/approval/delegations/acting/
        ログイン中のユーザーが「今日」代理している承認者（委任元）の一覧
        """
        data = [
            {'id': str(e.id), 'full_name': e.full_name, 'department': e.department}
            for e in get_delegators(request.user)
        ]
        return Response(data)

    @action(detail=False, methods=['get'], url_path='candidates')
    def candidates(self, request):
        """
        GET /api/v1/approval/delegations/candidates/
        代理人・委任元の選択肢（在職中の社員。顧客は除く）。
        一般社員は社員一覧 API で自分しか見えないため、選択用に氏名と部署だけ返す。
        """
        employees = (Employee.objects
                     .filter(retire_date__isnull=True, user__is_active=True)
                     .select_related('user')
                     .order_by('employee_number'))
        data = [
            {'id': str(e.id), 'full_name': e.full_name, 'department': e.department,
             'position': e.position}
            for e in employees if not e.user.is_customer
        ]
        return Response(data)
