"""
SoftDeleteModel — 全モデル共通の論理削除ミックスイン
AuditLog      — 全ユーザ操作を1テーブルで記録するモデル

【設計方針】
- DBからの物理削除を禁止。is_deleted=True で「非表示」扱い。
- デフォルトのManagerは is_deleted=False のみ返す。
- all_objects Managerで削除済みを含む全件取得可能。
- AuditLogで誰がいつ何をしたかを追跡可能。
"""
import uuid
from django.conf import settings
from django.db import models
from django.utils import timezone


class SoftDeleteQuerySet(models.QuerySet):
    def delete(self):
        """QuerySet.delete() を上書きしてソフトデリートに変換"""
        return self.update(is_deleted=True, deleted_at=timezone.now())

    def hard_delete(self):
        """物理削除（システム管理者専用・通常は使わない）"""
        return super().delete()

    def restore(self):
        """削除取り消し"""
        return self.update(is_deleted=False, deleted_at=None, deleted_by=None)


class SoftDeleteManager(models.Manager):
    """通常のManagerは削除済みを除外"""
    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db).filter(is_deleted=False)


class AllObjectsManager(models.Manager):
    """削除済みを含む全件を返すManager"""
    def get_queryset(self):
        return SoftDeleteQuerySet(self.model, using=self._db)


class SoftDeleteModel(models.Model):
    """
    論理削除＋操作記録ミックスイン（abstract）

    継承するだけで以下が有効になる：
    - obj.soft_delete(user)  → is_deleted=True（物理削除ではない）
    - obj.restore()          → is_deleted=False に戻す
    - Model.objects          → 削除済みを除外（通常クエリ）
    - Model.all_objects      → 削除済みを含む全件
    """
    is_deleted  = models.BooleanField(default=False, db_index=True, verbose_name='削除済み')
    deleted_at  = models.DateTimeField(null=True, blank=True, verbose_name='削除日時')
    deleted_by  = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
        verbose_name='削除者',
    )

    objects     = SoftDeleteManager()
    all_objects = AllObjectsManager()

    class Meta:
        abstract = True

    def soft_delete(self, user=None):
        """論理削除（物理削除の代わりにこれを呼ぶ）"""
        self.is_deleted = True
        self.deleted_at = timezone.now()
        self.deleted_by = user
        self.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])

    def restore(self):
        """削除取り消し"""
        self.is_deleted = False
        self.deleted_at = None
        self.deleted_by = None
        self.save(update_fields=['is_deleted', 'deleted_at', 'deleted_by'])

    def delete(self, using=None, keep_parents=False):
        """Model.delete() を上書きして物理削除をブロック"""
        self.soft_delete()


class AuditLog(models.Model):
    """
    全ユーザ操作ログ

    誰がいつどのレコードに何をしたかを記録する。
    ViewSetミックスイン（SoftDeleteViewSetMixin）が自動で記録する。
    """
    class Action(models.TextChoices):
        CREATE  = 'create',  '作成'
        UPDATE  = 'update',  '更新'
        DELETE  = 'delete',  '削除（非表示）'
        RESTORE = 'restore', '復元'

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user       = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True, on_delete=models.SET_NULL,
        related_name='audit_logs',
        verbose_name='操作者',
    )
    action     = models.CharField(max_length=20, choices=Action.choices, verbose_name='操作種別')
    app_label  = models.CharField(max_length=50, verbose_name='アプリ')
    model_name = models.CharField(max_length=100, verbose_name='モデル名')
    object_id  = models.CharField(max_length=100, verbose_name='レコードID')
    object_repr = models.CharField(max_length=500, blank=True, verbose_name='レコード概要')
    changes    = models.JSONField(default=dict, blank=True, verbose_name='変更内容')
    ip_address = models.GenericIPAddressField(null=True, blank=True, verbose_name='IPアドレス')
    timestamp  = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='操作日時')

    class Meta:
        verbose_name = '操作ログ'
        ordering     = ['-timestamp']
        indexes      = [
            models.Index(fields=['app_label', 'model_name', 'object_id']),
            models.Index(fields=['user', 'timestamp']),
        ]

    def __str__(self):
        return f'[{self.timestamp:%Y-%m-%d %H:%M}] {self.user} → {self.action} {self.model_name}#{self.object_id}'

    @classmethod
    def log(cls, *, user, action, instance, changes=None, request=None):
        """操作ログを記録するクラスメソッド"""
        ip = None
        if request:
            x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
            ip = x_forwarded_for.split(',')[0] if x_forwarded_for else request.META.get('REMOTE_ADDR')

        cls.objects.create(
            user       = user,
            action     = action,
            app_label  = instance._meta.app_label,
            model_name = instance._meta.model_name,
            object_id  = str(instance.pk),
            object_repr= str(instance)[:500],
            changes    = changes or {},
            ip_address = ip,
        )


