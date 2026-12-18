# HRM — 人事管理システム（プロトタイプ）

勤怠・残業・給与・目標管理などを **1 つの画面で自己管理する** ための社内向け Web アプリケーションのプロトタイプです。

> **このリポジトリについて**
> - 個人で開発しているプロトタイプです。実在の会社・社員のデータは使っていません。
> - 生成AI（Claude Code）を使って開発しました。

---

## 開発のきっかけ

自分の **勤怠・残業時間・給与・有給残日数・目標（MBO）** を把握したくても、自社には業務管理システムがなく、
Excel の作業表・紙・メールなどに情報が散らばっていました。

- 今月の残業があと何時間で 36 協定の上限（月 45h）に届くのか、すぐに分からない
- 給与明細の残業手当が、実際の勤務時間と合っているか確かめにくい
- 有給の残日数、資格の有効期限、月報の提出状況を自分で追いかける必要がある

そこで「まずは自分の情報を自分で管理できること」を出発点に、
**社内に業務管理システムがあったらどう便利になるか** を形にするプロトタイプとして作り始めました。
個人の自己管理から始めて、承認フロー・人事／経理向け機能まで、会社全体で使える形に広げています。

### このプロトタイプで目指していること

| 目的 | 具体的に |
|---|---|
| **自己管理の見える化** | 打刻 → 残業時間 → 36 協定の状況 → 給与の残業手当までを一続きで確認できる |
| **紙・Excel からの脱却** | 申請・承認（有給・経費・稟議）をシステム上で完結させる |
| **既存の運用を活かす** | 既存の OC 作業表（XLSX）の形式で勤怠をエクスポートできる |
| **社内導入の検討材料** | 実際に動くものを見せて、業務管理システム導入の議論のたたき台にする |

---

## 機能一覧

### 全社員向け

| 画面 | 概要 |
|---|---|
| **ダッシュボード** | 出退勤ボタン・今月の勤務状況・TODO・カレンダー・最新記事を一覧表示 |
| **出退勤管理** | 打刻・前後月切替・プロジェクト別管理・XLSX/CSV/PDF エクスポート・**作業表（XLSX）の取込**（確認画面で内容を確かめてから登録）・**月締め申請と承認**・**36協定状況ダッシュボード**（管理職以上。深夜・休日労働、勤務間インターバルの不足回数も表示） |
| **カレンダー** | ダッシュボード内に表示。祝日表示・月/週/日表示・Microsoft / Google カレンダーとの同期（OAuth） |
| **有給・休暇** | 有給申請・承認・残日数管理（6種類の休暇タイプ）・**年5日取得義務のチェック**（不足者の一覧と通知） |
| **目標管理／月報** | MBO 目標設定（上期/下期）・承認フロー・月報作成・日報・**日報から月報の下書きを AI で作成** |
| **給与明細** | 全支給/控除項目表示・XLSX/PDF ダウンロード・勤怠から残業手当を自動計算（割増率 1.25） |
| **経費申請** | 交通費・経費申請・勘定科目管理・領収書の添付・**領収書の読み取り（AI が入力候補を作成）** |
| **取得資格登録** | スキル・資格登録（レベル文字列・主催者・認定証の添付）・有効期限の通知・**資格から技術者を探す検索**（管理職以上） |
| **電子稟議** | 購買・出張などの申請フロー・添付ファイル・**代理承認**（不在時に承認を別の社員へ委任） |
| **チャット** | DM・グループチャット・ファイル添付 |
| **360度評価** | 相互評価・評価期間管理 |
| **研修・e-Learning** | コース管理・受講記録・理解度テスト |
| **TODO／日報** | 未着手/作業中/完了のステータス管理・日報 |
| **プロジェクト管理** | プロジェクト・タスク・管理者（複数）の設定、ガントチャート、勤怠のプロジェクト別集計、**原価管理**（作業時間 × 単価の人件費と予算の比較。金額は管理職以上） |
| **イントラ** | 記事作成（リッチテキスト/MD/HTML）・承認公開・既読管理 |
| **通知** | システム通知・残業アラート・資格期限警告・ストレスチェック等 |
| **ドキュメント管理** | 雇用契約書・規程・資格証明書をバージョン管理付きで保管 |
| **ストレスチェック** | 厚労省標準 57 問・高ストレス判定・集団分析 |
| **オンボーディング** | 入社手続きタスクのテンプレート管理・進捗トラッキング |
| **AIアシスタント** | HRデータ自然言語照会（人事のみ）・MBO目標下書き・日報下書き・イントラ記事下書き・求人票下書き（人事のみ）・領収書 OCR |
| **設定** | パスワード変更・AI の API キー登録 |

