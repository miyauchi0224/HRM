from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView
from rest_framework_simplejwt.tokens import RefreshToken
from apps.common import lockout
from apps.common.models import LoginLog
from .models import User
from .serializers import LoginSerializer, ChangePasswordSerializer, UserSerializer


class LoginView(TokenObtainPairView):
    """POST /api/v1/auth/login/ - ログイン"""
    serializer_class = LoginSerializer

    def post(self, request, *args, **kwargs):
        """ログインの成功・失敗を LoginLog に記録する（管理者向けログイン履歴）"""
        email = str(request.data.get('email', ''))[:254]
        # 失敗時にも「どのアカウントが狙われたか」を残せるよう、先にユーザーを探しておく
        user = User.objects.filter(email__iexact=email).first() if email else None

        # 連続失敗でロック中なら、パスワードを確かめる前に断る（正しいパスワードでも入れない）
        until = lockout.locked_until(email)
        if until:
            LoginLog.record(event=LoginLog.Event.LOCKED, request=request, user=user, email=email)
            return self._locked_response(until)

        try:
            response = super().post(request, *args, **kwargs)
        except Exception:
            # パスワード間違い・無効アカウントなど → 失敗として記録し、エラーはそのまま返す
            LoginLog.record(event=LoginLog.Event.FAILED, request=request, user=user, email=email)
            # 今回の失敗で規定回数に達したら、その場でロックを知らせる
            until = lockout.locked_until(email)
            if until:
                return self._locked_response(until)
            raise
        LoginLog.record(event=LoginLog.Event.LOGIN, request=request, user=user, email=email)
        return response

    @staticmethod
    def _locked_response(until):
        """
        ロック中であることを伝える応答。

        ステータスは 429（Too Many Requests = 短時間に試しすぎ）。
        401 にするとフロントの共通処理がログイン画面を再読み込みしてしまい、メッセージを表示できない。
        """
        minutes = lockout.remaining_minutes(until)
        return Response(
            {
                'code': 'account_locked',
                'detail': f'ログインに連続して失敗したため、一時的にロックされています。約{minutes}分後にもう一度お試しください。',
                'locked_until': until,
            },
            status=status.HTTP_429_TOO_MANY_REQUESTS,
        )


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def logout_view(request):
    """POST /api/v1/auth/logout/ - ログアウト（リフレッシュトークン無効化）"""
    LoginLog.record(event=LoginLog.Event.LOGOUT, request=request, user=request.user)
    try:
        refresh_token = request.data.get('refresh_token')
        token = RefreshToken(refresh_token)
        token.blacklist()
        return Response({'message': 'ログアウトしました'})
    except Exception:
        return Response({'error': 'トークンが無効です'}, status=status.HTTP_400_BAD_REQUEST)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def me_view(request):
    """GET /api/v1/auth/me/ - ログイン中ユーザー情報取得"""
    serializer = UserSerializer(request.user)
    data = serializer.data
    if hasattr(request.user, 'employee'):
        emp = request.user.employee
        data['full_name']  = emp.full_name
        data['department'] = emp.department
        data['employee_number'] = emp.employee_number
    return Response(data)


def _mask_key(key: str, prefix: str) -> str:
    if len(key) > 10:
        return f'{prefix}...{key[-6:]}'
    return '登録済' if key else ''


@api_view(['GET', 'POST'])
@permission_classes([IsAuthenticated])
def api_key_view(request):
    """
    GET  /api/v1/auth/api-key/
      → { provider, anthropic_has_key, anthropic_masked, openai_has_key, openai_masked }
    POST /api/v1/auth/api-key/
      body: { provider, api_key }
    """
    user = request.user

    if request.method == 'GET':
        ant_key = user.anthropic_api_key or ''
        oai_key = user.openai_api_key or ''
        return Response({
            'provider':          user.ai_provider,
            'anthropic_has_key': bool(ant_key),
            'anthropic_masked':  _mask_key(ant_key, 'sk-ant-'),
            'openai_has_key':    bool(oai_key),
            'openai_masked':     _mask_key(oai_key, 'sk-'),
        })

    provider = request.data.get('provider', '').strip()
    api_key  = request.data.get('api_key', '').strip()

    if provider not in ('anthropic', 'openai'):
        return Response({'error': 'provider は anthropic または openai を指定してください'},
                        status=status.HTTP_400_BAD_REQUEST)

    # プレフィックスバリデーション（登録・削除どちらも空文字は許可）
    if api_key:
        if provider == 'anthropic' and not api_key.startswith('sk-ant-'):
            return Response({'error': 'Anthropic APIキーは sk-ant- で始まる必要があります'},
                            status=status.HTTP_400_BAD_REQUEST)
        if provider == 'openai' and not api_key.startswith('sk-'):
            return Response({'error': 'OpenAI APIキーは sk- で始まる必要があります'},
                            status=status.HTTP_400_BAD_REQUEST)

    if provider == 'anthropic':
        user.anthropic_api_key = api_key
    else:
        user.openai_api_key = api_key

    user.ai_provider = provider
    user.save(update_fields=['anthropic_api_key', 'openai_api_key', 'ai_provider'])
    return Response({'message': 'APIキーを保存しました', 'provider': provider})


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def change_password_view(request):
    """POST /api/v1/auth/password/change/ - パスワード変更"""
    serializer = ChangePasswordSerializer(data=request.data, context={'request': request})
    if serializer.is_valid():
        request.user.set_password(serializer.validated_data['new_password'])
        request.user.save()
        return Response({'message': 'パスワードを変更しました'})
    return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)