# ─────────────────────────────────────────────────────────────────────────────
# システム管理者向けログ（ログイン履歴・API 操作ログ）
# 物理削除も論理削除もしない「追記専用」のテーブル。SoftDeleteModel は継承しない。
# ─────────────────────────────────────────────────────────────────────────────

def _client_ip(request):
    """リクエスト元の IP アドレス。プロキシ経由のときは X-Forwarded-For の先頭を使う。"""
    if request is None:
        return None
    forwarded = request.META.get('HTTP_X_FORWARDED_FOR')
    return forwarded.split(',')[0].strip() if forwarded else request.META.get('REMOTE_ADDR')


class LoginLog(models.Model):
    """
    ログイン履歴 — 「誰が・いつ・どこからログインしたか」を記録する。

    ログイン失敗も残す（不正アクセスの試みに気付けるようにするため）。
    失敗時はユーザーを特定できないことがあるので、入力されたメールアドレスも別に持つ。
    """
    class Event(models.TextChoices):
        LOGIN  = 'login',  'ログイン成功'
        FAILED = 'failed', 'ログイン失敗'
        LOGOUT = 'logout', 'ログアウト'
        LOCKED = 'locked', 'ロック中の拒否'      # 連続失敗でロックされている間のログイン試行
        UNLOCK = 'unlock', 'ロック解除'          # 管理者が手動でロックを解除した

    id         = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user       = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='login_logs', verbose_name='ユーザー',
    )
    email      = models.CharField(max_length=254, blank=True, verbose_name='入力されたメールアドレス')
    event      = models.CharField(max_length=10, choices=Event.choices, verbose_name='種別')
    ip_address = models.GenericIPAddressField(null=True, blank=True, verbose_name='IPアドレス')
    user_agent = models.CharField(max_length=300, blank=True, verbose_name='ブラウザ情報')
    note       = models.CharField(max_length=200, blank=True, verbose_name='補足')   # 例: ロックを解除した管理者
    timestamp  = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='日時')

    class Meta:
        verbose_name = 'ログイン履歴'
        ordering     = ['-timestamp']
        indexes      = [models.Index(fields=['user', 'timestamp'])]

    def __str__(self):
        return f'[{self.timestamp:%Y-%m-%d %H:%M}] {self.email} {self.get_event_display()}'

    @classmethod
    def record(cls, *, event, request, user=None, email='', note=''):
        """ログイン履歴を 1 件記録する。記録の失敗でログイン処理自体を止めない。"""
        try:
            cls.objects.create(
                user=user,
                email=(email or getattr(user, 'email', ''))[:254],
                event=event,
                ip_address=_client_ip(request),
                user_agent=request.META.get('HTTP_USER_AGENT', '')[:300] if request else '',
                note=note[:200],
            )
        except Exception:
            import logging
            logging.getLogger(__name__).exception('LoginLog の記録に失敗しました')


class AccessLog(models.Model):
    """
    API 操作ログ — 「誰が・いつ・どの機能に・何をしたか」を API リクエスト単位で記録する。

    AuditLog が「データがどう変わったか」を残すのに対し、こちらは閲覧やダウンロードも含めた
    「画面で行った操作」を残す。RequestLogMiddleware が自動で書き込む。
    """
    id          = models.BigAutoField(primary_key=True)   # 件数が多くなるので連番（UUID より軽い）
    user        = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='access_logs', verbose_name='ユーザー',
    )
    method      = models.CharField(max_length=10, verbose_name='HTTPメソッド')
    path        = models.CharField(max_length=500, verbose_name='パス')
    resource    = models.CharField(max_length=50, blank=True, db_index=True, verbose_name='機能')
    status_code = models.PositiveSmallIntegerField(verbose_name='ステータスコード')
    duration_ms = models.PositiveIntegerField(default=0, verbose_name='処理時間（ミリ秒）')
    ip_address  = models.GenericIPAddressField(null=True, blank=True, verbose_name='IPアドレス')
    timestamp   = models.DateTimeField(auto_now_add=True, db_index=True, verbose_name='日時')

    class Meta:
        verbose_name = 'API操作ログ'
        ordering     = ['-timestamp']
        indexes      = [models.Index(fields=['user', 'timestamp'])]

    def __str__(self):
        return f'[{self.timestamp:%Y-%m-%d %H:%M}] {self.user} {self.method} {self.path} → {self.status_code}'