### 管理職以上

| 画面 | 概要 |
|---|---|
| **社員情報** | 社員一覧・詳細・緊急連絡先・住所・勤務先・アバター・CSV一括登録・**人事異動と退職の手続き**（登録は人事のみ） |
| **組織図** | 部署別カード・上下関係ツリー・詳細パネル（アバター付き） |
| **資産管理** | PC・スマホ・備品の台帳管理・貸出・返却・CSV一括登録・耐用年数（減価償却の計算に使用） |
| **経営管理（PL・BS）** | 売上・費用の取引入力と月末残高の入力（入力は経理以上）、PL（損益計算書）・BS（貸借対照表）の月次／年次集計、推移グラフ、CSV 出力。経費申請・給与明細・資産台帳（減価償却）は自動で集計に取り込む |

### 人事・労務・経理・管理者向け

| 画面 | 概要 |
|---|---|
| **コンプライアンス** | 労務向けのチェックリスト（重要項目フラグ付き）・36協定状況の確認（人事・管理者） |
| **採用管理** | 求人票・応募者・面接スケジュール管理 |
| **分析ダッシュボード** | 勤怠の推移・有給取得・人員・経費・残業ランキングなどのデータ分析 |
| **給与計算** | 全社員の給与明細計算（**勤怠の月締めが承認済みの社員だけ**が対象）・手動修正・CSV/XLSX/PDF 出力（経理・人事・管理者） |
| **システムログ** | ログイン履歴・操作ログ・データ変更履歴を表とグラフで確認、CSV/Excel 出力、**ロック中アカウントの一覧と解除**（システム管理者のみ） |

### 全画面共通

| 機能 | 概要 |
|---|---|
| **簡易ヘルプ（ツールチップ）** | メニュー・ボタン・タブにマウスカーソルを乗せると「何ができるか」を吹き出しで表示 |
| **アカウントロック** | ログインに連続で失敗するとしばらくログインを受け付けない（既定: 15 分以内に 10 回連続失敗 → 30 分ロック）。総当たり攻撃（ブルートフォース攻撃）への対策 |
| **操作の記録** | ログイン・API 操作・データ変更を自動で記録（システムログ画面で確認） |

---

## 技術スタック

### フロントエンド

| 技術 | 役割 |
|---|---|
| **Next.js 16** (App Router) / **React 18** | React フレームワーク |
| **TypeScript 5** | 型安全な JavaScript |
| **Tailwind CSS** | ユーティリティファースト CSS |
| **Zustand** | グローバル状態管理（認証情報など） |
| **TanStack Query v5** | サーバーデータキャッシュ・同期 |
| **Axios** | HTTP クライアント（JWT 自動付与・401 リフレッシュ） |
| **Tiptap** | リッチテキストエディタ（イントラ記事） |
| **FullCalendar** | カレンダー表示（月/週/日） |
| **Recharts** | グラフ描画（システムログ・経営管理・プロジェクト原価） |
| **React Hook Form / Zod** | フォーム管理・入力値の検証 |
| **react-markdown** | Markdown 表示 |
| **lucide-react** | アイコンライブラリ |

### バックエンド

| 技術 | 役割 |
|---|---|
| **Django 5** | Python Web フレームワーク |
| **Django REST Framework** | REST API 構築 |
| **SimpleJWT** | JWT 認証トークン管理 |
| **drf-spectacular** | Swagger / OpenAPI ドキュメント自動生成 |
| **Anthropic SDK** | Claude AI 連携（tool_use エージェント含む） |
| **openpyxl** | Excel (XLSX) 出力（給与明細・勤怠テンプレート） |
| **reportlab** | PDF 生成（給与明細・勤怠表） |
| **Pillow** | 画像処理（アバター） |
| **holidays** | 日本の祝日判定 |
| **python-decouple** | 環境変数（`.env`）の読み込み |
| **pytest / pytest-django / pytest-cov / factory-boy** | テスト・カバレッジ計測 |

### インフラ・データストア

| 技術 | 用途 |
|---|---|
| **PostgreSQL 16** | メインデータベース |
| **Docker Compose** | ローカル開発環境（DB + Backend + Frontend） |
| **AWS S3** | ファイルストレージ（本番環境） |
| **AWS CDK** (`infra/cdk`) | 本番想定の構成（VPC・RDS・S3・Cognito・App Runner・CloudWatch・予算アラート） |

---

## ディレクトリ構成

```
HRM/
├── backend/
│   ├── apps/
│   │   ├── accounts/         # ユーザー認証・ロール管理（7 ロール・複数ロール対応）
│   │   ├── employees/        # 社員情報・緊急連絡先・家族構成・組織図・人事異動・退職手続き
│   │   ├── attendance/       # 出退勤・プロジェクト管理・36協定アラート・月締め・原価管理・作業表取込
│   │   ├── leave/            # 有給・休暇申請（6種類）・年5日取得チェック
│   │   ├── mbo/              # MBO 目標・月報・日報・月報の AI 下書き
│   │   ├── salary/           # 給与明細・等級・手当マスタ
│   │   ├── expense/          # 経費申請・勘定科目・領収書の AI 読み取り
│   │   ├── skills/           # スキル・取得資格（有効期限通知・技術者検索）
│   │   ├── approval/         # 電子稟議（テンプレート・承認ルート・代理承認）
│   │   ├── chat/             # DM・グループチャット・添付ファイル
│   │   ├── evaluation/       # 360度評価・評価期間
│   │   ├── learning/         # 研修コース・受講記録・テスト
│   │   ├── recruitment/      # 採用管理・求人・面接
│   │   ├── assets/           # 資産管理（台帳・貸出・返却・耐用年数）
│   │   ├── finance/          # 経営管理（PL・BS の集計、取引・月末残高）
│   │   ├── todo/             # TODO 管理・日報
│   │   ├── intra/            # 社内記事（承認フロー・既読管理）
│   │   ├── notifications/    # 通知（11 タイプ）
│   │   ├── analytics/        # 分析ダッシュボード
│   │   ├── ai_assistant/     # AI 機能（日報・MBO・OCR・HRクエリ・記事／求人票の下書き）
│   │   ├── onboarding/       # オンボーディング管理
│   │   ├── documents/        # ドキュメント管理（バージョン管理付き）
│   │   ├── stress_check/     # ストレスチェック（57 問・集団分析）
│   │   ├── calendar_sync/    # 祝日・Microsoft/Google カレンダー連携
│   │   ├── compliance/       # コンプライアンスチェックリスト（労務）
│   │   └── common/           # 共通基盤（SoftDelete・AuditLog・ログイン履歴・操作ログ・アカウントロック）
│   ├── config/               # Django 設定・URL ルーティング
│   └── template/             # OC 作業表テンプレート (XLSX)
├── frontend/
│   ├── src/app/login/         # ログイン画面
│   ├── src/components/        # 共通部品（layout/Sidebar・ui/ツールチップ・charts/グラフ・editor/）
│   └── src/app/(main)/
│       ├── page.tsx           # ダッシュボード
│       ├── components/        # ダッシュボード用の部品（カレンダーなど）
│       ├── attendance/        # 出退勤管理（36 協定・月締め・作業表取込のタブ含む）
│       ├── employees/         # 社員情報・組織図（org-chart/）・人事異動／退職
│       ├── mbo/               # 目標管理／月報
│       ├── salary/            # 給与明細・給与計算（manage/）
│       ├── expense/           # 経費申請
│       ├── skills/            # 取得資格登録
│       ├── leave/             # 有給・休暇
│       ├── approval/          # 電子稟議
│       ├── chat/              # チャット
│       ├── evaluation/        # 360度評価
│       ├── learning/          # 研修・e-Learning
│       ├── recruitment/       # 採用管理
│       ├── assets/            # 資産管理
│       ├── finance/           # 経営管理（PL・BS）
│       ├── todo/              # TODO・日報
│       ├── intra/             # イントラ
│       ├── notifications/     # 通知
│       ├── analytics/         # 分析ダッシュボード
│       ├── ai/                # AI アシスタント
│       ├── onboarding/        # オンボーディング
│       ├── documents/         # ドキュメント管理
│       ├── stress-check/      # ストレスチェック
│       ├── project/           # プロジェクト管理（ガントチャート・原価）
│       ├── compliance/        # コンプライアンス（労務）
│       ├── system-logs/       # システムログ（管理者）
│       └── settings/          # 設定（API キー管理など）
├── infra/
│   ├── cdk/                  # AWS CDK スタック（本番想定）
│   └── setup.sh              # AWS 環境セットアップスクリプト
├── template/                 # 作業表（XLSX）・CSV 一括登録テンプレート
├── scripts/                  # 就業規則の HTML/PDF 生成・給与の検算などの補助スクリプト
├── design.md                 # 基本設計書
├── design_detail.md          # 詳細設計書
└── docker-compose.yml
```

---

## ロール・権限

| ロール | 説明 | 主な権限 |
|---|---|---|
| `customer` | 取引先・顧客 | イントラ閲覧・通知のみ |
| `employee` | 一般社員 | 自身のデータ入力・申請 |
| `manager` | 管理職 | 部下の閲覧・承認・勤怠確認・36協定状況・資産管理・経営管理（PL・BS）の閲覧 |
| `accounting` | 経理担当 | 給与計算・経費承認・経営管理（PL・BS）の入力 |
| `labor` | 労務担当 | 労務担当を表す区分（※下の補足を参照） |
| `hr` | 人事担当 | 社員情報管理・採用・分析・全データ閲覧 |
| `admin` | システム管理者 | 全権限・システムログ（ロック解除を含む）・Django 管理サイト |

1 人のユーザーに複数のロールを割り当てられます（例: 人事 ＋ 労務）。

権限の判定は、バックエンドでは次の「段階」で行っています（`apps/accounts/models.py` と `permissions.py`）。

| 段階 | 含まれるロール | 使われている主な場面 |
|---|---|---|
| 管理職以上 | `manager` / `hr` / `accounting` / `admin` | 全社員データの参照、承認、36協定状況、経営数値の閲覧 |
| 経理以上 | `accounting` / `hr` / `admin` | 給与計算、勘定科目管理、経営管理の入力 |
| 人事以上 | `hr` / `admin` | 社員マスタ編集、人事異動・退職、採用、分析、コンプライアンス |
| 管理者 | `admin` | システムログ、ロック解除、Django 管理サイト |

> **補足（`labor` ロール）**: ロールとしては登録できますが、現在の実装では `labor` だけを対象にした権限判定はありません。
> 36協定状況・コンプライアンスの画面は、いまのところ人事（`hr`）と管理者（`admin`）に表示されます。

---

## 共通設計パターン

### 論理削除（SoftDelete）

全モデルが `SoftDeleteModel` を継承。削除は `is_deleted=True` に変更するだけで物理削除しない。
社員削除時は関連する全データ（勤怠・給与・評価・申請等）もカスケード論理削除される。

```python
Model.objects        # 削除済みを除外（通常クエリ）
Model.all_objects    # 削除済みを含む全件
instance.soft_delete(user=request.user)
instance.restore()
```

### 監査ログ（AuditLog）

全 CREATE / UPDATE / DELETE / RESTORE 操作を `AuditLog` に自動記録（誰がいつ何を）。

### ログイン履歴・操作ログ

| テーブル | 記録する内容 | 記録する場所 |
|---|---|---|
| `LoginLog` | ログインの成功・失敗、ログアウト、ロック中の拒否、ロック解除（IP アドレス・ブラウザ情報つき） | ログイン／ログアウト処理 |
| `AccessLog` | API リクエスト単位の操作（誰が・どの機能に・何を・結果）。閲覧も含む | `RequestLogMiddleware`（ミドルウェア＝全リクエストが通る共通処理） |
| `AuditLog` | データの作成・更新・削除・復元 | シグナルと共通 Mixin |

3 つとも管理者向けの「システムログ」画面（`/system-logs`）で確認・ダウンロードできます。

### アカウントロック

パスワードを総当たりで試す攻撃への対策です。専用のテーブルは持たず、`LoginLog` の失敗履歴を数えて判定します（`apps/common/lockout.py`）。

- 既定では **15 分以内に 10 回連続** でログインに失敗すると、最後の失敗から **30 分間** ロック
- ロック中は正しいパスワードでもログインできない。時間が経てば自動で解除
- ログイン成功、または管理者による解除で、失敗回数は 0 に戻る
- 回数・時間は環境変数 `LOGIN_LOCK_*` で変更できる

```mermaid
stateDiagram-v2
    [*] --> 通常
    通常 --> ロック中: 15分以内に10回連続で失敗
    ロック中 --> 通常: 30分経過（自動解除）
    ロック中 --> 通常: 管理者が解除
```

### 簡易ヘルプ（ツールチップ）

要素に `data-help="説明文"` 属性を付けるだけで、カーソルを乗せたときに説明が表示されます（`components/ui/HelpTooltipLayer.tsx`）。
サイドバーのメニューは `components/ui/Tooltip.tsx` を使い、説明文は `Sidebar.tsx` の `NAV_HELP` にまとめています。

### 通知

```python
Notification.send(user, type_, title, message, related_url='')
```

対応タイプ: `attendance_mod` / `leave_request` / `mbo_feedback` / `expense_request` / `overtime_alert` / `overtime_annual_alert` / `leave_alert` / `skill_expiry` / `stress_check` / `onboarding` / `system`

---

## ローカル開発環境のセットアップ

### 前提条件

- Docker Desktop がインストールされていること

### 起動手順

```bash
# 1. リポジトリをクローン
git clone <repo-url>
cd HRM

# 2. 環境変数ファイルを作成
cp .env.example .env                  # docker compose 用（DB のパスワード）
cp backend/.env.example backend/.env  # Django 用
# 2つの .env を編集して必要な値を設定（.env はコミットしない）

# 3. コンテナを起動
docker compose up -d

# 4. マイグレーションを実行
docker compose exec backend python manage.py migrate

# 5. スーパーユーザーを作成（初回のみ）
docker compose exec backend python manage.py createsuperuser

# 6. ブラウザでアクセス
#   フロントエンド: http://localhost:3000
#   API ドキュメント: http://localhost:8000/api/docs/
#   管理サイト:      http://localhost:8000/admin/
```

### 開発時の便利コマンド

```bash
# ログを確認
docker compose logs -f backend
docker compose logs -f frontend

# マイグレーションファイル生成
docker compose exec backend python manage.py makemigrations

# マイグレーション適用
docker compose exec backend python manage.py migrate

# Django シェル
docker compose exec backend python manage.py shell

# フロントエンドの依存関係を更新（package.json 変更後）
# node_modules は匿名ボリュームなので、-V で作り直して再ビルドする
docker compose up -d --build -V frontend

# バックエンドの依存関係を更新（requirements.txt 変更後）
docker compose up -d --build backend
```

### 定期実行する管理コマンド

次のコマンドは、日次・週次などで定期的に実行する想定です（スケジューラの設定はこのリポジトリには含まれていません）。

| コマンド | 役割 | 目安 |
|---|---|---|
| `python manage.py notify_leave_obligation` | 有給の年 5 日取得が不足している社員と上司へ通知 | 月 1 回〜 |
| `python manage.py notify_skill_expiry` | 資格の有効期限が近い・切れた社員へ通知 | 週 1 回 |
| `python manage.py apply_personnel_changes` | 発令日が来た人事異動を社員情報に反映 | 毎日 |
| `python manage.py process_retirements` | 退職日が来た社員の退職処理 | 毎日 |

```bash
# 例
docker compose exec backend python manage.py notify_skill_expiry
```

### テスト

バックエンドは pytest で主要アプリ（認証・社員・勤怠・休暇・MBO・経費・稟議・評価・資格・TODO・ドキュメント・ストレスチェック・経営管理・AI 機能・共通基盤〔ログ・アカウントロック〕）をテストしています。

```bash
docker compose exec backend pip install -r requirements-dev.txt
docker compose exec backend pytest
# 特定のアプリだけ実行する場合
docker compose exec backend pytest apps/finance
# カバレッジレポートは backend/htmlcov/index.html に出力されます
```

---

## 環境変数

`.env.example` をコピーしてルートに `.env` を、`backend/.env.example` をコピーして `backend/.env` を作成してください。

| 変数（ルートの `.env`） | 説明 |
|---|---|
| `POSTGRES_PASSWORD` | DB コンテナのパスワード。backend の `DB_PASSWORD` にも同じ値が使われる |

### 必須設定

| 変数 | 説明 |
|---|---|
| `DJANGO_SECRET_KEY` | Django 秘密鍵（本番は長いランダム文字列） |
| `DJANGO_DEBUG` | 本番は `False` |
| `DJANGO_ALLOWED_HOSTS` | アクセスを許可するホスト名（カンマ区切り。既定 `localhost`） |
| `DB_NAME` / `DB_USER` / `DB_PASSWORD` / `DB_HOST` / `DB_PORT` | PostgreSQL 接続情報（Docker Compose では `DB_HOST` と `DB_PASSWORD` は自動で設定される） |
| `CORS_ALLOWED_ORIGINS` | フロントエンドの URL（例: `http://localhost:3000`） |

### ログインのアカウントロック設定（オプション）

| 変数 | 既定値 | 説明 |
|---|---|---|
| `LOGIN_LOCK_MAX_FAILURES` | `10` | この回数連続で失敗したらロック |
| `LOGIN_LOCK_WINDOW_MINUTES` | `15` | 「連続」とみなす時間幅（分） |
| `LOGIN_LOCK_MINUTES` | `30` | ロックする時間（分） |

`backend/.env.example` には載っていないため、変更したい場合だけ `backend/.env` に追記してください（変更後はバックエンドの再起動が必要）。

### AI 機能設定

| 変数 | 説明 |
|---|---|
| `ANTHROPIC_API_KEY` | サーバー共通の Anthropic API キー（AI アシスタント画面の機能で、個別キーが無いときに使われる） |

ユーザーごとに個別キーを設定できます（設定画面 → API キー管理）。個別キーが優先されます。
設定画面では Anthropic / OpenAI のどちらのキーを使うかを選んで登録できます。

「領収書の読み取り」と「日報から月報の下書き」は、領収書や日報を外部へ送るため、**本人が設定画面で登録した Anthropic の API キーだけ** を使います（サーバー共通キーには切り替えません）。

### カレンダー連携設定（オプション）

| 変数 | 説明 |
|---|---|
| `MICROSOFT_CLIENT_ID` / `MICROSOFT_CLIENT_SECRET` | Microsoft（Outlook）カレンダー同期用 |
| `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` | Google カレンダー同期用 |

### AWS 連携設定（オプション）

| 変数 | 説明 |
|---|---|
| `AWS_REGION` | AWS リージョン（例: `ap-northeast-1`） |
| `AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY` | AWS 認証情報 |
| `S3_STORAGE_BUCKET` / `S3_TEMPLATE_BUCKET` | S3 バケット名（ファイルストレージ・テンプレート。本番用） |

---

## 主要 API エンドポイント

| パス | 説明 |
|---|---|
| `POST /api/v1/auth/login/` | ログイン（JWT 発行。連続失敗時はアカウントロック） |
| `POST /api/v1/auth/refresh/` | トークンリフレッシュ |
| `GET /api/v1/auth/me/` | ログイン中のユーザー情報 |
| `GET/POST /api/v1/employees/` | 社員一覧・作成 |
| `GET /api/v1/employees/org-chart/` | 組織図データ（アバター・等級付き） |
| `GET/POST /api/v1/employees/personnel-changes/` | 人事異動（人事のみ登録可） |
| `GET/POST /api/v1/employees/retirements/` | 退職手続き（人事のみ） |
| `POST /api/v1/attendance/clock-in/` | 出勤打刻 |
| `POST /api/v1/attendance/clock-out/` | 退勤打刻（36 協定アラート自動チェック） |
| `GET /api/v1/attendance/summary/` | 月間勤怠サマリー |
| `GET /api/v1/attendance/overtime-dashboard/` | 全社員 36 協定状況（管理職以上） |
| `GET /api/v1/attendance/csv-export/` | CSV エクスポート |
| `GET /api/v1/attendance/pdf-export/` | PDF エクスポート |
| `POST /api/v1/attendance/worksheet-preview/` | 作業表（XLSX）を解析して確認画面用の内容を返す（まだ登録しない） |
| `POST /api/v1/attendance/worksheet-commit/` | 確認画面でチェックした項目だけを登録 |
| `POST /api/v1/attendance/closings/submit/` | 勤怠の月締め申請（承認は `closings/{id}/approve/`） |
| `GET /api/v1/attendance/project-costs/` | プロジェクト原価（人件費・予算） |
| `GET /api/v1/leave/obligation/` | 有給の年 5 日取得状況（上司以上） |
| `POST /api/v1/salary/payslips/calculate/` | 給与計算（経理以上。月締めが承認済みの社員のみ計算） |
| `POST /api/v1/expense/receipt-read/` | 領収書の読み取り（AI が入力候補を返す。保存はしない） |
| `POST /api/v1/mbo/report-draft/` | 日報から月報の下書きを作成（AI） |
| `GET /api/v1/skills/engineer-search/` | 資格から技術者を検索（管理職以上） |
| `GET/POST /api/v1/approval/requests/` | 電子稟議の一覧・起案 |
| `GET /api/v1/approval/requests/pending-for-me/` | 自分が承認する番の稟議（代理分を含む） |
| `GET/POST /api/v1/approval/delegations/` | 代理承認の委任設定 |
| `GET/POST /api/v1/finance/entries/` | 取引（売上・費用）の一覧・登録 |
| `GET/POST /api/v1/finance/balances/` | 月末残高の一覧・登録 |
| `GET /api/v1/finance/reports/pl/` | PL（損益計算書）。`unit=month\|year`、`export=csv` で CSV |
| `GET /api/v1/finance/reports/bs/` | BS（貸借対照表）。パラメータは PL と同じ |
| `GET /api/v1/notifications/` | 通知一覧 |
| `POST /api/v1/ai/draft-daily-report/` | AI 日報下書き |
| `POST /api/v1/ai/draft-mbo-report/` | AI MBO月報下書き |
| `POST /api/v1/ai/draft-mbo-goal/` | AI MBO目標案生成 |
| `POST /api/v1/ai/analyze-receipt/` | 領収書 OCR |
| `POST /api/v1/ai/hr-query/` | HR 自然言語クエリ（人事のみ） |
| `POST /api/v1/ai/draft-intra-article/` | AI イントラ記事下書き |
| `POST /api/v1/ai/draft-job-posting/` | AI 求人票下書き（人事のみ） |
| `GET/POST /api/v1/onboarding/templates/` | オンボーディングテンプレート |
| `POST /api/v1/onboarding/assignments/assign/` | 社員へのアサイン |
| `GET/POST /api/v1/documents/` | ドキュメント一覧・作成 |
| `POST /api/v1/documents/{id}/upload/` | ファイルアップロード（新バージョン） |
| `GET /api/v1/documents/{id}/download/` | ファイルダウンロード |
| `GET/POST /api/v1/stress-check/periods/` | ストレスチェック期間管理 |
| `POST /api/v1/stress-check/periods/{id}/publish/` | 公開（全社員に通知） |
| `GET /api/v1/stress-check/periods/{id}/group-analysis/` | 集団分析（人事のみ） |
| `POST /api/v1/stress-check/responses/start/` | 回答開始 |
| `POST /api/v1/stress-check/responses/{id}/submit/` | 最終提出・スコア計算 |
| `GET /api/v1/calendar/...` | 祝日・カレンダー予定・OAuth 連携 |
| `GET /api/v1/compliance/checklists/` | コンプライアンスチェックリスト |
| `GET /api/v1/system-logs/login-logs/` | ログイン履歴（管理者のみ。`access-logs/`・`audit-logs/` も同様） |
| `GET /api/v1/system-logs/summary/` | システムログの集計（グラフ用・管理者のみ） |
| `GET/POST /api/v1/system-logs/locked-accounts/` | ロック中アカウントの一覧・解除（管理者のみ） |
| `GET /api/v1/health/` | ヘルスチェック |
| `GET /api/docs/` | Swagger UI（全 API ドキュメント） |

---

## 主要モデル

```
accounts.User                メールアドレス認証・7 ロール管理（複数ロール対応）
employees.Employee           社員情報（住所・銀行口座・緊急連絡先・家族・アバター）
employees.PersonnelChange    人事異動（発令日に反映）
employees.RetirementProcedure 退職手続き（チェックリスト付き）
attendance.AttendanceRecord  勤怠記録（出退勤時刻・プロジェクト・残業計算）
attendance.Project           プロジェクト（件番・名称・管理者）
attendance.MonthlyClosing    勤怠の月締め（未提出・申請中・承認済・差戻し）
attendance.EmployeeHourlyRate 社員の時間単価（プロジェクト原価の計算用）
salary.Payslip               給与明細（支給13項目・控除13項目）
mbo.MBOGoal                  MBO 目標（上期/下期・ウェイト・達成水準）
leave.LeaveRequest           有給・休暇申請（6種類）
leave.LeaveBalance           有給の付与・取得日数（年度ごと）
expense.ExpenseRequest       経費申請
approval.ApprovalRequest     電子稟議申請
approval.ApprovalDelegation  代理承認の委任（誰が・誰に・いつからいつまで）
chat.ChatRoom                チャットルーム（DM・グループ）
evaluation.Evaluation360     360 度評価
learning.LearningCourse      研修コース・テスト
recruitment.Candidate        採用応募者
assets.Asset                 社内資産（台帳・耐用年数）
finance.FinanceEntry         取引（売上・費用。PL の元データ）
finance.BalanceItem          月末残高（BS の元データ）
skills.Skill                 スキル・資格
notifications.Notification   通知（11 タイプ）
onboarding.OnboardingTemplate         オンボーディングテンプレート
onboarding.OnboardingAssignment       社員へのアサイン
documents.Document           ドキュメント（バージョン管理付き）
stress_check.StressCheckPeriod        ストレスチェック実施期間
stress_check.StressCheckResponse      回答・スコア（57問・高ストレス判定）
calendar_sync.CalendarEvent  カレンダー予定
compliance.ComplianceChecklistSection  チェックリスト（セクション・項目）
common.AuditLog              データ変更履歴（誰がいつ何を）
common.LoginLog              ログイン履歴（成功・失敗・ロック・解除）
common.AccessLog             API 操作ログ（閲覧も含む）
```

---

## 開発メモ

- **論理削除**: 全モデルで `is_deleted` フラグによる論理削除を採用。物理削除は原則禁止
- **社員削除**: 社員を削除すると勤怠・給与・評価など全関連データが連動して論理削除される
- **AI 機能**: Claude Sonnet 4.6（HRクエリ）と Haiku 4.5（AI アシスタント画面の下書き・OCR）を用途別に使い分け。経費の領収書読み取りと月報下書きは Claude Opus 5.5（`settings.py` に `AI_DOCUMENT_MODEL` を定義すると変更可）。AI の出力は自動保存せず、利用者が確認してから登録する
- **36協定閾値**: 月 45h（警告）/ 60h（超過）、年 320h（警告）/ 360h（超過）
- **勤務時間の集計**: 深夜は 22:00〜5:00、勤務間インターバルの基準は 11 時間。日またぎ勤務（退勤が翌日）の集計は未対応
- **月締めと給与計算**: 勤怠を月ごとに締め申請 → 上司が承認。申請中・承認済の月は勤怠を編集できず、給与計算は承認済の社員だけが対象
- **経営管理（PL・BS）**: 会計年度は 4 月始まり。仕訳（複式簿記）は持たない簡易計算で、純資産は「資産 − 負債」の差額、減価償却は定額法・月割り。正式な会計帳簿の代わりにはならない
- **アカウントロック**: 既定は 15 分以内に 10 回連続失敗 → 30 分ロック（`LOGIN_LOCK_*` で変更可）。存在しないメールアドレスでも同じ動きにして、登録済みかどうかを推測されないようにしている
- **ストレスチェック**: スコア 77 点以上を高ストレスと判定（逆転項目を考慮した加算方式）
- **OC作業表テンプレート**: `backend/template/OC作業表（名前）2026年度.xlsx` を XLSX エクスポートのベースとして使用
- **Swagger UI**: 開発中は `http://localhost:8000/api/docs/` で全 API を確認可能

---

## 今後の予定

プロトタイプのため、今後も機能や構成は変わる可能性があります。

- [ ] 給与計算ロジックの精度向上（社会保険料・所得税の自動計算）
- [ ] 本番を想定した AWS（CDK）へのデプロイと認証（Cognito）への切り替え
- [ ] フロントエンドのテスト追加
- [ ] 定期実行コマンド（有給・資格の通知、人事異動・退職の反映）のスケジュール設定
- [ ] `labor`（労務）ロール専用の権限判定
- [ ] スマートフォンでの打刻・申請の使いやすさ改善
- [ ] 実際の業務で使ってもらい、フィードバックを反映
