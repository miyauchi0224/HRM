# 人事管理システム（HRM）詳細設計書

**作成日**: 2026-04-09  
**最終更新**: 2026-12-18（実装に合わせて全体を更新）  
**バージョン**: 2.0

> この文書は「現在の実装」を説明するものです。事実の根拠はすべてコード（`backend/apps/*/models.py`・`views.py`・`urls.py`、`backend/config/settings.py`、`frontend/src/app/(main)/*/page.tsx`）です。
> 当初構想にあって実装されていない機能は **「未実装（構想）」** と明記しています。画面の一覧やシステム全体の構成は `design.md` を参照してください。

---

## 目次

1. [DB詳細設計](#1-db詳細設計)
   - 1.1 全モデル共通のルール（主キー・論理削除）
   - 1.2 ER図（領域別に6枚）
   - 1.3 テーブル定義詳細（主要モデル）
2. [API詳細設計](#2-api詳細設計)
   - 2.1 共通仕様（認証・権限・ページネーション・エラー形式）
   - 2.2〜2.10 認証 / 社員 / 出退勤・プロジェクト / 有給・休暇 / MBO / 給与 / 経費 / スキル / 通知
   - 2.11〜2.27 稟議 / チャット / 評価 / 研修 / 採用 / 資産 / TODO / イントラ / ドキュメント / ストレスチェック / オンボーディング / AI / カレンダー / コンプライアンス / 分析 / 経営管理 / システムログ
3. [画面詳細設計](#3-画面詳細設計)
4. [認証フロー](#4-認証フロー)
5. [ファイル操作フロー](#5-ファイル操作フロー)
6. [ビジネスロジック詳細](#6-ビジネスロジック詳細)

---

## 1. DB詳細設計

DB は PostgreSQL、テーブルは Django の ORM（Object-Relational Mapper = Python のクラスでテーブルを定義する仕組み）で定義しています。
モデルを持つアプリは 24 個です（`ai_assistant` と `analytics` は集計・AI 呼び出し専用でテーブルを持ちません）。

### 1.1 全モデル共通のルール

#### 主キー

ほぼすべてのモデルが `id = UUIDField(primary_key=True, default=uuid.uuid4)` です（UUID = 推測されにくいランダムな 36 文字の ID）。
例外として、`id` を明示していない `WorkRule`・`MessageReadStatus` と、件数が多い `AccessLog` は連番（BigAutoField）です。

#### 論理削除（SoftDeleteModel）

業務データは DB から物理的に消さず、「削除済みの印」を付けて非表示にします（論理削除 / soft delete）。
`apps/common/models.py` の抽象モデル `SoftDeleteModel` を継承すると、次の項目と動きが自動で付きます。

| カラム | 型 | 制約 | 説明 |
|---|---|---|---|
| is_deleted | BOOLEAN | NOT NULL, DEFAULT FALSE, INDEX | 削除済みフラグ |
| deleted_at | TIMESTAMP | NULL 可 | 削除日時 |
| deleted_by | UUID (FK → User) | NULL 可, ON DELETE SET NULL | 削除した人 |

| 呼び出し | 動き |
|---|---|
| `Model.objects` | 削除済みを**除外**して返す（通常はこちらを使う） |
| `Model.all_objects` | 削除済みを**含めて**全件返す（復元・調査用） |
| `obj.soft_delete(user)` | `is_deleted=True`・`deleted_at`・`deleted_by` をセット |
| `obj.delete()` | 物理削除ではなく `soft_delete()` に置き換えられている（`deleted_by` は空） |
| `queryset.delete()` | 一括で `is_deleted=True`・`deleted_at` を更新（`deleted_by` は入らない） |
| `obj.restore()` / `queryset.restore()` | 削除を取り消す |
| `queryset.hard_delete()` | 本当に物理削除する（通常は使わない） |

- `SoftDeleteModel` を継承**しない**モデル: `User`（Django の認証モデル）、`AuditLog`・`LoginLog`・`AccessLog`（追記専用のログ）。
- 物理削除が起きないため、外部キーの `ON DELETE CASCADE` は通常発動しません。社員を削除したときに関連データも非表示にする処理は、`EmployeeViewSet.destroy()` が関連名の一覧を使って明示的に行っています（6.11 参照）。
- 以降の ER 図・テーブル定義では、この 3 カラムの記載を省略します。

---

### 1.2 ER図

1 枚にすると読めないため、領域ごとに 6 枚に分けています。各図は主キー・外部キー・重要な項目だけを載せています（全項目は各 `models.py` を参照）。
他の図に出てくるモデル（`Employee` など）は名前だけの箱で再掲しています。

#### ① アカウント・社員・共通基盤

```plantuml
@startuml
skinparam linetype ortho
entity "User\nユーザー" as user {
  * id : UUID <<PK>>
  --
  * email : VARCHAR(254) <<UNIQUE>>
  * role : VARCHAR(20)
  roles : JSON
}
entity "Employee\n社員情報" as employee {
  * id : UUID <<PK>>
  --
  * user_id : UUID <<FK, UNIQUE>>
  * employee_number : VARCHAR(20) <<UNIQUE>>
  * last_name : VARCHAR(50)
  * department : VARCHAR(100)
}
entity "Employee.managers\n上司・部下（多対多）" as emp_manager {
  * from_employee_id : UUID <<FK>>
  * to_employee_id : UUID <<FK>>
}
entity "EmergencyContact\n緊急連絡先" as emergency {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * name : VARCHAR(100)
  * phone : VARCHAR(20)
}
entity "FamilyMember\n家族構成" as family {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * relationship : VARCHAR(20)
  * is_dependent : BOOLEAN
}
entity "PersonnelChange\n人事異動" as pchange {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * change_type : VARCHAR(20)
  * effective_date : DATE
}
entity "RetirementProcedure\n退職手続き" as retire {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  personnel_change_id : UUID <<FK>>
  * retire_date : DATE
  * status : VARCHAR(20)
}
entity "RetirementChecklistItem\n退職チェック項目" as retire_item {
  * id : UUID <<PK>>
  --
  * procedure_id : UUID <<FK>>
  * title : VARCHAR(200)
  * is_done : BOOLEAN
}
entity "AuditLog\nデータ変更履歴" as audit {
  * id : UUID <<PK>>
  --
  user_id : UUID <<FK>>
  * action : VARCHAR(20)
  * model_name : VARCHAR(100)
}
entity "LoginLog\nログイン履歴" as loginlog {
  * id : UUID <<PK>>
  --
  user_id : UUID <<FK>>
  email : VARCHAR(254)
  * event : VARCHAR(10)
}
entity "AccessLog\nAPI操作ログ" as accesslog {
  * id : BIGINT <<PK>>
  --
  user_id : UUID <<FK>>
  * method : VARCHAR(10)
  * path : VARCHAR(500)
}
user ||--o| employee
employee ||--o{ emp_manager
employee ||--o{ emergency
employee ||--o{ family
employee ||--o{ pchange
employee ||--o{ retire
pchange |o--o{ retire
retire ||--o{ retire_item
user |o--o{ audit
user |o--o{ loginlog
user |o--o{ accesslog
@enduml
```

#### ② 勤怠・休暇・プロジェクト

```plantuml
@startuml
skinparam linetype ortho
entity "Employee" as employee
entity "AttendanceRecord\n勤怠記録" as attendance {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * date : DATE
  clock_in : TIME
}
entity "AttendanceProjectRecord\nプロジェクト別作業時間" as att_pj {
  * id : UUID <<PK>>
  --
  * attendance_id : UUID <<FK>>
  * project_id : UUID <<FK>>
  * minutes : INTEGER
}
entity "AttendanceModRequest\n打刻修正申請" as att_mod {
  * id : UUID <<PK>>
  --
  * attendance_id : UUID <<FK>>
  * applicant_id : UUID <<FK>>
  approver_id : UUID <<FK>>
  * status : VARCHAR(20)
}
entity "MonthlyClosing\n勤怠月締め" as closing {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  approver_id : UUID <<FK>>
  * year : INTEGER
  * month : INTEGER
}
entity "WorkRule\n勤怠ルールマスタ" as workrule {
  * id : BIGINT <<PK>>
  --
  * name : VARCHAR(100) <<UNIQUE>>
  * standard_minutes : INTEGER
  * is_default : BOOLEAN
}
entity "Project\nプロジェクト" as project {
  * id : UUID <<PK>>
  --
  * code : VARCHAR(50) <<UNIQUE>>
  * name : VARCHAR(200)
  * is_active : BOOLEAN
}
entity "ProjectManager\nプロジェクト管理者" as pj_manager {
  * id : UUID <<PK>>
  --
  * project_id : UUID <<FK>>
  * employee_id : UUID <<FK>>
  * role : VARCHAR(20)
}
entity "ProjectTask\nプロジェクトタスク" as pj_task {
  * id : UUID <<PK>>
  --
  * project_id : UUID <<FK>>
  assignee_id : UUID <<FK>>
  * status : VARCHAR(20)
  * progress : SMALLINT
}
entity "EmployeeHourlyRate\n社員時間単価" as rate {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * hourly_rate : INTEGER
  * valid_from : DATE
}
entity "LeaveBalance\n有給残日数" as leave_balance {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * fiscal_year : INTEGER
  * granted_days : DECIMAL(4,1)
}
entity "LeaveRequest\n休暇申請" as leave {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  approver_id : UUID <<FK>>
  * leave_type : VARCHAR(20)
  * days : DECIMAL(4,1)
}
entity "LeaveObligationNotice\n年5日取得の通知記録" as leave_notice {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * fiscal_year : INTEGER
  * stage : VARCHAR(10)
}
employee ||--o{ attendance
attendance ||--o{ att_pj
project ||--o{ att_pj
attendance ||--o{ att_mod
employee ||--o{ closing
project ||--o{ pj_manager
employee ||--o{ pj_manager
project ||--o{ pj_task
employee |o--o{ pj_task
employee ||--o{ rate
employee ||--o{ leave_balance
employee ||--o{ leave
employee ||--o{ leave_notice
@enduml
```

#### ③ MBO・評価・スキル・研修

```plantuml
@startuml
skinparam linetype ortho
entity "Employee" as employee
entity "MBOGoal\nMBO目標" as mbo_goal {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * year : INTEGER
  * period : VARCHAR(20)
}
entity "MBOReport\nMBO月間報告" as mbo_report {
  * id : UUID <<PK>>
  --
  * goal_id : UUID <<FK>>
  * month : DATE
  * status : VARCHAR(20)
}
entity "mbo.DailyReport\n日報（MBOアプリ側）" as mbo_daily {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * report_date : DATE
}
entity "EvaluationPeriod\n評価期間" as eval_period {
  * id : UUID <<PK>>
  --
  * fiscal_year : SMALLINT
  * period_type : VARCHAR(20)
}
entity "EvaluationQuestion\n評価設問" as eval_q {
  * id : UUID <<PK>>
  --
  * category : VARCHAR(20)
  * text : TEXT
}
entity "Evaluation360\n360度評価" as eval360 {
  * id : UUID <<PK>>
  --
  * period_id : UUID <<FK>>
  * subject_id : UUID <<FK>>
  * evaluator_id : UUID <<FK>>
  * evaluator_type : VARCHAR(20)
  * is_submitted : BOOLEAN
}
entity "EvaluationScore\n設問ごとの点数" as eval_score {
  * id : UUID <<PK>>
  --
  * evaluation_id : UUID <<FK>>
  * question_id : UUID <<FK>>
  * score : SMALLINT
}
entity "Skill\nスキル・資格" as skill {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * skill_name : VARCHAR(100)
  * category : VARCHAR(20)
}
entity "SkillExpiryNotice\n資格期限の通知記録" as skill_notice {
  * id : UUID <<PK>>
  --
  * skill_id : UUID <<FK>>
  * stage : VARCHAR(10)
}
entity "LearningCourse\n研修コース" as course {
  * id : UUID <<PK>>
  --
  * title : VARCHAR(200)
  * course_type : VARCHAR(20)
}
entity "CourseContent\nコース教材" as content {
  * id : UUID <<PK>>
  --
  * course_id : UUID <<FK>>
}
entity "CourseEnrollment\n受講登録" as enroll {
  * id : UUID <<PK>>
  --
  * course_id : UUID <<FK>>
  * employee_id : UUID <<FK>>
  * progress_pct : SMALLINT
}
entity "Quiz\n理解度テスト" as quiz {
  * id : UUID <<PK>>
  --
  * course_id : UUID <<FK, UNIQUE>>
  * pass_score : SMALLINT
}
entity "QuizQuestion\n設問" as quiz_q {
  * id : UUID <<PK>>
  --
  * quiz_id : UUID <<FK>>
}
entity "QuizAttempt\n受験記録" as attempt {
  * id : UUID <<PK>>
  --
  * quiz_id : UUID <<FK>>
  * employee_id : UUID <<FK>>
  score : SMALLINT
}
employee ||--o{ mbo_goal
mbo_goal ||--o{ mbo_report
employee ||--o{ mbo_daily
eval_period ||--o{ eval360
employee ||--o{ eval360
eval360 ||--o{ eval_score
eval_q ||--o{ eval_score
employee ||--o{ skill
skill ||--o{ skill_notice
course ||--o{ content
course ||--o{ enroll
employee ||--o{ enroll
course ||--o| quiz
quiz ||--o{ quiz_q
quiz ||--o{ attempt
employee ||--o{ attempt
@enduml
```

> 研修にはこのほか `CourseAttachment`（コース添付ファイル）、`QuizChoice`（選択肢）、`QuizAnswer`（受験ごとの回答）があります。

#### ④ 給与・経費・稟議・資産・経営管理

```plantuml
@startuml
skinparam linetype ortho
entity "Employee" as employee
entity "User" as user
entity "SalaryGrade\n給与等級マスタ" as grade {
  * id : UUID <<PK>>
  --
  * grade : INTEGER <<UNIQUE>>
  * base_salary : INTEGER
}
entity "Allowance\n手当マスタ" as allowance {
  * id : UUID <<PK>>
  --
  * name : VARCHAR(100)
  * allowance_type : VARCHAR(30)
}
entity "EmployeeAllowance\n社員手当" as emp_allowance {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * allowance_id : UUID <<FK>>
  amount : INTEGER
  * valid_from : DATE
}
entity "Payslip\n給与明細" as payslip {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * year : INTEGER
  * month : INTEGER
}
entity "AccountItem\n勘定科目" as account_item {
  * id : UUID <<PK>>
  --
  * code : VARCHAR(20) <<UNIQUE>>
  * name : VARCHAR(100)
  * category : VARCHAR(20)
}
entity "ExpenseRequest\n経費申請" as expense {
  * id : UUID <<PK>>
  --
  * applicant_id : UUID <<FK>>
  approver_id : UUID <<FK>>
  * account_item_id : UUID <<FK>>
  * amount : INTEGER
  * status : VARCHAR(20)
}
entity "ExpenseAttachment\n領収書ファイル" as expense_att {
  * id : UUID <<PK>>
  --
  * request_id : UUID <<FK>>
  * file : FILE
}
entity "ApprovalTemplate\n稟議テンプレート" as ap_tpl {
  * id : UUID <<PK>>
  --
  * name : VARCHAR(100)
}
entity "ApprovalRequest\n稟議申請" as ap_req {
  * id : UUID <<PK>>
  --
  * applicant_id : UUID <<FK>>
  template_id : UUID <<FK>>
  * category : VARCHAR(20)
  amount : INTEGER
}
entity "ApprovalStep\n承認ステップ" as ap_step {
  * id : UUID <<PK>>
  --
  * request_id : UUID <<FK>>
  * approver_id : UUID <<FK>>
  decided_by_id : UUID <<FK>>
  * order : SMALLINT
  * decision : VARCHAR(20)
}
entity "ApprovalAttachment\n稟議添付ファイル" as ap_att {
  * id : UUID <<PK>>
  --
  * request_id : UUID <<FK>>
  * file : FILE
}
entity "ApprovalDelegation\n代理承認の設定" as ap_deleg {
  * id : UUID <<PK>>
  --
  * delegator_id : UUID <<FK>>
  * delegate_id : UUID <<FK>>
  * start_date : DATE
  * end_date : DATE
}
entity "AssetCategory\n資産カテゴリ" as asset_cat {
  * id : UUID <<PK>>
  --
  * name : VARCHAR(100)
}
entity "Asset\n資産" as asset {
  * id : UUID <<PK>>
  --
  * asset_number : VARCHAR(50) <<UNIQUE>>
  category_id : UUID <<FK>>
  assigned_to_id : UUID <<FK>>
  purchase_price : INTEGER
  useful_life_years : SMALLINT
}
entity "AssetHistory\n資産履歴" as asset_hist {
  * id : UUID <<PK>>
  --
  * asset_id : UUID <<FK>>
  employee_id : UUID <<FK>>
  * event_type : VARCHAR(20)
}
entity "FinanceEntry\n取引（PLの元データ）" as fin_entry {
  * id : UUID <<PK>>
  --
  created_by_id : UUID <<FK>>
  * date : DATE
  * category : VARCHAR(20)
}
entity "BalanceItem\n月末残高（BSの元データ）" as balance {
  * id : UUID <<PK>>
  --
  created_by_id : UUID <<FK>>
  * year : INTEGER
  * month : INTEGER
}
employee ||--o{ emp_allowance
allowance ||--o{ emp_allowance
employee ||--o{ payslip
employee ||--o{ expense
account_item ||--o{ expense
expense ||--o{ expense_att
employee ||--o{ ap_req
ap_tpl |o--o{ ap_req
ap_req ||--o{ ap_step
employee ||--o{ ap_step
ap_req ||--o{ ap_att
employee ||--o{ ap_deleg
asset_cat |o--o{ asset
employee |o--o{ asset
asset ||--o{ asset_hist
user |o--o{ fin_entry
user |o--o{ balance
@enduml
```

> `SalaryGrade` と `Employee` の間に外部キーはありません。`Employee.grade`（整数）と `SalaryGrade.grade` の値を突き合わせて基本給を引きます。
> 経営管理の PL・BS は、`FinanceEntry`・`BalanceItem` に加えて `ExpenseRequest`・`Payslip`・`Asset` を集計して作ります（6.7 参照）。

#### ⑤ コミュニケーション（チャット・イントラ・通知・TODO・ドキュメント）

```plantuml
@startuml
skinparam linetype ortho
entity "User" as user
entity "Employee" as employee
entity "Project" as project
entity "ChatRoom\nチャットルーム" as room {
  * id : UUID <<PK>>
  --
  * room_type : VARCHAR(10)
  name : VARCHAR(100)
  created_by_id : UUID <<FK>>
}
entity "ChatRoom.members\n参加者（多対多）" as room_member {
  * chatroom_id : UUID <<FK>>
  * user_id : UUID <<FK>>
}
entity "ChatMessage\nメッセージ" as msg {
  * id : UUID <<PK>>
  --
  * room_id : UUID <<FK>>
  sender_id : UUID <<FK>>
  * content : TEXT
}
entity "MessageReadStatus\n既読" as msg_read {
  * id : BIGINT <<PK>>
  --
  * message_id : UUID <<FK>>
  * user_id : UUID <<FK>>
}
entity "ChatAttachment\n添付ファイル" as msg_att {
  * id : UUID <<PK>>
  --
  * message_id : UUID <<FK>>
  * file : FILE
}
entity "Article\nイントラ記事" as article {
  * id : UUID <<PK>>
  --
  author_id : UUID <<FK>>
  approver_id : UUID <<FK>>
  * title : VARCHAR(200)
  * category : VARCHAR
}
entity "ArticleRead\n記事の既読" as article_read {
  * id : UUID <<PK>>
  --
  * article_id : UUID <<FK>>
  * user_id : UUID <<FK>>
}
entity "ArticleComment\n記事コメント" as article_comment {
  * id : UUID <<PK>>
  --
  * article_id : UUID <<FK>>
  * author_id : UUID <<FK>>
}
entity "Notification\n通知" as notification {
  * id : UUID <<PK>>
  --
  * user_id : UUID <<FK>>
  * type : VARCHAR(30)
  * title : VARCHAR(200)
}
entity "TodoItem\nTODO" as todo {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  project_id : UUID <<FK>>
  * status : VARCHAR
  due_date : DATE
}
entity "todo.DailyReport\n日報（TODOアプリ側）" as todo_daily {
  * id : UUID <<PK>>
  --
  * employee_id : UUID <<FK>>
  * report_date : DATE
  * status : VARCHAR(20)
}
entity "DocumentCategory\n文書カテゴリ" as doc_cat {
  * id : UUID <<PK>>
  --
  * name : VARCHAR(100)
  * slug : VARCHAR(50) <<UNIQUE>>
}
entity "Document\n文書" as doc {
  * id : UUID <<PK>>
  --
  category_id : UUID <<FK>>
  target_employee_id : UUID <<FK>>
  target_project_id : UUID <<FK>>
  * title : VARCHAR(300)
  * visibility : VARCHAR
}
entity "DocumentFile\n文書ファイル（版）" as doc_file {
  * id : UUID <<PK>>
  --
  * document_id : UUID <<FK>>
  * version : INTEGER
  * file : FILE
}
room ||--o{ room_member
user ||--o{ room_member
room ||--o{ msg
user |o--o{ msg
msg ||--o{ msg_read
msg ||--o{ msg_att
employee |o--o{ article
article ||--o{ article_read
article ||--o{ article_comment
user ||--o{ notification
employee ||--o{ todo
project |o--o{ todo
employee ||--o{ todo_daily
doc_cat |o--o{ doc
employee |o--o{ doc
project |o--o{ doc
doc ||--o{ doc_file
@enduml
```

> `Article.author` / `approver`、`Document.category` / `target_employee` / `target_project` などは複数行にわたる定義のため、NULL 可否や `on_delete` の指定は各 `models.py` を参照してください（本書では未確認）。

#### ⑥ その他（採用・オンボーディング・ストレスチェック・カレンダー・コンプライアンス）

```plantuml
@startuml
skinparam linetype ortho
entity "User" as user
entity "Employee" as employee
entity "JobPosting\n求人" as job {
  * id : UUID <<PK>>
  --
  created_by_id : UUID <<FK>>
  * title : VARCHAR(200)
  * employment_type : VARCHAR(20)
}
entity "Candidate\n応募者" as candidate {
  * id : UUID <<PK>>
  --
  * job_posting_id : UUID <<FK>>
  assigned_to_id : UUID <<FK>>
  * full_name : VARCHAR(100)
  * status : VARCHAR(20)
}
entity "Interview\n面接" as interview {
  * id : UUID <<PK>>
  --
  * candidate_id : UUID <<FK>>
  interviewer_id : UUID <<FK>>
  * scheduled_at : TIMESTAMP
}
entity "OnboardingTemplate\n入社手続きテンプレート" as ob_tpl {
  * id : UUID <<PK>>
  --
  * name : VARCHAR(200)
  * is_active : BOOLEAN
}
entity "OnboardingTemplateTask\nテンプレートのタスク" as ob_task {
  * id : UUID <<PK>>
  --
  * template_id : UUID <<FK>>
  * title : VARCHAR(200)
  due_days_from_hire : INTEGER
}
entity "OnboardingAssignment\n社員への割り当て" as ob_assign {
  * id : UUID <<PK>>
  --
  * template_id : UUID <<FK>>
  * employee_id : UUID <<FK>>
}
entity "OnboardingTaskItem\n社員ごとのタスク状況" as ob_item {
  * id : UUID <<PK>>
  --
  * assignment_id : UUID <<FK>>
  * template_task_id : UUID <<FK>>
  * is_completed : BOOLEAN
}
entity "StressCheckPeriod\nストレスチェック実施期間" as sc_period {
  * id : UUID <<PK>>
  --
  * title : VARCHAR(200)
  * start_date : DATE
}
entity "StressCheckResponse\n回答" as sc_resp {
  * id : UUID <<PK>>
  --
  * period_id : UUID <<FK>>
  * employee_id : UUID <<FK>>
  * answers : JSON
  * total_score : INTEGER
}
entity "UserCalendarToken\n外部カレンダー連携トークン" as cal_token {
  * id : UUID <<PK>>
  --
  * user_id : UUID <<FK>>
  * provider : VARCHAR(20)
}
entity "CalendarEvent\n予定" as cal_event {
  * id : UUID <<PK>>
  --
  * user_id : UUID <<FK>>
  * title : VARCHAR(200)
  * start_datetime : TIMESTAMP
}
entity "ComplianceChecklistSection\nチェックリストの章" as cp_sec {
  * id : UUID <<PK>>
  --
  * title : VARCHAR(100)
}
entity "ComplianceChecklistItem\nチェック項目" as cp_item {
  * id : UUID <<PK>>
  --
  * section_id : UUID <<FK>>
  * is_critical : BOOLEAN
}
entity "ComplianceChecklistProgress\nユーザーごとの進捗" as cp_prog {
  * id : UUID <<PK>>
  --
  * user_id : UUID <<FK>>
  * item_id : UUID <<FK>>
  * is_completed : BOOLEAN
}
user |o--o{ job
job ||--o{ candidate
employee |o--o{ candidate
candidate ||--o{ interview
employee |o--o{ interview
ob_tpl ||--o{ ob_task
ob_tpl ||--o{ ob_assign
employee ||--o{ ob_assign
ob_assign ||--o{ ob_item
ob_task ||--o{ ob_item
sc_period ||--o{ sc_resp
employee ||--o{ sc_resp
user ||--o{ cal_token
user ||--o{ cal_event
cp_sec ||--o{ cp_item
cp_item ||--o{ cp_prog
user ||--o{ cp_prog
@enduml
```

> AI 補助（`ai_assistant`）と分析（`analytics`）はテーブルを持ちません。AI の API キーは `User.anthropic_api_key` / `openai_api_key` に保存します。

---

### 1.3 テーブル定義詳細

主要モデルの実際の項目です。型は Django のフィールドを DB の型に読み替えて書いています。「選択肢」は `TextChoices`（決まった値だけを許す文字列）です。

#### User（ユーザー）— `apps/accounts/models.py`

| カラム | 型 | 制約 | 説明 |
|---|---|---|---|
| id | UUID | PK | 主キー（自動生成） |
| email | VARCHAR(254) | NOT NULL, UNIQUE | ログイン ID（`USERNAME_FIELD`） |
| password | VARCHAR | NOT NULL | ハッシュ化されたパスワード（Django 標準） |
| cognito_sub | VARCHAR(255) | UNIQUE, NULL 可 | 当初構想（Cognito 連携）の名残。現在は使っていない |
| role | VARCHAR(20) | NOT NULL, DEFAULT `employee` | 代表ロール（互換用）。`roles` の先頭と同期される |
| roles | JSON（配列） | DEFAULT `[]` | ロール（複数可）。権限判定はこちらを見る |
| ai_provider | VARCHAR(20) | DEFAULT `anthropic` | `anthropic` / `openai` |
| anthropic_api_key / openai_api_key | VARCHAR(200) | 空可 | 本人が設定画面で登録する AI の API キー |
| is_active | BOOLEAN | DEFAULT TRUE | 有効フラグ（退職処理で FALSE になる） |
| is_staff / is_superuser | BOOLEAN | DEFAULT FALSE | Django 管理サイト用 |
| created_at / updated_at | TIMESTAMP | NOT NULL | 作成・更新日時 |

ロール（`User.Role`）と権限判定プロパティ:

| ロール値 | 表示名 | `is_supervisor` / `is_manager` | `is_accounting` | `is_hr` | `is_admin` | `is_customer` |
|---|---|:-:|:-:|:-:|:-:|:-:|
| `employee` | 社員 | | | | | |
| `manager` | 管理職 | ○ | | | | |
| `accounting` | 経理 | ○ | ○ | | | |
| `hr` | 人事 | ○ | ○ | ○ | | |
| `labor` | 労務 | | | | | |
| `admin` | システム管理者 | ○ | ○ | ○ | ○ | |
| `customer` | 顧客 | | | | | ○ |

- `save()` のたびに `roles` と `role` を同期します（`roles` が空なら `[role]` を入れ、`roles` があれば `role = roles[0]`）。
- `is_supervisor` と `is_manager` は現在まったく同じ判定です（supervisor ロールを廃止した経緯による）。
- `labor`（労務）ロールは定義されていますが、どの権限判定にも含まれていません。

#### Employee（社員情報）— `apps/employees/models.py`

| カラム | 型 | 制約 | 説明 |
|---|---|---|---|
| id | UUID | PK | |
| user | UUID (FK → User) | UNIQUE（1対1）, CASCADE | ログインアカウント |
| employee_number | VARCHAR(20) | NOT NULL, UNIQUE | 社員番号 |
| last_name | VARCHAR(50) | NOT NULL | 姓 |
| first_name / last_name_kana / first_name_kana | VARCHAR(50) | 空可 | 名・カナ |
| birth_date / hire_date / retire_date | DATE | NULL 可 | 生年月日・入社日・退職日 |
| gender | VARCHAR(10) | NULL 可 | `male` / `female` / `other` |
| department / position | VARCHAR(100) | NOT NULL | 部署・役職（マスタではなく文字列） |
| grade | INTEGER（正の整数） | DEFAULT 1 | 等級（`SalaryGrade.grade` と対応） |
| employment_type | VARCHAR(20) | DEFAULT `full_time` | `full_time` / `part_time` / `contract` / `dispatch` |
| phone / personal_email | VARCHAR(20) / VARCHAR(254) | 空可 | 連絡先 |
| zip_code / address / nearest_station | VARCHAR | 空可 | 住所 |
| workplace_name / workplace_address / workplace_phone / commute_route | VARCHAR / TEXT | 空可 | 勤務先・通勤経路 |
| avatar | 画像ファイル | NULL 可 | 保存先 `avatars/` |
| bank_name / bank_branch / bank_account_type / bank_account_number / bank_account_holder | VARCHAR | 空可 | 給与振込口座 |
| managers | 多対多（自己参照） | — | 上司。逆方向は `subordinates`（部下） |
| created_at / updated_at | TIMESTAMP | NOT NULL | |

関連モデル: `EmergencyContact`（name / relationship / phone / sort_order）、`FamilyMember`（name / relationship / birth_date / is_dependent）、
`PersonnelChange`（人事異動: change_type・effective_date・before_* / after_*・status = `scheduled` / `applied` / `cancelled`）、
`RetirementProcedure`（退職手続き: retire_date・status = `in_progress` / `retired` / `cancelled`）と `RetirementChecklistItem`。

#### AttendanceRecord（勤怠記録）— `apps/attendance/models.py`

| カラム | 型 | 制約 | 説明 |
|---|---|---|---|
| id | UUID | PK | |
| employee | UUID (FK → Employee) | NOT NULL, CASCADE | |
| date | DATE | NOT NULL | 日付 |
| clock_in / clock_out | TIME | NULL 可 | 出勤・退勤時刻（編集・修正後の値） |
| stamped_clock_in / stamped_clock_out | TIME | NULL 可 | 打刻した時刻の原本（後から編集しても残る） |
| break_minutes | INTEGER | DEFAULT 60 | 休憩時間（分） |
| status | VARCHAR(20) | DEFAULT `draft` | `draft`（下書き）/ `confirmed`（確定）/ `modified`（修正済） |
| note | TEXT | 空可 | 備考 |
| created_at / updated_at | TIMESTAMP | NOT NULL | |

> **複合ユニーク制約**: `(employee, date)` ← 同じ社員が同じ日に 2 件登録できません。
> 時刻は TIME 型（日付を持たない）なので、**日をまたぐ勤務は 1 レコードで表現できません**（6.1 参照）。
> `work_minutes`（実労働）と `overtime_minutes`（残業）は DB のカラムではなく、モデルの計算プロパティです。

関連モデル:

| モデル | 主な項目 | 制約・補足 |
|---|---|---|
| AttendanceProjectRecord | attendance(FK), project(FK, PROTECT), minutes | UNIQUE `(attendance, project)`。1 日の勤怠をプロジェクト別の作業時間（分）に分ける |
| AttendanceModRequest | attendance(FK), applicant(FK), approver(FK), requested_clock_in, requested_clock_out, reason, status, approved_at | status = `pending` / `approved` / `rejected` |
| MonthlyClosing | employee(FK), year, month, status, submitted_at, approver(FK), approved_at, comment | UNIQUE `(employee, year, month)`。status = `draft`（未提出）/ `submitted`（申請中）/ `approved`（承認済）/ `rejected`（差戻し）。申請中・承認済の月は勤怠を編集できない |
| WorkRule | name(UNIQUE), work_start, work_end, standard_minutes(480), break_minutes(60), overtime_threshold(480), is_default | 勤怠ルールマスタ。**現在の残業計算はこのマスタを参照せず 480 分固定**（6.1 参照） |
| EmployeeHourlyRate | employee(FK), hourly_rate, valid_from, note | UNIQUE `(employee, valid_from)`。プロジェクト原価計算用の時間単価 |

#### Project（プロジェクト）と関連

| カラム | 型 | 制約 | 説明 |
|---|---|---|---|
| id | UUID | PK | |
| code | VARCHAR(50) | NOT NULL, UNIQUE | 件番 |
| name | VARCHAR(200) | NOT NULL | プロジェクト名 |
| description | TEXT | 空可 | 概要 |
| is_active | BOOLEAN | DEFAULT TRUE | 進行中かどうか |
| start_date / end_date | DATE | NULL 可 | 期間 |
| budget_amount / contract_amount | BIGINT（正の整数） | NULL 可 | 予算額・受注額（円）。未入力 = 未定 |
| created_at | TIMESTAMP | NOT NULL | |

- 管理者は `ProjectManager`（project, employee, role = `primary` 主 / `secondary` 従、UNIQUE `(project, employee)`）で持ちます。初期設計の `manager_id` カラムはありません。
- `ProjectTask`: project(FK), title, description, assignee(FK, NULL 可), status = `todo` / `in_progress` / `review` / `done`, start_date, end_date, progress（進捗率 %）, order。

#### LeaveBalance / LeaveRequest（有給・休暇）— `apps/leave/models.py`

| モデル | カラム | 型 | 制約 | 説明 |
|---|---|---|---|---|
| LeaveBalance | employee | UUID (FK) | NOT NULL | |
| | fiscal_year | INTEGER | NOT NULL | 年度（4 月始まり） |
| | granted_days / used_days / carried_days | DECIMAL(4,1) | DEFAULT 0 | 付与・使用・繰越日数 |
| LeaveRequest | employee / approver | UUID (FK) | approver は NULL 可 | 申請者・承認者 |
| | leave_type | VARCHAR(20) | NOT NULL | `annual`（有給）/ `special` / `sick` / `maternity` / `childcare` / `bereavement` |
| | start_date / end_date | DATE | NOT NULL | 期間 |
| | days | DECIMAL(4,1) | NOT NULL | 日数（半休は 0.5） |
| | reason | TEXT | 空可 | |
| | status | VARCHAR(20) | DEFAULT `pending` | `pending` / `approved` / `rejected` / `cancelled` |
| | approved_at / created_at | TIMESTAMP | | |

> `LeaveBalance` は UNIQUE `(employee, fiscal_year)`。残日数は `remaining_days = granted_days + carried_days - used_days`（計算プロパティ）。
> `LeaveObligationNotice` は「年 5 日取得」の通知を重複して送らないための記録です（UNIQUE `(employee, fiscal_year, stage)`、stage = `d90` / `d30` / `d7` / `overdue`）。

#### MBOGoal / MBOReport（MBO 目標と月報）— `apps/mbo/models.py`

| モデル | カラム | 型 | 制約 | 説明 |
|---|---|---|---|---|
| MBOGoal | employee | UUID (FK) | NOT NULL | |
| | year | INTEGER | NOT NULL | 年度 |
| | period | VARCHAR(20) | NOT NULL | `first_half`（上期）/ `second_half`（下期） |
| | period_start_month / period_end_month | SMALLINT | NULL 可 | 期間の開始・終了月（未設定なら 6 か月として扱う） |
| | title | VARCHAR(200) | NOT NULL | 目標タイトル |
| | target_level | TEXT | 空可 | 達成水準 |
| | weight | INTEGER | DEFAULT 100 | ウェイト（%）。同じ年度・期の合計が 100 になるよう管理（6.5） |
| | self_score / manager_score | DECIMAL(3,1) | NULL 可 | 自己評価・上司評価 |
| | status | VARCHAR(20) | DEFAULT `draft` | `draft` / `submitted` / `approved` / `evaluated` |
| MBOReport | goal | UUID (FK) | NOT NULL | |
| | month | DATE | NOT NULL | 対象月（その月の 1 日） |
| | action_content / result / next_month_issue | TEXT | 空可 | 行動内容・結果・来月の課題 |
| | self_score | DECIMAL(3,1) | NULL 可 | |
| | manager_comment / ai_suggestion | TEXT | 空可 | 上司コメント・AI 提案 |
| | status | VARCHAR(20) | DEFAULT `draft` | `draft` / `submitted` / `commented` |

> `MBOReport` は UNIQUE `(goal, month)`。
> **日報のモデルは 2 つあります**: `mbo.DailyReport`（content / ai_suggestion）と `todo.DailyReport`（content / tomorrow / issues）。どちらも UNIQUE `(employee, report_date)`。月報の AI 下書きが材料にするのは `todo.DailyReport` 側です（項目名 tomorrow / issues から判断）。

#### SalaryGrade / Allowance / EmployeeAllowance / Payslip（給与）— `apps/salary/models.py`

| モデル | 主な項目 | 補足 |
|---|---|---|
| SalaryGrade | grade（UNIQUE）, base_salary, valid_from, valid_to | 等級別の基本給 |
| Allowance | name, allowance_type, amount, is_active | allowance_type = `housing` / `secondment` / `technical` / `commute` / `family` / `certification` / `position` / `special` / `perfect_attendance` / `diligence` / `extra_overtime` / `other` |
| EmployeeAllowance | employee(FK), allowance(FK), amount（NULL ならマスタの金額）, valid_from, valid_to | 社員ごとの手当 |

Payslip（給与明細）: UNIQUE `(employee, year, month)`。金額はすべて正の整数（円）で DEFAULT 0。

| 区分 | カラム |
|---|---|
| キー | id, employee(FK), year, month |
| 支給 | base_salary, technical_allowance, secondment_allowance, housing_allowance, commute_allowance, family_allowance, certification_allowance, position_allowance, special_allowance, perfect_attendance_allowance, diligence_allowance, extra_overtime_pay, overtime_pay |
| 支給の合計 | total_allowances, gross_salary |
| 社会保険 | health_insurance, pension, employment_insurance, nursing_insurance, social_insurance_total |
| その他控除 | property_savings, company_housing_fee, union_fee, mutual_aid_fee, employee_stock_contribution, other_deductions |
| 税 | income_tax, resident_tax |
| 控除の合計・手取り | total_deductions, net_salary |
| 勤怠 | work_days, absence_days, paid_leave_days |
| その他 | cutoff_date, payment_date, note, status（`draft` 計算中 / `confirmed` 確定済）, payslip_url（URL。現在は未使用）, created_at |

#### AccountItem / ExpenseRequest（経費）— `apps/expense/models.py`

| モデル | カラム | 型 | 制約 | 説明 |
|---|---|---|---|---|
| AccountItem | code | VARCHAR(20) | UNIQUE | 科目コード |
| | name | VARCHAR(100) | NOT NULL | 科目名 |
| | category | VARCHAR(20) | NOT NULL | `travel` / `supplies` / `entertainment` / `communication` / `other` |
| | is_active | BOOLEAN | DEFAULT TRUE | |
| ExpenseRequest | applicant / approver | UUID (FK → Employee) | approver は NULL 可 | |
| | account_item | UUID (FK) | PROTECT | 勘定科目 |
| | expense_type | VARCHAR(20) | NOT NULL | `transportation`（交通費）/ `general`（一般経費） |
| | payment_type | VARCHAR(20) | DEFAULT `reimbursement` | `reimbursement`（立替払い）/ `advance`（先払い申請） |
| | amount | INTEGER | NOT NULL | 金額（円） |
| | expense_date | DATE | NOT NULL | 費用発生日 |
| | description | TEXT | NOT NULL | 内容 |
| | receipt_url | URL | 空可 | 領収書の URL（CSV 一括登録用） |
| | status | VARCHAR(20) | DEFAULT `pending` | `pending` / `approved` / `rejected` / `settled`（精算済） |
| | rejected_reason | TEXT | 空可 | |
| | approved_at / created_at | TIMESTAMP | | |

> 領収書ファイルは `ExpenseAttachment`（request(FK), file, file_name, file_size, content_type）に保存します。保存先は `expense/receipts/年/月/`。

#### ApprovalRequest（稟議）と関連 — `apps/approval/models.py`

| モデル | 主な項目 | 補足 |
|---|---|---|
| ApprovalTemplate | name, description, is_active | 稟議のひな形 |
| ApprovalRequest | title, category, applicant(FK), template(FK), amount（NULL 可）, content, attachments（JSON）, status, submitted_at | category = `purchase` / `travel` / `contract` / `budget` / `hr` / `other`。status = `draft` / `pending`（審査中）/ `approved` / `rejected` / `withdrawn` |
| ApprovalStep | request(FK), approver(FK), step_role, order, decision, comment, decided_at, decided_by(FK) | UNIQUE `(request, order)`。step_role = `supervisor` / `manager` / `accounting` / `custom`（既定）。decision = `pending` / `approved` / `rejected` / `skipped`。`decided_by` が `approver` と違えば代理承認 |
| ApprovalAttachment | request(FK), file, file_name, file_size, content_type, uploaded_by(FK) | 保存先 `approval/attachments/年/月/` |
| ApprovalDelegation | delegator(FK), delegate(FK), start_date, end_date, reason, created_by(FK) | 代理承認の設定。期間内だけ有効。解除は論理削除 |

#### Asset（資産）— `apps/assets/models.py`

| カラム | 型 | 制約 | 説明 |
|---|---|---|---|
| asset_number | VARCHAR(50) | UNIQUE | 資産番号 |
| name | VARCHAR(200) | NOT NULL | 名称 |
| category | UUID (FK → AssetCategory) | NULL 可, SET NULL | |
| serial_number / model / manufacturer | VARCHAR | 空可 | |
| purchase_date | DATE | NULL 可 | 購入日（未入力なら登録日を購入日とみなす） |
| purchase_price | INTEGER | NULL 可 | 購入金額（円） |
| useful_life_years | SMALLINT | NULL 可 | 耐用年数。未設定の資産は減価償却しない |
| warranty_expiry | DATE | NULL 可 | 保証期限 |
| location | VARCHAR(200) | 空可 | 保管場所 |
| status | VARCHAR(20) | DEFAULT `available` | `available` / `in_use` / `maintenance` / `disposed` |
| condition | VARCHAR(20) | DEFAULT `good` | `new` / `good` / `fair` / `poor` |
| assigned_to / assigned_at | UUID (FK → Employee) / DATE | NULL 可 | 貸与先・貸与日 |
| note | TEXT | 空可 | |

> `AssetHistory`（asset, event_type = `assigned` / `returned` / `maintenance` / `disposed`, employee, note, event_date）に貸出・返却の履歴を残します。

#### FinanceEntry / BalanceItem（経営管理）— `apps/finance/models.py`

| モデル | カラム | 型 | 制約 | 説明 |
|---|---|---|---|---|
| FinanceEntry | date | DATE | NOT NULL | 取引日 |
| | category | VARCHAR(20) | NOT NULL | `sales` / `cogs` / `sga` / `non_op_income` / `non_op_expense` / `extra_income` / `extra_loss` / `tax` |
| | subject | VARCHAR(100) | NOT NULL | 科目名（例: 地代家賃、外注費） |
| | amount | BIGINT（正の整数） | NOT NULL | 金額（円） |
| | counterparty | VARCHAR(200) | 空可 | 取引先 |
| | description | TEXT | 空可 | |
| | created_by | UUID (FK → User) | SET NULL | 登録者 |
| BalanceItem | year / month | INTEGER | month は 1〜12 | どの月末の残高か |
| | category | VARCHAR(20) | NOT NULL | `current_asset` / `fixed_asset` / `current_liability` / `fixed_liability` / `capital` |
| | name | VARCHAR(100) | NOT NULL | 名称（例: 現金預金、借入金） |
| | amount | BIGINT（正の整数） | NOT NULL | 残高（円） |
| | note | TEXT | 空可 | |
| | created_by | UUID (FK → User) | SET NULL | |

> `BalanceItem` にはユニーク制約がありません。同じ年月・区分・名称を 2 件登録した場合、集計では後から読んだ 1 件だけが採用されます（6.7 の「繰り越し」参照）。

#### Notification（通知）— `apps/notifications/models.py`

| カラム | 型 | 制約 | 説明 |
|---|---|---|---|
| user | UUID (FK → User) | NOT NULL, CASCADE | 通知先 |
| type | VARCHAR(30) | NOT NULL | `attendance_mod` / `leave_request` / `mbo_feedback` / `expense_request` / `overtime_alert` / `overtime_annual_alert` / `leave_alert` / `skill_expiry` / `system` / `stress_check` / `onboarding` |
| title | VARCHAR(200) | NOT NULL | |
| message | TEXT | NOT NULL | |
| related_url | VARCHAR(500) | 空可 | クリック時の遷移先（画面のパス） |
| is_read | BOOLEAN | DEFAULT FALSE | |
| created_at | TIMESTAMP | NOT NULL | |

> 通知は `Notification.send(user, type_, title, message, related_url='')` で作ります。メールやプッシュ通知は送らず、アプリ内の通知一覧に出るだけです。

#### AuditLog / LoginLog / AccessLog（ログ）— `apps/common/models.py`

| モデル | 主な項目 | 何を残すか |
|---|---|---|
| AuditLog | id(UUID), user(FK), action（`create` / `update` / `delete` / `restore`）, app_label, model_name, object_id, object_repr, changes（JSON）, ip_address, timestamp | **データがどう変わったか**。`SoftDeleteModel` を継承した全モデルの保存・削除・復元で自動記録 |
| LoginLog | id(UUID), user(FK), email, event（`login` / `failed` / `logout` / `locked` / `unlock`）, ip_address, user_agent, note, timestamp | **誰がいつログインしたか**。失敗も残す。アカウントロックの判定にも使う（6.9） |
| AccessLog | id(連番), user(FK), method, path, resource, status_code, duration_ms, ip_address, timestamp | **誰がどの API を呼んだか**。閲覧・ダウンロードも含む。`RequestLogMiddleware` が自動記録 |

> 3 つとも追記専用で、更新・削除の API はありません。`AccessLog.path` にはクエリ文字列（`?` 以降）を保存しません（個人情報が入りうるため）。

---

## 2. API詳細設計

API は Django REST Framework（DRF = Django で REST API を作るためのフレームワーク）で実装しています。
URL の割り当ては `backend/config/urls.py` → 各 `apps/*/urls.py` → 各 ViewSet の `@action(url_path=...)` の順にたどれます。
動いている環境では `/api/docs/`（Swagger UI = API をブラウザで試せる画面）と `/api/schema/`（OpenAPI 定義）でも確認できます。

### 2.1 共通仕様

| 項目 | 内容 |
|---|---|
| ベース URL | `/api/v1/` |
| 認証 | `Authorization: Bearer <アクセストークン>`（JWT。SimpleJWT で発行） |
| 既定の権限 | ログイン必須（`IsAuthenticated`）。ログイン・トークン更新・ヘルスチェックだけ認証不要 |
| Content-Type | `application/json`。ファイルを送る API は `multipart/form-data` |
| ページネーション | `?page=1&page_size=20`（既定 20 件、`page_size` は最大 100）。`config/pagination.py` の `StandardPagination` |
| 日時 | ISO 8601。タイムゾーンは `Asia/Tokyo`（DB には UTC で保存） |
| ヘルスチェック | `GET /api/v1/health/` → `{"status": "ok"}` |

**ページネーションの応答形式**（ModelViewSet の一覧）

```json
{
  "count": 50,
  "next": "http://localhost:8000/api/v1/employees/?page=2",
  "previous": null,
  "results": [ ... ]
}
```

> ページ分割**しない**一覧もあります: 経営管理の取引・残高（`pagination_class = None`）、時間単価、通知（最新 50 件固定）、ストレスチェック回答、集計系の API（配列やオブジェクトをそのまま返す）。

#### 権限の書き方（この章の表で使う略称）

権限クラスは `apps/accounts/permissions.py`、判定は `User` のプロパティ（1.3 の表）です。

| 略称 | 権限クラス / 判定 | 対象ロール |
|---|---|---|
| 認証済み | `IsAuthenticated` | ログインしていれば誰でも（顧客を含む） |
| 社員 | `IsNotCustomer` | 顧客（customer）以外 |
| 管理職以上 | `IsSupervisor` / `user.is_manager` / `user.is_supervisor` | manager・accounting・hr・admin |
| 経理以上 | `IsAccounting` / `user.is_accounting` | accounting・hr・admin |
| 人事以上 | `IsHR` / `user.is_hr` | hr・admin |
| 管理者 | `IsAdmin` / `user.is_admin` | admin のみ |

多くの API は「権限クラスで入口を絞る」＋「`get_queryset()` で見えるデータを絞る（一般社員は自分の分だけ）」の 2 段構えです。

#### 標準 CRUD と論理削除

表で **CRUD** と書いたものは、DRF の `ModelViewSet` が自動で用意する次の 5 つを指します。

| メソッド | パス | 動き |
|---|---|---|
| GET | `/{リソース}/` | 一覧 |
| POST | `/{リソース}/` | 作成 |
| GET | `/{リソース}/{id}/` | 詳細 |
| PUT / PATCH | `/{リソース}/{id}/` | 更新 |
| DELETE | `/{リソース}/{id}/` | **論理削除**（`is_deleted=True`。204 を返す） |

`SoftDeleteViewSetMixin`（`apps/common/mixins.py`）を継承した ViewSet には、さらに `POST /{リソース}/{id}/restore/`（削除の取り消し）が付きます。

#### エラーレスポンス

共通の例外ハンドラは設定していないため、**エラーの形は発生箇所によって 3 種類**あります。フロントはこの 3 つを見分けて表示します。

| 種類 | 形 | 例 |
|---|---|---|
| DRF 標準（認証・権限・404 など） | `{"detail": "メッセージ"}` | `{"detail": "認証情報が含まれていません。"}` |
| DRF 標準（入力チェック） | `{"項目名": ["メッセージ", ...]}` | `{"new_password": ["この項目は12文字以上にしてください。"]}` |
| 各 View が個別に返すもの | `{"error": "メッセージ"}`（追加項目が付くこともある） | `{"error": "本日はすでに出勤打刻済みです"}` |

#### HTTP ステータスとエラーコード一覧

`code` を持つのは下表のものだけです（当初設計の `VALIDATION_ERROR` などの共通コードは実装されていません）。

| HTTP | 応答の例 | 発生する場面 |
|---|---|---|
| 400 | `{"項目": [...]}` / `{"error": "..."}` | 入力値エラー、状態が合わない操作（例: 申請中でないものを承認） |
| 401 | `{"detail": "..."}` | トークンなし・期限切れ、ログイン失敗（メール・パスワード違い） |
| 403 | `{"detail": "..."}` / `{"error": "権限がありません"}` | 権限不足 |
| 404 | `{"detail": "..."}` / `{"error": "..."}` | 対象が無い（社員情報が未登録のユーザーが打刻した場合なども 404） |
| 409 | `{"error": "本日はすでに出勤打刻済みです"}` | 二重打刻 |
| 409 | `{"detail": "...締め申請中または承認済のため変更できません。"}` | 月締め中の月の勤怠を変更しようとした（`MonthLockedError`、内部コード `month_locked`） |
| 429 | `{"code": "account_locked", "detail": "...約N分後に...", "locked_until": "日時"}` | ログイン連続失敗によるアカウントロック中（4.3） |
| 400〜504 | `{"error": "...", "code": "<下記>"}` | AI 機能（領収書読み取り・月報下書き）の失敗 |
| 500 | `{"error": "AI生成に失敗しました: ..."}` など | AI 補助 API（`/api/v1/ai/*`）の失敗、テンプレートファイルが無い場合など |

AI 機能（`apps/ai_assistant/services.py` の `AIServiceError`）の `code`:

| code | HTTP | 意味 |
|---|---|---|
| `api_key_missing` | 400 | 本人の API キーが未登録 |
| `provider_not_supported` | 400 | AI プロバイダーに OpenAI を選んでいる（この機能は Anthropic のみ） |
| `api_key_invalid` / `api_key_forbidden` | 400 | API キーが無効 / 権限・契約の問題 |
| `bad_request` | 400 | AI が内容を処理できない（ファイル形式・サイズなど） |
| `refused` | 422 | AI が安全上の理由で応答を断った |
| `rate_limited` / `connection_error` | 503 | 利用上限 / 接続できない |
| `timeout` | 504 | 応答が 90 秒を超えた |
| `api_error` / `truncated_response` / `invalid_response` | 502 | AI 側のエラー / 応答が途中で切れた / JSON として読めない |
| `no_employee` / `goal_not_found` | 400 / 404 | 月報下書き: 社員情報なし / 目標が見つからない |

> AI 機能が 401 を返さないのは意図的です。フロントの共通処理（`lib/api.ts`）が 401 を「ログイン切れ」とみなしてトークン更新・ログアウトに進むためです。アカウントロックが 429 なのも同じ理由です。

---

### 2.2 認証 API（`/api/v1/auth/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| POST | `/auth/login/` | ログイン。JWT とユーザー情報を返す。成功・失敗を LoginLog に記録 | 不要 |
| POST | `/auth/refresh/` | リフレッシュトークンで新しいアクセストークンを取得（リフレッシュトークンも新しくなる） | 不要 |
| POST | `/auth/logout/` | リフレッシュトークンを無効化（ブラックリスト登録） | 認証済み |
| GET | `/auth/me/` | ログイン中ユーザーの情報 | 認証済み |
| POST | `/auth/password/change/` | パスワード変更（現在のパスワードが必要。新パスワードは 12 文字以上） | 認証済み |
| GET / POST | `/auth/api-key/` | AI の API キーの登録状況を取得 / 登録・削除 | 認証済み |

#### POST `/api/v1/auth/login/`

**リクエスト**
```json
{ "email": "user@example.com", "password": "（パスワード）" }
```
**レスポンス** `200 OK`
```json
{
  "refresh": "eyJhbGci...",
  "access": "eyJhbGci...",
  "user": {
    "id": "uuid",
    "email": "user@example.com",
    "role": "employee",
    "full_name": "山田 太郎"
  }
}
```
- `user.role` は代表ロール 1 つだけです（複数ロール `roles` は含まれません）。社員情報が無いユーザーの `full_name` はメールアドレスになります。
- 失敗時は `401`（`{"detail": "..."}`）。ロック中は `429`（2.1 の表）。

#### その他の入出力

| API | リクエスト | レスポンス |
|---|---|---|
| `POST /auth/refresh/` | `{"refresh": "..."}` | `{"access": "...", "refresh": "..."}` |
| `POST /auth/logout/` | `{"refresh_token": "..."}` | `{"message": "ログアウトしました"}`（トークン不正は 400） |
| `GET /auth/me/` | — | `{"id", "email", "role", "is_active"}` ＋ 社員情報があれば `full_name` / `department` / `employee_number` |
| `POST /auth/password/change/` | `{"old_password": "...", "new_password": "..."}` | `{"message": "パスワードを変更しました"}` |
| `GET /auth/api-key/` | — | `{"provider", "anthropic_has_key", "anthropic_masked", "openai_has_key", "openai_masked"}`（キー本体は返さず、末尾 6 文字だけ見せる） |
| `POST /auth/api-key/` | `{"provider": "anthropic" または "openai", "api_key": "..."}`（空文字で削除） | `{"message": "APIキーを保存しました", "provider": "..."}` |

**未実装（構想）**: パスワードリセット（メール送信）、MFA（TOTP = ワンタイムパスワードによる 2 段階認証）、Cognito 連携。該当するエンドポイントはありません。

---

### 2.3 社員情報 API（`/api/v1/employees/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/employees/` | 社員一覧。**管理職未満は自分の 1 件だけ**返る。`?for_project=true` を付けると全社員を返す（プロジェクト管理者の選択用） | 認証済み |
| POST | `/employees/` | 社員と User アカウントを同時に作成。仮パスワードを発行して応答に含める | 人事以上 |
| GET | `/employees/{id}/` | 社員詳細（緊急連絡先・家族を含む） | 認証済み（見える範囲は一覧と同じ） |
| PUT / PATCH | `/employees/{id}/` | 社員情報の更新 | 認証済み（見える範囲のレコードのみ） |
| DELETE | `/employees/{id}/` | 論理削除。勤怠・休暇・給与など本人の関連データもまとめて非表示にする | 人事以上 |
| GET / PATCH | `/employees/me/` | 自分の社員情報の取得 / 更新 | 認証済み |
| PATCH | `/employees/{id}/update-phone/` | 電話番号の更新 | 本人または管理職以上 |
| GET / POST | `/employees/{id}/emergency-contacts/` | 緊急連絡先の一覧 / 追加 | 本人または管理職以上 |
| PATCH / DELETE | `/employees/{id}/emergency-contacts/{contact_id}/` | 緊急連絡先の更新 / 削除 | 本人または管理職以上 |
| POST | `/employees/{id}/upload-avatar/` | アバター画像のアップロード（multipart） | 本人または管理職以上 |
| GET | `/employees/org-chart/` | 組織図データ（全社員の id・氏名・部署・役職・等級・`manager_ids`・`avatar_url`） | 認証済み |
| GET | `/employees/template-csv/` | 一括登録用 CSV テンプレート | 人事以上 |
| POST | `/employees/import-csv/` | CSV で社員を一括登録（5.3） | 人事以上 |

`POST /employees/` のレスポンス例（`201 Created`）:
```json
{ "message": "社員アカウントを作成しました", "email": "user@example.com", "temp_password": "（自動生成）" }
```

人事異動・退職手続き:

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/employees/personnel-changes/` , `/{id}/` | 人事異動の履歴。人事は全員分、それ以外は自分と部下の分。`?employee=<社員ID>` | 社員 |
| POST | `/employees/personnel-changes/` | 異動を登録。発令日が今日以前なら即反映、未来日なら「予定」 | 人事以上 |
| DELETE | `/employees/personnel-changes/{id}/` | 予定の取消（状態を `cancelled` にする。反映済みは取り消せない） | 人事以上 |
| POST | `/employees/personnel-changes/apply-due/` | 発令日が来た予定をまとめて反映 | 人事以上 |
| CRUD | `/employees/retirements/` | 退職手続き（開始するとチェックリストが作られる）。`?employee=<社員ID>` | 人事以上 |
| POST | `/employees/retirements/{id}/items/` | チェック項目の追加 | 人事以上 |
| PATCH / DELETE | `/employees/retirements/{id}/items/{item_id}/` | チェック項目の更新（`is_done`・`title`）/ 削除 | 人事以上 |
| POST | `/employees/retirements/{id}/finalize/` , `/revert/` | 退職処理の実行（アカウント無効化）/ 取り消し | 人事以上 |
| POST | `/employees/retirements/process-due/` | 退職日が来た手続きをまとめて処理 | 人事以上 |

> 予定の反映は管理コマンド（`python manage.py apply_personnel_changes` / `process_retirements`）でも実行できます。定期実行の仕組み（cron など）はリポジトリ内では設定していません。

---

### 2.4 出退勤・プロジェクト API（`/api/v1/attendance/`）

#### 打刻・勤怠レコード

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/attendance/` | 勤怠一覧。`?year_month=2026-04`。管理職以上は `?employee_id=` で他の社員を指定可（未指定なら自分の分） | 社員 |
| GET | `/attendance/{id}/` | 勤怠 1 件 | 社員 |
| PATCH | `/attendance/{id}/` | 勤怠の編集（時刻・休憩・備考・プロジェクト別作業時間）。保存すると status が `modified` になる | 本人または管理職以上（管理職以上が他の社員のレコードを扱うときも `?employee_id=` が必要。付けないと自分の分しか検索されず 404 になる） |
| POST | `/attendance/clock-in/` | 出勤打刻（今日のレコードを作成） | 社員 |
| POST | `/attendance/clock-out/` | 退勤打刻（今日のレコードを更新し `confirmed` に。36 協定アラートを判定） | 社員 |
| GET | `/attendance/summary/` | 自分の月次集計。`?year_month=` | 社員 |
| GET | `/attendance/overtime-dashboard/` | 全社員の残業状況（36 協定モニタリング）。`?year_month=` | 管理職以上 |
| GET | `/attendance/overtime-dashboard-csv/` | 上と同じ内容の CSV | 管理職以上 |

> `PUT` と `DELETE` は勤怠レコードでは使えません（`http_method_names` で禁止）。
> 月締めが「申請中」「承認済」の月は、打刻・編集・取込・修正申請がすべて `409` になります。

**POST `/attendance/clock-in/`** — リクエスト `{"note": "テスト対応"}`（省略可）/ レスポンス `201 Created`
```json
{
  "id": "uuid",
  "date": "2026-04-09",
  "clock_in": "09:00:12",
  "clock_out": null,
  "stamped_clock_in": "09:00:12",
  "stamped_clock_out": null,
  "break_minutes": 60,
  "status": "draft",
  "note": "テスト対応",
  "project_records": [],
  "work_minutes": 0,
  "overtime_minutes": 0
}
```
- プロジェクトは打刻時には指定しません。後から `PATCH` で `project_records`（プロジェクト別の作業分数）を入れます。合計が実労働時間を超えるとエラーになります。
- すでに今日のレコードがあれば `409`。

**POST `/attendance/clock-out/`** — リクエスト `{"break_minutes": 60}`（省略時 60、0 以上）。出勤記録が無ければ `404`。

**GET `/attendance/summary/`** — レスポンス
```json
{
  "year_month": "2026-04",
  "total_work_days": 20,
  "total_work_minutes": 9600,
  "total_overtime_minutes": 510,
  "overtime_alert": false,
  "night_minutes": 60,
  "holiday_work_minutes": 0,
  "interval_shortage_count": 1,
  "interval_shortages": [
    { "date": "2026-04-15", "prev_clock_out": "23:30", "clock_in": "08:30", "rest_minutes": 540, "shortage_minutes": 120 }
  ],
  "interval_threshold_minutes": 660,
  "closing_status": "draft"
}
```
時間はすべて「分」です。`overtime_alert` は月間残業が 60 時間以上で `true`（6.2）。

#### エクスポート・取込（詳細は 5.2）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/attendance/template/` | OC 作業表（XLSX）に勤怠を書き込んでダウンロード。`?year=2026`、管理職以上は `&employee_id=` | 社員 |
| GET | `/attendance/csv-export/` | 月次の勤怠を CSV で出力。`?year_month=` | 社員（自分の分） |
| GET | `/attendance/pdf-export/` | 月次の勤怠を PDF で出力。`?year_month=` | 社員（自分の分） |
| POST | `/attendance/upload/` | XLSX / CSV をアップロードして即登録・更新（multipart: `file`、管理職以上は `employee_id`） | 社員 |
| POST | `/attendance/worksheet-preview/` | OC 作業表（XLSX）を解析して確認用データを返す（DB には書かない） | 社員 |
| POST | `/attendance/worksheet-commit/` | 確認画面でチェックした項目だけを登録 | 社員 |

#### 打刻修正申請

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/attendance/modification-requests/` | 修正申請。管理職以上は全件、それ以外は自分の申請だけ見える。作成すると上司に通知 | 社員 |
| PATCH | `/attendance/modification-requests/{id}/approve/` | 承認 / 却下。`{"action": "approve"}`（既定）または `"reject"`。承認すると勤怠の時刻が書き換わる | 管理職以上 |

作成リクエスト例:
```json
{
  "attendance": "勤怠レコードのUUID",
  "requested_clock_in": "09:00:00",
  "requested_clock_out": "18:30:00",
  "reason": "打刻忘れのため"
}
```

#### 月締め（`/attendance/closings/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/attendance/closings/my/` | 自分のその月の締め状態。`?year_month=` | 社員 |
| POST | `/attendance/closings/submit/` | 締め申請。`{"year_month": "2026-04"}` | 社員（本人） |
| POST | `/attendance/closings/withdraw/` | 申請の取り下げ（申請中のみ） | 社員（本人） |
| GET | `/attendance/closings/pending/` | 自分が承認できる申請中の一覧（上司 = 部下の分、管理職以上 = 全員分、代理承認の分も含む） | 社員 |
| GET | `/attendance/closings/overview/` | 対象社員全員の締め状況。`?year_month=` | 管理職以上 |
| POST | `/attendance/closings/{id}/approve/` | 承認 | 申請者の上司（代理含む）または管理職以上。自分の申請は不可 |
| POST | `/attendance/closings/{id}/reject/` | 差戻し。`{"comment": "理由"}` 必須 | 同上 |
| POST | `/attendance/closings/{id}/reopen/` | 承認取消（承認済 → 差戻し） | 人事以上 |

締め申請が通らない条件: まだ始まっていない月 / すでに申請中・承認済 / 退勤時刻が未入力の日がある / 承認待ちの打刻修正申請がある。

#### プロジェクト・タスク・原価

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/attendance/projects/` | プロジェクト。一覧は進行中（`is_active=True`）のみ | 社員 |
| GET | `/attendance/projects/{id}/gantt/` | ガントチャート用データ（タスク一覧） | 社員 |
| GET | `/attendance/projects/{id}/template-csv/` | タスク一括登録用 CSV テンプレート | 社員 |
| POST | `/attendance/projects/{id}/import-tasks/` | タスクを CSV で一括登録 | 社員 |
| GET | `/attendance/projects/projects-template-csv/` | プロジェクト一括登録用 CSV テンプレート | 社員 |
| POST | `/attendance/projects/import-projects/` | プロジェクトを CSV で一括登録 | 社員 |
| CRUD | `/attendance/project-tasks/` | タスク。`?project=<ID>` で絞り込み | 社員 |
| GET | `/attendance/project-costs/` | プロジェクト原価のサマリー。`?from=2026-04&to=2026-09` | 社員（下記の範囲） |
| GET | `/attendance/project-costs/{id}/` | 1 プロジェクトの原価詳細（月別・社員別） | 同上 |
| GET | `/attendance/project-costs/export-csv/` | 原価の CSV。`?breakdown=members` で社員別 | 同上 |
| PATCH | `/attendance/project-costs/{id}/budget/` | 予算額・受注額の更新（`null` で未設定に戻す） | 管理職以上 |
| CRUD | `/attendance/hourly-rates/` | 社員の時間単価。`?employee_id=` | 経理以上 |
| GET | `/attendance/hourly-rates/current/` | 全社員の「今日時点で有効な単価」 | 経理以上 |

原価 API で見える範囲: 管理職以上 = 全プロジェクトの金額（社員別の金額は経理以上のみ）、それ以外 = 自分が管理者（`ProjectManager`）のプロジェクトの**作業時間のみ**（金額は見えない）。

---

### 2.5 有給・休暇 API（`/api/v1/leave/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/leave/balances/` , `/{id}/` | 有給残日数（読み取り専用）。管理職以上は全員分（`?employee_id=` で絞り込み）、それ以外は自分の分 | 社員 |
| CRUD | `/leave/requests/` | 休暇申請。管理職以上は全件、それ以外は自分の申請。作成すると上司に通知 | 社員 |
| PATCH | `/leave/requests/{id}/approve/` | 承認 / 却下。`{"action": "approve"}`（既定）または他の値で却下。有給の承認で `used_days` を加算 | 管理職以上 |
| PATCH | `/leave/requests/{id}/cancel/` | 取消（申請中・承認済のみ）。承認済の有給は `used_days` を戻す | 本人 |
| GET | `/leave/obligation/` | 年 5 日取得の状況一覧。人事 = 全社員、上司 = 部下のみ。`?fiscal_year=&department=&status=danger,warning&shortage_only=true` | 管理職以上 |
| GET | `/leave/obligation/export/` | 上の一覧の CSV | 管理職以上 |
| GET | `/leave/obligation/me/` | 自分の年 5 日取得の状況（対象外なら `{"applicable": false}`） | 社員 |
| POST | `/leave/obligation/notify/` | 不足者と上司への通知を手動実行。`{"fiscal_year": 2026, "dry_run": true}`（省略可） | 人事以上 |

残日数のレスポンス項目: `id`, `fiscal_year`, `granted_days`, `used_days`（ほか `carried_days`・`remaining_days` などは `LeaveBalanceSerializer` を参照）。

休暇申請のリクエスト例（`days` は必須。半休は 0.5）:
```json
{
  "leave_type": "annual",
  "start_date": "2026-04-20",
  "end_date": "2026-04-21",
  "days": 2.0,
  "reason": "私用のため"
}
```

---

### 2.6 MBO API（`/api/v1/mbo/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/mbo/goals/` | 目標。`?year=2026&period=first_half`。管理職以上は全員分（`?employee_id=`）、それ以外は自分の分。作成時にウェイト合計が 100 を超えると 400 | 社員 |
| PATCH | `/mbo/goals/{id}/submit/` | 目標を提出（ウェイト合計がちょうど 100 でないと 400）。上司に通知 | 本人 |
| PATCH | `/mbo/goals/{id}/approve/` | 目標を承認（提出済のみ）。承認後に月報を作成できる | 管理職以上 |
| PATCH | `/mbo/goals/{id}/evaluate/` | 上司評価。`{"manager_score": 4.0}` → status が `evaluated` | 管理職以上 |
| CRUD | `/mbo/reports/` | 月間報告。`?goal_id=`。作成は承認済（または評価済）の目標に対してのみ | 社員 |
| PATCH | `/mbo/reports/{id}/submit/` | 月報を上司に申請（下書きのみ） | 本人 |
| PATCH | `/mbo/reports/{id}/comment/` | 上司コメント。`{"manager_comment": "..."}` → status が `commented` | 管理職以上 |
| POST | `/mbo/reports/{id}/ai-suggest/` | AI の改善提案を生成して `ai_suggestion` に保存（Amazon Bedrock を呼ぶ。6.6） | 社員 |
| CRUD | `/mbo/daily/` | 日報（MBO アプリ側）。管理職以上は全員分 | 社員 |
| POST | `/mbo/daily/{id}/ai-suggest/` | 日報への AI 提案（Bedrock） | 社員 |
| POST | `/mbo/report-draft/` | 日報などを材料に、月報の下書きを AI で作成（保存はしない。本人の API キーを使用） | 社員 |

目標登録のリクエスト例:
```json
{
  "year": 2026,
  "period": "first_half",
  "title": "新機能リリース3件達成",
  "target_level": "月1件以上のリリースを継続する",
  "weight": 40
}
```

月報登録のリクエスト例:
```json
{
  "goal": "目標のUUID",
  "month": "2026-04-01",
  "action_content": "APIの設計・実装を行った",
  "result": "予定通り1件リリース完了",
  "next_month_issue": "テスト自動化の範囲を広げる"
}
```

`POST /mbo/report-draft/` — リクエスト `{"month": "2026-12", "goal_id": "目標のUUID（省略可）"}`。
対象月の本人の日報（`todo.DailyReport`）・TODO・プロジェクト別作業時間を材料に、月報の 3 欄（行動内容・結果・来月の課題）の下書きを返します。応答の項目名は `apps/mbo/report_draft_ai.py` の `DRAFT_SCHEMA` / `normalize_draft()` を参照してください（本書では未確認）。

**未実装（構想）**: 目標・月報の PDF / XLSX エクスポート（`/mbo/goals/{id}/export/`）。

---

### 2.7 給与 API（`/api/v1/salary/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/salary/grades/` , `/{id}/` | 等級別基本給マスタ | 認証済み |
| POST / PUT / PATCH / DELETE | `/salary/grades/...` | 等級マスタの登録・更新・削除 | 人事以上 |
| GET | `/salary/allowances/` , `/{id}/` | 手当マスタ | 認証済み |
| POST / PUT / PATCH / DELETE | `/salary/allowances/...` | 手当マスタの登録・更新・削除 | 人事以上 |
| CRUD | `/salary/employee-allowances/` | 社員手当。経理以上は全員分（`?employee_id=`）、それ以外は自分の分 | 社員 |
| GET | `/salary/payslips/` , `/{id}/` | 給与明細（読み取り専用）。経理以上は全員分（`?employee_id=`）、それ以外は自分の分 | 社員 |
| POST | `/salary/payslips/calculate/` | 給与計算を実行して明細を作成・更新（6.3） | 経理以上 |
| PATCH | `/salary/payslips/{id}/update/` | 手当・控除・勤怠日数・状態などを手で修正し、合計を再計算 | 人事以上 |
| GET | `/salary/payslips/{id}/download/` | 給与明細を XLSX でダウンロード | 本人または経理以上 |
| GET | `/salary/payslips/{id}/download-pdf/` | 給与明細を PDF でダウンロード | 本人または経理以上 |
| GET | `/salary/payslips/template-csv/` | 明細一括登録用 CSV テンプレート | 経理以上 |
| POST | `/salary/payslips/import-csv/` | 明細を CSV で一括登録 | 経理以上 |

**POST `/salary/payslips/calculate/`**

リクエスト（`employee_id` を省略すると月締め対象の全社員）
```json
{ "year": 2026, "month": 4, "employee_id": "uuid" }
```
レスポンス `200 OK`
```json
{
  "calculated": 12,
  "payslips": [ { "...": "給与明細（PayslipSerializer）" } ],
  "skipped": [
    {
      "employee_id": "uuid", "employee_number": "E010", "full_name": "鈴木 花子",
      "department": "営業部", "status": "submitted", "status_label": "申請中"
    }
  ]
}
```
- **勤怠の月締めが「承認済」の社員だけ**を計算します。未承認の社員は `skipped` に入ります。
- 1 人も計算できなかった場合は `400`（`error` に案内文、`skipped` 付き）。

> 給与の 3 つのマスタ系 ViewSet（grades / allowances / employee-allowances）は `SoftDeleteViewSetMixin` を使っていないため `restore` はありません（DELETE はモデル側の仕組みで論理削除になります）。

---

### 2.8 経費申請 API（`/api/v1/expense/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/expense/account-items/` , `/{id}/` | 勘定科目（有効なもののみ） | 認証済み |
| POST / PUT / PATCH / DELETE | `/expense/account-items/...` | 勘定科目の登録・更新・削除 | 経理以上 |
| GET | `/expense/account-items/export-csv/` | 勘定科目を CSV でダウンロード | 認証済み |
| POST | `/expense/account-items/import-csv/` | 勘定科目を CSV で一括更新（5.3） | 人事以上（経理以上の権限に加えて View 内で人事判定） |
| CRUD | `/expense/requests/` | 経費申請。管理職以上は全件、それ以外は自分の申請。作成すると上司に通知 | 社員 |
| PATCH | `/expense/requests/{id}/approve/` | 承認 / 却下。`{"action": "approve"}` または `{"action": "reject", "rejected_reason": "..."}` | 管理職以上 |
| POST | `/expense/requests/{id}/attachments/` | 領収書ファイルの追加（multipart: `file`） | 社員 |
| DELETE | `/expense/requests/{id}/attachments/{attach_id}/` | 領収書ファイルの削除 | 社員 |
| GET | `/expense/requests/{id}/attachments/{attach_id}/download/` | 領収書ファイルのダウンロード | 社員 |
| GET | `/expense/requests/template-csv/` | 経費一括登録用 CSV テンプレート | 経理以上 |
| POST | `/expense/requests/import-csv/` | 経費申請を CSV で一括登録（各行を `pending` で作成） | 経理以上 |
| POST | `/expense/receipt-read/` | 領収書（画像・PDF、5MB まで）を AI で読み取り、入力候補を返す（保存はしない） | 社員 |

経費申請の作成（JSON）:

| フィールド | 型 | 説明 |
|---|---|---|
| `expense_type` | string | `transportation` / `general` |
| `payment_type` | string | `reimbursement`（既定）/ `advance` |
| `account_item` | UUID | 勘定科目 |
| `amount` | integer | 金額（円） |
| `expense_date` | date | 費用発生日 |
| `description` | string | 内容説明 |

領収書は申請を作成したあと、`/attachments/` に別リクエストで送ります（申請本体と同時には送りません）。

`POST /expense/receipt-read/` のレスポンス項目（`receipt_ai.py` の `normalize_receipt()`）: `expense_date` / `amount` / `vendor` / `summary` / `expense_type` / `account_item`（`{id, code, name}`）/ `invoice_number` など。AI の出力はサーバー側で検証・整形してから返します（6.6）。

---

### 2.9 スキル API（`/api/v1/skills/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/skills/` | スキル・資格。管理職以上は全員分（`?employee_id=`）、それ以外は自分の分。作成時は自分のスキルとして登録 | 社員 |
| GET | `/skills/expiry-alert/` | 有効期限が今日から 90 日以内のスキル一覧（管理職未満は自分の分） | 社員 |
| POST | `/skills/notify-expiry/` | 資格期限の通知（90 日前・30 日前・期限切れ）を手動実行。`{"dry_run": true}`（省略可） | 人事以上 |
| GET | `/skills/engineer-search/` | 資格から技術者を検索。`?skill_name=技術士,RCCM&category=certificate&level=&department=&valid_only=true`（資格名は部分一致、複数は AND） | 管理職以上 |
| GET | `/skills/engineer-search/export/` | 検索結果のダウンロード | 管理職以上 |
| POST | `/skills/{id}/upload-certificate/` | 認定証ファイルのアップロード（multipart） | 社員 |
| GET | `/skills/{id}/download-certificate/` | 認定証ファイルのダウンロード | 社員 |

登録リクエスト例（`level` は数値ではなく自由記述の文字列）:
```json
{
  "skill_name": "基本情報技術者",
  "category": "certificate",
  "level": "合格",
  "organizer": "IPA",
  "certified_date": "2025-06-01",
  "expiry_date": null
}
```
`category`: `language`（プログラミング言語）/ `framework` / `infra` / `management` / `lang_spoken`（語学）/ `certificate`（資格）/ `other`。

---

### 2.10 通知 API（`/api/v1/notifications/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/notifications/` | 自分宛ての通知（新しい順に最大 50 件）と未読件数 | 認証済み |
| PATCH | `/notifications/{id}/read/` | 1 件を既読にする | 認証済み |
| PATCH | `/notifications/read-all/` | すべて既読にする | 認証済み |

レスポンス（一覧）: `{"unread_count": 3, "results": [ ... ]}`。既読 API は `{"status": "ok"}`。

---

### 2.11 電子稟議 API（`/api/v1/approval/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/approval/templates/` | 稟議テンプレート | 社員 |
| CRUD | `/approval/requests/` | 稟議申請。管理職以上は全件、それ以外は「自分の申請」＋「自分（または代理している承認者）が承認ルートに入っている申請」 | 社員 |
| POST | `/approval/requests/build-default-steps/` | 申請者の上司関係から承認ルート案（上司 → 部門長 → 財務）を作って返す | 社員 |
| POST | `/approval/requests/{id}/submit/` | 下書きを申請（`pending`）にし、1 番目の承認者に通知 | 社員 |
| GET | `/approval/requests/pending-for-me/` | いま自分の承認番になっている申請（代理分を含む。各件に `my_step` が付く） | 社員 |
| PATCH | `/approval/requests/{id}/decide/` | 承認 / 却下 | そのステップの承認者または代理人 |
| POST | `/approval/requests/{id}/withdraw/` | 取り下げ（下書き・審査中のみ） | 申請者本人 |
| POST | `/approval/requests/{id}/attachments/` | 添付ファイルの追加（multipart） | 社員 |
| DELETE | `/approval/requests/{id}/attachments/{attach_id}/` | 添付ファイルの削除 | 社員 |
| GET | `/approval/requests/{id}/attachments/{attach_id}/download/` | 添付ファイルのダウンロード | 社員 |
| GET / POST / PATCH / DELETE | `/approval/delegations/` | 代理承認の設定（委任）。自分の分のみ。人事以上は `?scope=all` で全件、他の社員の分も登録可。DELETE = 解除 | 社員 |
| POST | `/approval/delegations/{id}/restore/` | 解除した委任を元に戻す | 委任元本人または人事以上 |
| GET | `/approval/delegations/acting/` | 自分がいま代理している委任 | 社員 |
| GET | `/approval/delegations/candidates/` | 代理人に選べる社員の候補 | 社員 |

**PATCH `/approval/requests/{id}/decide/`**

リクエスト
```json
{ "decision": "approved", "comment": "内容を確認しました" }
```
- `decision` は `approved`（既定）か `rejected`。
- 未決のステップのうち、自分（または代理している承認者）が承認者で順番が最も早いものを処理します。
- 却下 → 申請全体が `rejected`。承認 → 次のステップがあれば次の承認者に通知、無ければ申請全体が `approved`。
- 代理で処理した場合は `decided_by` に代理人が入り、本来の承認者に通知が届きます。**自分の申請を代理で承認・却下することはできません**（403）。

---

### 2.12 チャット API（`/api/v1/chat/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/chat/rooms/` | チャットルーム。自分が参加しているルームだけ見える。作成時に `member_ids`（User の ID 配列）でメンバーを追加 | 認証済み |
| POST | `/chat/rooms/direct/` | 2 人のダイレクトメッセージ用ルームを取得（無ければ作成）。`{"user_id": "..."}` | 認証済み |
| POST | `/chat/rooms/{id}/add-member/` , `/remove-member/` | メンバーの追加 / 削除。`{"user_id": "..."}` | 認証済み |
| CRUD | `/chat/messages/` | メッセージ。`?room=<ルームID>`。添付は multipart の `files`（複数可・合計 10MB まで） | 認証済み |
| POST | `/chat/messages/{id}/read/` | 1 件を既読にする | 認証済み |
| POST | `/chat/messages/read-all/` | ルーム内をすべて既読に。`{"room_id": "..."}` | 認証済み |

> リアルタイム通信（WebSocket）は使っておらず、画面が数秒おきに一覧を取り直す方式（ポーリング）です。そのためチャットの GET は AccessLog の記録対象から外しています。

### 2.13 評価（360 度評価）API（`/api/v1/evaluation/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/evaluation/periods/` | 評価期間 | 参照 = 認証済み / 登録・更新・削除 = 人事以上 |
| CRUD | `/evaluation/questions/` | 評価設問 | 同上 |
| CRUD | `/evaluation/evaluations/` | 評価。管理職以上は全件、それ以外は「自分が評価者」または「自分が被評価者」のもの。作成時の評価者は自分 | 社員 |
| POST | `/evaluation/evaluations/{id}/submit/` | 評価を提出 | 評価者本人 |
| GET | `/evaluation/evaluations/summary/` | 提出済みの評価から、被評価者ごとの平均スコアを集計。`?period=<ID>&subject=<社員ID>` | 社員（View 内に追加の権限判定はない） |

### 2.14 研修（ラーニング）API（`/api/v1/learning/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/learning/courses/` | 研修コース（添付ファイルは multipart） | 参照 = 社員 / 登録・更新・削除 = 人事以上 |
| DELETE | `/learning/courses/{id}/attachments/{att_id}/` | コース添付の削除 | 人事以上 |
| POST | `/learning/courses/{id}/enroll/` | 自分を受講登録 | 人事以上（POST のため。下の注記参照） |
| GET | `/learning/courses/{id}/quiz/` | コースのテストを取得 | 社員 |
| POST | `/learning/courses/{id}/quiz/create/` | コースにテストを作成 | 人事以上 |
| CRUD | `/learning/enrollments/` | 受講登録。人事以上は全件、それ以外は自分の分。作成時は自分として登録 | 社員 |
| PATCH | `/learning/enrollments/{id}/progress/` | 進捗率の更新。`{"progress_pct": 50}` | 社員 |
| CRUD | `/learning/quizzes/` | テスト | 参照 = 社員 / 登録・更新・削除 = 人事以上 |
| POST / PUT / DELETE | `/learning/quizzes/{id}/questions/` , `/questions/{q_id}/` | 設問の追加 / 更新 / 削除 | 人事以上 |
| POST | `/learning/quizzes/{id}/start/` | 受験を開始（QuizAttempt を作成） | 人事以上（POST のため。下の注記参照） |
| POST | `/learning/quizzes/{id}/submit/{attempt_id}/` | 回答を提出して採点。`{"answers": [...]}` | 同上 |
| GET | `/learning/quizzes/{id}/my-attempts/` | 自分の受験履歴 | 社員 |

> **注記（コードの不整合の可能性）**: `LearningCourseViewSet` と `QuizViewSet` の `get_permissions()` は「HTTP メソッドが POST / PUT / PATCH / DELETE なら人事以上」と判定しています。そのため、一般社員向けのはずの `enroll`・`start`・`submit`（いずれも POST）も、コード上は人事以上しか通らない形になっています。実際の動作は要確認です。一般社員の受講登録は `POST /learning/enrollments/` で行えます。

### 2.15 採用 API（`/api/v1/recruitment/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/recruitment/jobs/` | 求人 | 参照 = 認証済み / 登録・更新・削除 = 人事以上 |
| CRUD | `/recruitment/candidates/` | 応募者。`?job=<求人ID>&status=<状態>` | 人事以上 |
| CRUD | `/recruitment/interviews/` | 面接。`?candidate=<応募者ID>` | 人事以上 |

応募者の `status`: `new` → `screening` → `interview1` → `interview2` → `final` → `offer` → `hired`、または `rejected` / `withdrawn`。

### 2.16 資産管理 API（`/api/v1/assets/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/assets/categories/` | 資産カテゴリ | 社員 |
| GET | `/assets/items/` , `/{id}/` | 資産台帳。`?status=<状態>&category=<カテゴリID>` | 社員 |
| POST / PUT / PATCH / DELETE | `/assets/items/...` | 資産の登録・更新・削除 | 人事以上 |
| POST | `/assets/items/{id}/assign/` | 貸出。`{"employee_id": "...", "note": "..."}`。履歴（AssetHistory）を残す | 人事以上 |
| POST | `/assets/items/{id}/return/` | 返却。`{"note": "..."}` | 人事以上 |
| GET | `/assets/items/template-csv/` | 一括登録用 CSV テンプレート | 社員（`@action` には人事以上の指定があるが、`get_permissions()` が優先され GET は社員で通る） |
| POST | `/assets/items/import-csv/` | 資産を CSV で一括登録・更新（5.3） | 人事以上 |

### 2.17 TODO・日報 API（`/api/v1/todo/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/todo/items/` | TODO（自分の分のみ） | 社員 |
| PATCH | `/todo/items/{id}/move/` | 状態の変更（カンバンの列移動）。`{"status": "in_progress"}` | 社員 |
| CRUD | `/todo/daily-reports/` | 日報（自分の分のみ）。`?date=2026-12-18` | 社員 |
| PATCH | `/todo/daily-reports/{id}/submit/` | 日報を提出 | 社員 |

TODO の `status`: `not_started`（未着手）/ `in_progress`（作業中）/ `done`（実施済み）。

### 2.18 イントラ（社内記事）API（`/api/v1/intra/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/intra/articles/` | 記事。`?q=キーワード&category=<カテゴリ>`。一般は「公開中」＋自分の記事、管理職以上は下書き以外の全記事＋自分の記事。詳細を開くと既読を自動登録 | 認証済み |
| GET | `/intra/articles/recent/` | 最新記事（ダッシュボード用） | 認証済み |
| PATCH | `/intra/articles/{id}/submit/` | 公開申請（下書き → 承認待ち） | 著者本人 |
| PATCH | `/intra/articles/{id}/approve/` | 承認（公開） | 管理職以上 |
| PATCH | `/intra/articles/{id}/reject/` | 却下。`{"reject_reason": "..."}` | 管理職以上 |
| PATCH | `/intra/articles/{id}/pin/` | ピン留めの切り替え | 管理職以上 |
| GET | `/intra/articles/{id}/readers/` | 既読者の一覧 | 著者本人または管理職以上 |
| POST | `/intra/articles/{id}/comments/` | コメントの投稿 | 認証済み |
| DELETE | `/intra/articles/{id}/comments/{comment_id}/` | コメントの削除 | 投稿者本人または管理職以上 |
| POST | `/intra/upload/` | エディタ用の画像アップロード（multipart: `image`、10MB まで、jpg / jpeg / png / gif / webp / svg）。`{"url": "/media/intra/xxxx.jpg"}` を返す | 認証済み |

記事の `status`: `draft`（下書き）/ `pending`（承認待ち）/ `approved`（公開中）/ `rejected`（却下）。`format`: `text` / `markdown` / `html`。

### 2.19 ドキュメント API（`/api/v1/documents/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/documents/categories/` | 文書カテゴリ | 参照 = 社員 / 登録・更新・削除 = 人事以上 |
| GET | `/documents/` , `/{id}/` | 文書一覧・詳細（下記の公開範囲で絞り込み） | 社員 |
| POST / DELETE | `/documents/` , `/{id}/` | 文書の登録 / 削除 | 人事以上 |
| PUT / PATCH | `/documents/{id}/` | 文書の更新 | 社員（`get_permissions` 上。見える文書のみ） |
| POST | `/documents/{id}/upload/` | ファイル（新しい版）のアップロード。50MB まで | 人事以上 |
| GET | `/documents/{id}/download/` | ファイルのダウンロード | 社員 |

公開範囲（`visibility`）: `all`（全社員）/ `hr_only`（人事のみ）/ `personal`（対象社員本人）/ `role_manager`（管理職以上）/ `project`（そのプロジェクトに作業時間の記録がある社員）。人事以上はすべて見えます。

### 2.20 ストレスチェック API（`/api/v1/stress-check/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/stress-check/periods/` | 実施期間。人事以外には公開済みのものだけ見える | 参照 = 社員 / 登録・更新・削除 = 人事以上 |
| POST | `/stress-check/periods/{id}/publish/` | 公開して全社員に通知 | 人事以上 |
| GET | `/stress-check/periods/{id}/group-analysis/` | 集団分析（回答数・高ストレス者数と率・平均点・部署別集計） | 人事以上 |
| GET | `/stress-check/periods/template-csv/` | 質問項目（57 問）の CSV | 人事以上 |
| GET | `/stress-check/responses/` , `/{id}/` | 回答。人事以上は全員分、それ以外は自分の分。`?period_id=` | 社員 |
| POST | `/stress-check/responses/start/` | 回答を開始（レコードを作成。既にあればそれを返す）。`{"period_id": "..."}` | 社員 |
| PATCH | `/stress-check/responses/{id}/save/` | 途中保存。`{"answers": {"1": 3, "2": 2}}` | 社員（本人） |
| POST | `/stress-check/responses/{id}/submit/` | 提出して採点（6.10） | 社員（本人） |

### 2.21 オンボーディング API（`/api/v1/onboarding/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/onboarding/templates/` | 入社手続きテンプレート | 人事以上 |
| POST | `/onboarding/templates/{id}/add-task/` | テンプレートにタスクを追加 | 人事以上 |
| DELETE | `/onboarding/templates/{id}/tasks/{task_id}/` | タスクを削除 | 人事以上 |
| CRUD | `/onboarding/assignments/` | 社員への割り当て。人事以外は自分の分のみ | 参照・更新 = 社員 / 作成・削除 = 人事以上 |
| POST | `/onboarding/assignments/assign/` | テンプレートを社員に割り当て。`{"template_id": "...", "employee_id": "..."}` | 管理職以上（View 内で `is_manager` を判定。`@action` の人事以上の指定は `get_permissions()` が優先されるため効いていない） |
| PATCH | `/onboarding/task-items/{id}/complete/` , `/uncomplete/` | タスクを完了 / 未完了に戻す | 社員 |

### 2.22 AI 補助 API（`/api/v1/ai/`）

すべて POST。応答は下書きや回答を返すだけで、DB には保存しません。使用モデルと API キーの扱いは 6.6 を参照。

| パス | リクエスト | 概要 | 権限 |
|---|---|---|---|
| `/ai/draft-daily-report/` | `{"bullet_points": "..."}` | 箇条書きから日報の文章を作成。`{"draft": "..."}` を返す | 社員 |
| `/ai/draft-mbo-report/` | `{"goal": "...", "actions": "..."}` | MBO 月報の下書き | 社員 |
| `/ai/draft-mbo-goal/` | `{"role": "...", "focus_area": "..."}` | MBO 目標の案 | 社員 |
| `/ai/draft-next-month-issue/` | `{"result": "...", "goal": "..."}` | 月報の「来月の課題」の下書き | 社員 |
| `/ai/draft-intra-article/` | `{"title": "...", "summary": "..."}` | イントラ記事の下書き | 社員 |
| `/ai/draft-job-posting/` | `{"job_title": "...", "department": "...", "focus": "..."}` | 求人票の下書き | 人事以上 |
| `/ai/analyze-receipt/` | `{"image_base64": "...", "media_type": "image/jpeg"}` | 領収書画像から金額・日付・内容を抽出（旧方式。新しい画面は `/expense/receipt-read/` を使用） | 社員 |
| `/ai/hr-query/` | `{"question": "..."}` | 人事向けの自然言語での質問。AI がツール（社員一覧・勤怠集計・有給残）を呼んで社内データから回答 | 人事以上 |

API キーが無い場合は `503`（`{"error": "AI機能が設定されていません（APIキーが未設定）"}`）。

### 2.23 カレンダー API（`/api/v1/calendar/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/calendar/holidays/` | 祝日。`?year=&month=` | 認証済み |
| GET | `/calendar/events/` | 予定（ローカル＋連携先）。`?year=&month=` | 認証済み |
| POST | `/calendar/events/create/` | 予定の作成。`{"title", "date", "provider": "ms" / "google" / "local", "start_time", "end_time"}` | 認証済み |
| POST | `/calendar/events/update_event/` | 予定の更新。`{"event_id", "provider", "title", "start", "end"}` | 認証済み |
| POST | `/calendar/events/delete_event/` | 予定の削除。`{"event_id", "provider"}` | 認証済み |
| GET | `/calendar/events/export/` | 予定のエクスポート。`?format=csv` または `ics`、`&year=&month=` | 認証済み |
| GET | `/calendar/tokens/` | 連携済みのプロバイダー一覧（`{"providers": [...]}`） | 認証済み |
| GET | `/calendar/oauth/ms/start/` , `/oauth/ms/callback/` | Microsoft カレンダー連携（OAuth = 外部サービスに権限を委ねる仕組み）の開始 / 戻り先 | 認証済み |
| GET | `/calendar/oauth/google/start/` , `/oauth/google/callback/` | Google カレンダー連携の開始 / 戻り先 | 認証済み |
| POST | `/calendar/oauth/revoke/` | 連携の解除。`{"provider": "ms" または "google"}` | 認証済み |

> 外部連携には `MICROSOFT_CLIENT_ID` / `GOOGLE_CLIENT_ID` などの設定（環境変数）が必要です。未設定のときの動作は未確認です。

### 2.24 コンプライアンス API（`/api/v1/compliance/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| CRUD | `/compliance/checklists/` | チェックリストの章（詳細は項目と自分の進捗を含む） | 認証済み |
| GET | `/compliance/checklists/summary/` | 自分の進捗サマリー | 認証済み |
| POST | `/compliance/checklists/update_item_progress/` | 項目の完了状況を更新。`{"item_id": "...", "is_completed": true, "notes": "..."}` | 認証済み |

### 2.25 分析 API（`/api/v1/analytics/`）

すべて GET・人事以上。テーブルは持たず、他アプリのデータを集計して返します。

| パス | 概要 |
|---|---|
| `/analytics/attendance-trend/` | 勤怠の推移 |
| `/analytics/leave-usage/` | 有給の取得状況。`?year=` |
| `/analytics/headcount/` | 人員構成 |
| `/analytics/expense-summary/` | 経費の集計 |
| `/analytics/overtime-ranking/` | 残業時間のランキング |

### 2.26 経営管理 API（`/api/v1/finance/`）

| メソッド | パス | 概要 | 権限 |
|---|---|---|---|
| GET | `/finance/entries/` , `/{id}/` | 取引。一覧は `?fiscal_year=2026`（既定 = 今年度）で会計年度に絞り込み、`&category=` も可。ページ分割なし | 管理職以上 |
| POST / PUT / PATCH / DELETE | `/finance/entries/...` | 取引の登録・更新・削除 | 経理以上 |
| GET | `/finance/balances/` , `/{id}/` | 月末残高（全件。ページ分割なし） | 管理職以上 |
| POST / PUT / PATCH / DELETE | `/finance/balances/...` | 残高の登録・更新・削除 | 経理以上 |
| GET | `/finance/reports/pl/` | 損益計算書（PL） | 管理職以上 |
| GET | `/finance/reports/bs/` | 貸借対照表（BS） | 管理職以上 |

レポートのクエリパラメータ:

| パラメータ | 既定 | 説明 |
|---|---|---|
| `fiscal_year` | 今年度 | 会計年度（4 月始まり。1900〜2999） |
| `unit` | `month` | `month` = 指定年度の 12 か月 / `year` = 指定年度までの直近 N 年度 |
| `years` | 5 | `unit=year` のときの年度数（1〜10） |
| `export` | — | `csv` を指定すると CSV でダウンロード（DRF が `?format=` を特別扱いするため `export` を使う） |

**GET `/finance/reports/pl/?fiscal_year=2026&unit=month`** — レスポンス（抜粋）
```json
{
  "report": "pl",
  "fiscal_year": 2026,
  "unit": "month",
  "periods": [
    { "key": "2026-04", "label": "2026/4", "is_future": false },
    { "key": "2026-05", "label": "2026/5", "is_future": false }
  ],
  "rows": [
    { "key": "sales", "label": "売上高", "kind": "section", "values": [5000000, 5200000], "auto": false },
    { "key": "sales:受託開発", "label": "受託開発", "kind": "detail", "values": [5000000, 5200000], "auto": false },
    { "key": "sga:給与手当", "label": "給与手当", "kind": "detail", "values": [2400000, 2400000], "auto": true },
    { "key": "operating_profit", "label": "営業利益", "kind": "profit", "values": [900000, 1000000], "auto": false }
  ]
}
```
- `values` の並びは `periods` と同じです。
- `kind`: `heading`（見出し）/ `section`（区分の小計）/ `detail`（科目の内訳）/ `profit`（利益）/ `total`（合計）/ `derived`（差額で算出）。
- `auto: true` は、経費・給与・資産台帳から自動集計した科目です（画面で「自動」バッジを付ける）。

### 2.27 システムログ API（`/api/v1/system-logs/`）— `apps/common`

すべて**管理者（admin）専用**・読み取り中心です。

| メソッド | パス | 概要 |
|---|---|---|
| GET | `/system-logs/login-logs/` , `/{id}/` | ログイン履歴。`?event=login` / `failed` / `logout` / `locked` / `unlock` |
| GET | `/system-logs/access-logs/` , `/{id}/` | API 操作ログ。`?method=POST&resource=attendance&result=error`（または `ok`） |
| GET | `/system-logs/audit-logs/` , `/{id}/` | データ変更履歴。`?action=create` / `update` / `delete` / `restore`、`&model_name=&app_label=` |
| GET | `/system-logs/{login-logs,access-logs,audit-logs}/export/` | 同じ絞り込み条件で CSV / XLSX をダウンロード。`?file_type=csv`（既定）または `xlsx`。最大 50,000 行 |
| GET | `/system-logs/users/` | 社員別の利用状況（最終ログイン・ログイン回数・操作数など）。`?file_type=csv` または `xlsx` でダウンロード |
| GET | `/system-logs/summary/` | グラフ用の集計（KPI・日別・時間帯別・機能別・社員別・変更の内訳） |
| GET | `/system-logs/locked-accounts/` | 現在ロック中のアカウント一覧 |
| POST | `/system-logs/locked-accounts/` | ロックを解除する。`{"email": "..."}` |

一覧系の共通クエリ: `?date_from=2026-12-01&date_to=2026-12-31`（日本時間の日付）、`?user=<ユーザーID>`、`?q=キーワード`（部分一致）。
集計系（`users` / `summary`）で期間を省略すると直近 30 日が対象です。

**GET `/system-logs/locked-accounts/`** — レスポンス
```json
{
  "max_failures": 10,
  "lock_minutes": 30,
  "accounts": [
    { "email": "user@example.com", "locked_until": "2026-12-18T10:45:00+09:00", "remaining_minutes": 12 }
  ]
}
```
解除すると LoginLog に `unlock`（補足欄に解除した管理者）が記録され、失敗回数が 0 から数え直しになります。ロックされていないアドレスを指定すると `400`。

---

## 3. 画面詳細設計

フロントエンドは Next.js（App Router = フォルダ構成がそのまま URL になる仕組み）です。ログイン後の画面は `frontend/src/app/(main)/` の下にあり、フォルダ名が URL になります（例: `finance/page.tsx` → `/finance`）。
ここでは主要な画面だけを説明します。全画面の一覧は `design.md` を参照してください。

### 3.0 画面共通の仕組み

| 仕組み | 実装 | 内容 |
|---|---|---|
| API 呼び出し | `frontend/src/lib/api.ts` | axios（HTTP 通信ライブラリ）の共通インスタンス。トークンの付与と、401 のときの自動更新を行う（4.2） |
| ログイン状態 | `lib/auth.ts`・`lib/store.ts`・`(main)/layout.tsx` | トークンは `localStorage` に保存。レイアウトが `GET /auth/me/` でユーザー情報（`role` など）を取得してメニューを出し分ける |
| 簡易ヘルプ | `components/ui/HelpTooltipLayer.tsx` | 下記 |

**簡易ヘルプ（ツールチップ）**: ボタンやタブなどの要素に `data-help` 属性で説明文を書くだけで、カーソルを乗せたとき（またはキーボードでフォーカスしたとき）に説明が表示されます。

```tsx
<button data-help="今月の勤怠をExcelで出力します">エクスポート</button>
```

- `HelpTooltipLayer` は `app/providers.tsx` に 1 回だけ置かれ、ページ全体（document）でマウス・フォーカスのイベントを監視します（イベント委譲 = 要素ごとではなく親でまとめて受ける方式）。各画面でコンポーネントを包む必要はありません。
- 表示まで 0.4 秒待つ（通過しただけでは出さない）／上に余白があれば上、無ければ下に表示／最大幅 320px／Esc キーで閉じる／`aria-describedby` を付けて読み上げソフトにも伝える。
- 既存の画面では主なボタン・タブ・リンクに `data-help` を付けています（300 か所以上）。新しく追加する要素にも同じように付けると、操作説明が統一されます。

> **注意**: 画面側のメニューやタブの出し分けは `user.role`（代表ロール 1 つ）で判定している箇所があります。API 側は `roles`（複数）で判定するため、複数ロールを持つユーザーでは画面の表示と API の権限がずれる可能性があります。

---

### 3.1 ダッシュボード

**URL**: `/`（`(main)/page.tsx`）

| セクション | 内容 | 使う API |
|---|---|---|
| 打刻 | 出勤・退勤ボタンと今日の状態 | `POST /attendance/clock-in/`・`/clock-out/`、`GET /attendance/?year_month=` |
| サマリーカード | 今月の労働時間 / 出勤日数 / 未読通知 / MBO | `GET /attendance/summary/`、`GET /notifications/` |
| カレンダー | 祝日・予定（顧客ロールには非表示） | `/calendar/*`（`components/CalendarPanel.tsx`） |
| 自分のプロジェクトタスク | 未着手のタスク | `GET /attendance/project-tasks/?status=todo` |
| TODO リスト | 自分の TODO | `GET /todo/items/` |
| 最新記事 | イントラの新着 | `GET /intra/articles/recent/` |
| 最新通知 | 通知の新着 | `GET /notifications/` |

---

### 3.2 出退勤管理（打刻）

**URL**: `/attendance`（`attendance/page.tsx`）。タブで機能を切り替えます。

| タブ | 表示条件 | 内容 |
|---|---|---|
| 打刻 | 全員 | 出勤・退勤の打刻、月ごとの勤怠一覧、行ごとの編集（時刻・休憩・備考・プロジェクト別作業時間）、月締めの状態表示と「締め申請」「取り下げ」 |
| エクスポート | 全員 | 勤怠を CSV / PDF / XLSX（OC 作業表）でダウンロード |
| アップロード | 全員 | XLSX（OC 作業表）または CSV から勤怠をまとめて登録。作業表は確認画面（`WorksheetConfirm`）を挟む（5.2） |
| プロジェクト | 全員 | プロジェクト（件番・名称・管理者）の一覧・追加・編集・削除 |
| ガントチャート | 全員 | プロジェクトごとのタスクと日程。CSV でのタスク一括登録 |
| 36協定状況 | 管理職以上 | 社員ごとの月間・年間残業、深夜・休日労働、勤務間インターバル不足の一覧と CSV 出力 |
| 締め承認 | 管理職以上、または部下から申請が届いている上司 | 締め申請の承認・差戻し（件数をタブに表示） |

**打刻の状態遷移**（1 日 1 レコード。`AttendanceRecord.status`）

```plantuml
@startuml
[*] --> 未出勤
未出勤 --> draft : 出勤打刻\n(clock-in)
draft --> confirmed : 退勤打刻\n(clock-out)
draft --> modified : 編集（PATCH）\n修正申請の承認
confirmed --> modified : 編集（PATCH）\n修正申請の承認
modified --> modified : 再編集
@enduml
```

- 休憩の開始・終了を打刻する機能はありません。休憩は退勤時（または編集時）に「分」で入力します（既定 60 分）。
- プロジェクトは打刻時には選びません。勤怠の編集で、その日の作業時間をプロジェクト別に配分します。
- 祝日は `GET /calendar/holidays/` で取得して一覧に色を付けます。

**月締めの状態遷移**（`MonthlyClosing.status`）

```plantuml
@startuml
[*] --> draft : レコードなし = 未提出
draft --> submitted : 締め申請（本人）
submitted --> draft : 取り下げ（本人）
submitted --> approved : 承認（上司）
submitted --> rejected : 差戻し（上司・コメント必須）
rejected --> submitted : 修正して再申請
approved --> rejected : 承認取消（人事以上）
@enduml
```

申請中（submitted）と承認済（approved）の月は勤怠がロックされ、打刻・編集・取込・修正申請ができません。承認済になるとその月の給与計算ができます。

---

### 3.3 打刻修正申請

**専用の画面はありません（未実装）。** API（`/attendance/modification-requests/`）は実装されていますが、フロントエンドから呼んでいる箇所は無く、現在の画面では出退勤管理の「打刻」タブで本人が勤怠を直接編集（`PATCH /attendance/{id}/`）します。
打刻した元の時刻は `stamped_clock_in` / `stamped_clock_out` に残るため、編集後も原本と見比べられます。

> 修正申請の通知に入っているリンク先（`/attendance/modification`、`/attendance/calendar`）に対応するページも存在しません。

---

### 3.4 MBO（目標管理）

**URL**: `/mbo`（1 画面にまとまっています。`/mbo/goals/new` のような個別ページはありません）

| 操作 | 内容 |
|---|---|
| 年度・期の切り替え | 年度と上期 / 下期を選ぶと、その期の目標一覧を表示 |
| 目標の追加（モーダル） | タイトル（最大 200 文字）・達成水準・ウェイト（%）を入力。合計が 100 を超える登録はエラー |
| 目標の提出 | ウェイト合計がちょうど 100 のときだけ提出できる |
| 承認（管理職以上） | 提出された目標の承認。上司評価（`manager_score`）は登録済みなら表示される（評価 API `evaluate` を呼ぶ入力欄は画面に無い） |
| 月間報告 | 承認済の目標に対して、月ごとに「行動内容」「結果」「来月の課題」を入力して申請。上司がコメント |
| AI 補助 | 「日報から下書き」（`POST /mbo/report-draft/`）、「来月の課題の下書き」（`POST /ai/draft-next-month-issue/`）、「AI 提案」（`POST /mbo/reports/{id}/ai-suggest/`） |

AI の下書きは入力欄に入るだけで、保存・申請は本人が内容を確認してから行います。

---

### 3.5 給与明細・給与管理

**URL**: `/salary`（本人の明細）、`/salary/manage`（経理・人事向けの管理）

`/salary` — 明細一覧（年月ごと）。行を開くと明細の内訳を表示し、XLSX / PDF でダウンロードできます。経理以上には CSV 一括登録の欄も表示されます。

明細の主な項目（`Payslip` のカラムに対応。XLSX / PDF の明細書も同じ区分）:

| 区分 | 項目 |
|---|---|
| 支給 | 基本給、各種手当（技術・出向・住宅・通勤・家族・資格・役職・特別・皆勤・精勤）、残業手当、時間外手当（深夜・休日）、**支給合計** |
| 控除 | 健康保険、厚生年金、雇用保険、介護保険、財形貯蓄、社宅費、組合費、共済会費、持株会、その他控除、所得税、住民税、**控除合計** |
| 差引 | **差引支給額**（支給合計 − 控除合計） |
| 勤怠 | 出勤日数、欠勤日数、有給日数 |

`/salary/manage` — 対象年月を選んで次を行います。

1. 勤怠の締め状況を確認（`GET /attendance/closings/overview/`）。未承認の社員が分かる。必要なら承認取消（`reopen`）。
2. 「給与計算」を実行（`POST /salary/payslips/calculate/`）。承認済の社員だけ計算され、スキップされた社員が一覧表示される。
3. 必要に応じて CSV で明細を一括登録・更新（`POST /salary/payslips/import-csv/`）。

> 明細を 1 件ずつ手修正する API（`PATCH /salary/payslips/{id}/update/`）は実装されていますが、現在の画面からは呼ばれていません。

---

### 3.6 経営管理（PL・BS）

**URL**: `/finance`（閲覧 = 管理職以上、入力 = 経理以上）

画面上部で **会計年度** と **表示単位（月次 / 年次）** を選びます。

| タブ | 内容 |
|---|---|
| 概要・推移 | 売上・利益・資産などの主な数字と推移グラフ（`TrendChart`）。未来の月はグラフから除く |
| PL（損益計算書） | 期間ごとの売上・費用・利益の表（`ReportTable`）。自動集計の科目には「自動」バッジ。CSV 出力 |
| BS（貸借対照表） | 期末時点の資産・負債・純資産の表。CSV 出力 |
| 取引入力 | 売上・費用（`FinanceEntry`）の登録・編集・削除（`EntryPanel`） |
| 残高入力 | 月末残高（`BalanceItem`）の登録・編集・削除（`BalancePanel`） |

集計のルール（どこから何を自動集計するか、利益の計算式）は 6.7 を参照。

---

### 3.7 電子稟議

**URL**: `/approval`

| 部品 | 内容 |
|---|---|
| 申請一覧 | 自分の申請（管理職以上は全件）。状態: 下書き / 審査中 / 承認済 / 却下 / 取り下げ |
| 新規稟議起案（モーダル） | タイトル・区分・金額・内容を入力。承認ルート（上司 → 部門長 → 財務）は `build-default-steps` で自動設定される。添付ファイルを追加して申請 |
| 自分の承認待ち（`PendingForMePanel`） | いま自分の番になっている申請。承認 / 却下とコメント。代理で処理する場合はその旨を表示 |
| 代理承認の設定（`DelegationPanel`） | 不在のあいだ承認を任せる相手と期間を登録・解除 |

---

### 3.8 プロジェクト管理

**URL**: `/project`

| タブ | 内容 |
|---|---|
| タスク・ガントチャート | プロジェクトを選び、タスクの追加・編集・削除、進捗率・担当者・日程の管理。CSV でのタスク一括登録、プロジェクト一括登録 |
| 原価（`CostPanel`） | 期間（from / to の年月）を指定して、プロジェクトごとの作業時間・人件費・予算・受注額を表示。予算超過を警告。経理以上は社員別の内訳と時間単価の編集（`RateEditor`）ができる |

金額が見えるのは管理職以上です。一般社員は自分が管理者になっているプロジェクトの作業時間だけが見えます（2.4）。

---

### 3.9 システムログ

**URL**: `/system-logs`（管理者のみ）

タブ: 概要（KPI とグラフ）/ 社員別 / ログイン履歴 / 操作ログ / データ変更履歴。期間（今日・直近 7 日・30 日・90 日など）で絞り込み、各一覧を CSV / XLSX でダウンロードできます。ロック中のアカウントの確認と解除もこの画面で行います。

---

## 4. 認証フロー

認証は Django 標準のユーザー管理（メールアドレス＋パスワード）と、SimpleJWT（JWT を発行・検証する DRF 用ライブラリ）で行います。
JWT（JSON Web Token）= サーバーが署名した「ログイン済みの証明書」で、API を呼ぶたびにヘッダーに付けて送ります。

| 設定（`settings.py` の `SIMPLE_JWT`） | 値 | 意味 |
|---|---|---|
| `ACCESS_TOKEN_LIFETIME` | 1 時間 | アクセストークン（API 呼び出し用）の有効期間 |
| `REFRESH_TOKEN_LIFETIME` | 30 日 | リフレッシュトークン（アクセストークンの再発行用）の有効期間 |
| `ROTATE_REFRESH_TOKENS` | True | 更新のたびにリフレッシュトークンも新しくする |
| `BLACKLIST_AFTER_ROTATION` | True | 古いリフレッシュトークンは使えなくする（ブラックリスト = 無効化リスト） |

### 4.1 ログインフロー

実装: `apps/accounts/views.py`（`LoginView`）、`apps/common/lockout.py`、`frontend/src/app/login/LoginForm.tsx`、`frontend/src/lib/auth.ts`

```plantuml
@startuml
actor ユーザー as user
participant "Next.js\nログイン画面" as fe
participant "Django\nLoginView" as be
participant "lockout.py\n(ロック判定)" as lock
database "LoginLog" as log

user -> fe : メール・パスワード入力\n利用規約に同意（チェック）
fe -> fe : 同意が無ければ送信しない
fe -> be : POST /api/v1/auth/login/\n{ email, password }
be -> lock : locked_until(email)
lock -> log : 直近の失敗を数える

alt ロック中
  be -> log : event=locked を記録
  be --> fe : 429 { code: "account_locked", detail, locked_until }
  fe --> user : 「約N分後にもう一度…」を表示
else ロックされていない
  be -> be : メール・パスワードを照合\n（SimpleJWT）
  alt 認証成功
    be -> log : event=login を記録
    be --> fe : 200 { access, refresh, user }
    fe -> fe : localStorage に\naccess_token / refresh_token を保存
    fe --> user : ダッシュボード（/）へ移動
  else 認証失敗
    be -> log : event=failed を記録
    be -> lock : locked_until(email)
    alt 今回の失敗で規定回数に達した
      be --> fe : 429 { code: "account_locked", ... }
    else まだ達していない
      be --> fe : 401 { detail }
    end
    fe --> user : エラーメッセージを表示
  end
end
@enduml
```

- **利用規約への同意**: ログイン画面に利用規約の本文と同意チェックボックスがあり、チェックしないとログイン要求を送りません。同意したかどうかはサーバーには保存していません（画面側だけの確認）。
- すでに `access_token` を持っている状態でログイン画面を開くと、ダッシュボードへ移動します。
- ログイン後、`(main)/layout.tsx` が `GET /auth/me/` でユーザー情報を取り直します。

### 4.2 API 認証フロー（リクエストごと）

実装: `frontend/src/lib/api.ts`（axios のインターセプター = 送受信の前後に共通処理を挟む仕組み）

```plantuml
@startuml
participant "フロントエンド\n(lib/api.ts)" as fe
participant "Django REST Framework\nJWTAuthentication" as be

fe -> be : APIリクエスト\nAuthorization: Bearer <access_token>
be -> be : 署名と有効期限を検証\n（SECRET_KEY で署名。外部サービスへの問い合わせなし）
alt 有効なトークン
  be --> fe : APIレスポンス
else 無効・期限切れ
  be --> fe : 401 Unauthorized
  alt refresh_token を持っている
    fe -> be : POST /api/v1/auth/refresh/ { refresh }
    alt 更新成功
      be --> fe : { access, refresh }（リフレッシュトークンも新しくなる）
      fe -> fe : localStorage を更新
      fe -> be : 元のリクエストを再送
      be --> fe : APIレスポンス
    else 更新失敗（リフレッシュトークンも期限切れ・無効）
      fe -> fe : localStorage を消去して /login へ
    end
  else 持っていない
    fe -> fe : localStorage を消去して /login へ
  end
end
@enduml
```

> フロントは **401 を「ログイン切れ」として扱う**ため、ログイン切れ以外の理由で 401 を返すと利用者がログアウトさせられます。アカウントロック（429）や AI 機能のエラー（400 番台・500 番台）が 401 を使わないのはこのためです。

**ログアウト**: `POST /auth/logout/` に `refresh_token` を送ってブラックリストに登録し（LoginLog に `logout` を記録）、成否にかかわらず `localStorage` を消去して `/login` へ移動します。

### 4.3 アカウントロック

パスワードの総当たり（ブルートフォース攻撃）への対策です。実装は `apps/common/lockout.py`、数値は `settings.py` の `LOGIN_LOCK_*`（環境変数で変更可）。

| 設定 | 既定値 | 意味 |
|---|---|---|
| `LOGIN_LOCK_MAX_FAILURES` | 10 | この回数だけ連続で失敗するとロック |
| `LOGIN_LOCK_WINDOW_MINUTES` | 15 | 「連続」とみなす時間幅（分） |
| `LOGIN_LOCK_MINUTES` | 30 | ロックする時間（分） |

つまり既定では **15 分以内に 10 回連続で失敗 → 最後の失敗から 30 分間ロック** です。判定の詳細は 6.9 を参照。

- ロック中は正しいパスワードでもログインできません（パスワードを確かめる前に断ります）。
- 時間が経てば自動で解除されます。急ぐ場合は管理者がシステムログ画面から解除できます（`POST /system-logs/locked-accounts/`）。
- 存在しないメールアドレスでも同じようにロックします（登録済みかどうかを外部から推測させないため）。

### 4.4 パスワードの規則

`AUTH_PASSWORD_VALIDATORS`: 12 文字以上、ユーザー情報（メールアドレスなど）と似すぎていない、よくあるパスワードでない、数字だけでない。
パスワード変更 API（`/auth/password/change/`）のシリアライザーも 12 文字以上を要求します。
社員を新規登録すると仮パスワードが自動生成され、登録した人事担当者に応答で渡されます（メール送信はしません）。

### 4.5 未実装（構想）

| 項目 | 現状 |
|---|---|
| MFA（TOTP による 2 段階認証） | 未実装。関連するエンドポイント・画面はない |
| AWS Cognito 連携 | 未実装。`User.cognito_sub` カラムだけが残っている |
| パスワードリセット（メール送信） | 未実装。忘れた場合は管理者が Django 管理サイトなどで再設定する |
| トークンの HttpOnly Cookie 保存 | 未実装。トークンは `localStorage` に保存している（XSS = 悪意あるスクリプトの混入に弱いため、本番運用時は要検討） |
| 利用規約の同意履歴の保存 | 未実装（画面側のチェックのみ） |

---

## 5. ファイル操作フロー

### 5.1 ファイルの保存方法

アップロードされたファイルは、Django の `FileField` / `ImageField` を使って**サーバーのローカルディスク**（`MEDIA_ROOT = backend/media/`）に保存します。DB にはファイルのパスだけが入ります。

| 機能 | モデル.フィールド | 保存先（`media/` の下） | 上限など |
|---|---|---|---|
| 社員アバター | `Employee.avatar` | `avatars/` | — |
| 経費の領収書 | `ExpenseAttachment.file` | `expense/receipts/年/月/` | — |
| 稟議の添付 | `ApprovalAttachment.file` | `approval/attachments/年/月/` | — |
| チャットの添付 | `ChatAttachment.file` | `chat/attachments/年/月/` | 1 メッセージ合計 10MB |
| 文書 | `DocumentFile.file` | `documents/年/月/` | 1 ファイル 50MB。版（version）を重ねて保存 |
| 研修の添付 | `CourseAttachment.file` | `learning/attachments/年/月/` | — |
| 資格の認定証 | `Skill.certificate_file` | `skills/certificates/年/月/` | 再アップロードで上書き |
| イントラ記事の画像 | （モデルなし。直接保存） | `intra/` | 10MB、jpg / jpeg / png / gif / webp / svg |

（「—」は本書では上限値を確認していないものです。）

```plantuml
@startuml
actor ユーザー as user
participant "フロントエンド" as fe
participant "Django バックエンド" as be
database "PostgreSQL" as db
collections "media/ フォルダ\n(ローカルディスク)" as disk

== アップロード（例: 経費の領収書） ==
user -> fe : ファイル選択
fe -> be : POST /api/v1/expense/requests/{id}/attachments/\nmultipart/form-data（file）
be -> be : 認証・権限チェック
be -> disk : ファイルを保存
be -> db : ExpenseAttachment を作成\n（パス・ファイル名・サイズ・種類）
be --> fe : 添付情報の JSON

== ダウンロード ==
user -> fe : ダウンロードをクリック
fe -> be : GET .../attachments/{attach_id}/download/\nAuthorization: Bearer <token>
be -> be : 認証・権限チェック
be -> disk : ファイルを読む
be --> fe : ファイル本体
fe --> user : ブラウザで保存
@enduml
```

- 添付ファイルのダウンロードは、認証付きの API（`.../download/`）を通します。
- `config/urls.py` は `/media/` を Django から直接配信する設定も持っていますが、これは `DEBUG=True`（開発時）だけ有効です。イントラ記事の画像とアバターは `/media/...` の URL で表示するため、本番では Web サーバー側で `/media/` を配信する設定が別途必要です（リポジトリ内では未確認）。

**S3 は使っていません（未実装・構想）。** `settings.py` に `S3_STORAGE_BUCKET` / `S3_TEMPLATE_BUCKET` の項目はありますが、参照しているコードは無く、署名付き URL（presigned URL）によるアップロード / ダウンロードも実装されていません。Docker で動かす場合、`media/` は `./backend:/app` のマウントによりホスト側の `backend/media/` に残ります。

### 5.2 勤怠の作業表（XLSX）エクスポート・取込

「OC 作業表」= 社内で使っている年度ごとの Excel 作業表（月別シートにプロジェクト別の作業時間と始業・終業を書く形式）です。

#### エクスポート

| API | 形式 | 内容 |
|---|---|---|
| `GET /attendance/template/?year=2026` | XLSX | サーバー上のテンプレート（`backend/template/` に置いた作業表ファイル）を開き、日付が一致する行に始業（V 列）・終業（W 列）・休憩（X 列）・備考（U 列）を書き込んで返す。「件番」シートは対象外 |
| `GET /attendance/csv-export/?year_month=2026-04` | CSV | 作業表と同じ列構成で 1 か月分を出力 |
| `GET /attendance/pdf-export/?year_month=2026-04` | PDF | 同上（reportlab で生成。日本語フォントは `config/pdf_fonts.py` で登録） |

ファイルは都度メモリ上で生成してそのまま応答します（S3 などへの一時保存はしません）。テンプレートファイルが無い場合は 500 を返します。

#### 取込（解析 → 確認 → 登録の 2 ステップ）

実装: `apps/attendance/worksheet_import.py`、画面は `attendance/components/WorksheetConfirm.tsx`

```plantuml
@startuml
actor 社員 as user
participant "フロントエンド\n(アップロードタブ)" as fe
participant "Django\nAttendanceViewSet" as be
participant "worksheet_import.py" as ws
database "PostgreSQL" as db

user -> fe : 作業表（XLSX）を選択
fe -> be : POST /attendance/worksheet-preview/\nmultipart（file）
be -> ws : parse_worksheet(file)\n（Excel を読むだけ。DB に触らない）
be -> ws : build_preview(parsed, employee)
ws -> db : 既存のプロジェクト・勤怠と照合
be --> fe : プロジェクト・管理者・日別勤怠の一覧\n各行に new / update / same
fe --> user : 確認画面（WorksheetConfirm）\n登録する項目にチェック

user -> fe : 「登録」を押す
fe -> be : POST /attendance/worksheet-commit/\nチェックした項目（JSON）
be -> be : 締め中の月が含まれていないか確認
alt 締め申請中・承認済の月を含む
  be --> fe : 409（何も登録しない）
else 問題なし
  be -> ws : commit_worksheet(data, employee)
  ws -> db : プロジェクト・管理者・勤怠・\nプロジェクト別作業時間を登録\n（1 つのトランザクション）
  be --> fe : 登録結果
end
@enduml
```

作業表のレイアウト（取込時に読む位置）:

| シート | 読む内容 |
|---|---|
| 「件番」シート | B 列 = 件番、C 列 = 件名、D 列 = 管理者（3 行目から）→ プロジェクトのマスタ |
| 月別シート（「4月」など） | 3 行目 = 件番、4 行目 = 件名、5 行目 = 管理者（D〜S 列がプロジェクト）。6 行目以降: B = 日付、D〜S = プロジェクト別の作業時間（単位: 時間）、U = 備考、V = 始業、W = 終業、X = 休憩 |

- 確認画面の `status`: `new`（新規登録）/ `update`（上書き）/ `same`（変更なし）。
- 管理者名は社員マスタと名前で突き合わせ（`EmployeeNameMatcher`）、一致した社員を管理者として登録できます。
- 登録は `@transaction.atomic`（途中で失敗したら全部取り消す）で行います。
- 管理職以上は `employee_id` を指定して他の社員の分を取り込めます。

もう 1 つの取込 API `POST /attendance/upload/` は、XLSX または CSV を**確認なしで即登録・更新**する旧方式です（CSV の列順: 日付, 曜日, 出勤時刻, 退勤時刻, 休憩(分), 労働時間(分), 残業時間(分), プロジェクト, 備考）。応答は `{"created": n, "updated": n, "errors": [...]}`。

### 5.3 CSV 一括登録

どの CSV も **UTF-8（BOM 付き）** で入出力します（BOM = ファイル先頭の目印。Excel で開いたときの文字化けを防ぐ）。1 行目は見出しで、見出しの名前で列を読みます。
共通の流れは「テンプレートをダウンロード → 記入 → アップロード → 行ごとに登録し、失敗した行はエラー一覧で返す（成功した行は登録される）」です。

| 対象 | テンプレート / エクスポート | 取込 | 権限 | 動き |
|---|---|---|---|---|
| 勘定科目 | `GET /expense/account-items/export-csv/` | `POST /expense/account-items/import-csv/` | 人事以上 | 科目コードで upsert（あれば上書き、無ければ追加） |
| 経費申請 | `GET /expense/requests/template-csv/` | `POST /expense/requests/import-csv/` | 経理以上 | 各行を `pending` の申請として追加 |
| 資産 | `GET /assets/items/template-csv/` | `POST /assets/items/import-csv/` | 人事以上（取込） | 資産番号で upsert。カテゴリ名が無ければ自動作成 |
| 社員 | `GET /employees/template-csv/` | `POST /employees/import-csv/` | 人事以上 | 社員と User を作成。仮パスワードを応答に含める |
| 給与明細 | `GET /salary/payslips/template-csv/` | `POST /salary/payslips/import-csv/` | 経理以上 | 明細を一括登録・更新 |
| プロジェクト | `GET /attendance/projects/projects-template-csv/` | `POST /attendance/projects/import-projects/` | 社員 | プロジェクトを一括登録 |
| プロジェクトのタスク | `GET /attendance/projects/{id}/template-csv/` | `POST /attendance/projects/{id}/import-tasks/` | 社員 | タスクを一括登録 |

**勘定科目 CSV**（エクスポートした形式をそのまま取り込めます）
```csv
科目コード,科目名,カテゴリ,有効
1001,旅費交通費,旅費交通費,○
1002,消耗品費,消耗品費,○
2001,接待交際費,接待交際費,○
```
- 「カテゴリ」は表示名（旅費交通費 / 消耗品費 / 接待交際費 / 通信費 / その他）またはコード（`travel` など）。該当しない値は `other` になります。
- 「有効」は `false` / `×` / `0` / `no` のとき無効、それ以外は有効です。
- 応答: `{"created": 1, "updated": 2, "errors": ["行4: 科目コードと科目名は必須です"]}`

**資産 CSV** の列: `資産番号, 資産名, カテゴリ名, メーカー, 型番, シリアル番号, 購入日(YYYY-MM-DD), 購入金額(円), 保管場所, 備考`（資産番号と資産名は必須。耐用年数の列は無いため、減価償却の対象にするには登録後に画面で設定します）。

**社員 CSV** の列: `社員番号, 姓, 名, 姓（カナ）, 名（カナ）, メールアドレス, ロール, 生年月日, 性別, 入社日, 退職日, 雇用形態, 部署, 役職, 等級, 電話番号, 個人メール, 郵便番号, 住所, 最寄り駅, 勤務先名, 勤務先住所, 勤務先電話番号, 通勤経路, 銀行名, 支店名, 口座種別, 口座番号, 口座名義`（日付は `YYYY/MM/DD` または `YYYY-MM-DD`）。

ログ（ログイン履歴・操作ログ・変更履歴・社員別利用状況）と、有給の年 5 日取得状況、36 協定ダッシュボード、PL・BS、プロジェクト原価は CSV（一部 XLSX）での**出力のみ**に対応しています。

---

## 6. ビジネスロジック詳細

数値・式はすべてコードから引用しています（カッコ内が定義場所）。

### 6.1 労働時間・残業時間の計算

`AttendanceRecord` の計算プロパティ（`apps/attendance/models.py`）と `apps/attendance/worktime.py`。

```
実労働時間（work_minutes）   = max(0, (退勤時刻 − 出勤時刻) の分数 − 休憩時間（分）)
                               ※ 出勤・退勤のどちらかが未入力なら 0
残業時間（overtime_minutes） = max(0, 実労働時間 − 480 分)      ← 1 日 8 時間を超えた分
```

| 項目 | ルール | 定義 |
|---|---|---|
| 深夜労働 | 同じ日の 0:00〜5:00 と 22:00〜24:00 に重なる時間。休憩は差し引かないが、実労働時間を上限とする | `night_minutes()` |
| 休日労働 | 土曜・日曜・祝日（`holidays` ライブラリの日本の祝日）に働いた日の実労働時間すべて | `holiday_work_minutes()` |
| 勤務間インターバル | 前の暦日の終業から当日の始業までの時間。**11 時間（660 分）未満**を「不足」として数える | `MIN_REST_INTERVAL_MINUTES` |

注意点（制約）:

- 時刻が TIME 型のため**日またぎの勤務は表現できません**。終業 ≦ 始業（例: 22:00 → 06:00）のレコードは労働時間 0 分になります。
- 残業の基準は 480 分固定です。勤怠ルールマスタ（`WorkRule.overtime_threshold`）は定義されていますが、計算では参照していません。
- 週 40 時間超の残業や、法定休日と所定休日の区別は行っていません。
- 深夜・休日の時間は集計・表示用です。**割増賃金（深夜 25%・休日 35% など）の自動計算は未実装**で、給与では残業時間に一律 1.25 倍を掛けるだけです（6.3）。

### 6.2 36協定アラート

`apps/attendance/views.py` の定数。

| 定数 | 値 | 意味 |
|---|---|---|
| `OVERTIME_WARNING_MINUTES` | 45 時間 | 月間・警告（36 協定の一般上限） |
| `OVERTIME_ALERT_MINUTES` | 60 時間 | 月間・緊急（特別条項の月上限として設定） |
| `OVERTIME_ANNUAL_WARNING_MINUTES` | 320 時間 | 年間・警告 |
| `OVERTIME_ANNUAL_ALERT_MINUTES` | 360 時間 | 年間・緊急（年間上限） |

```
[退勤打刻のたびに判定（_check_overtime_alert）]
月間残業 >= 60h → 通知「【緊急】月間残業 60時間超」
月間残業 >= 45h → 通知「月間残業 45時間超 警告」
年間残業 >= 360h → 通知「【緊急】年間残業 360時間超」
年間残業 >= 320h → 通知「年間残業 320時間超 警告」

[36協定ダッシュボードのリスク判定（risk_level）]
red    : 月間 >= 60h または 年間 >= 360h
yellow : 月間 >= 45h または 年間 >= 320h
green  : それ以外
```

- 「年間」は**暦年（1 月〜12 月）**の合計です（会計年度ではありません）。
- 通知先は**本人のみ**です（上司・人事には通知されません。管理職以上はダッシュボードで確認します）。
- 判定は退勤打刻のときだけ行うため、閾値を超えている間は退勤のたびに同じ通知が届きます。勤怠の編集や取込では判定しません。
- 月次サマリー API の `overtime_alert` は「月間 60 時間以上」で true。

### 6.3 給与計算

`apps/salary/views.py` の `_calculate_payslip()`。**概算の計算**であり、実際の法定計算（標準報酬月額・源泉徴収税額表）とは異なります。

前提: 対象は「勤怠の月締めが承認済」の社員だけ（全員を計算する場合の対象は、顧客ロール・月初より前に退職・月末より後に入社を除いた社員）。対象期間は暦の月（1 日〜末日）。

```
【基本給】
base_salary = 社員の等級（Employee.grade）に対応する SalaryGrade.base_salary
              （探す順: 適用中で期限なし → 期間内 → 最新のもの。無ければ 0）

【手当】
各手当 = EmployeeAllowance（対象月の 1 日時点で有効なもの）を種類別に合計
         金額は EmployeeAllowance.amount、未設定なら手当マスタ（Allowance.amount）
total_allowances = 住宅 + 出向 + 技術 + 通勤 + 家族 + 資格 + 役職 + 特別 + 皆勤 + 精勤 + 時間外（深夜・休日）

【残業手当】
時間単価     = base_salary ÷ 160
overtime_pay = 時間単価 × 月間残業時間（時間） × 1.25      ← 端数は切り捨て

【支給合計】
gross_salary = base_salary + total_allowances + overtime_pay

【社会保険（本人負担分の概算。いずれも支給合計に料率を掛けて切り捨て）】
health_insurance     = gross_salary × 0.0500     （健康保険 5.00%）
pension              = gross_salary × 0.0915     （厚生年金 9.15%）
employment_insurance = gross_salary × 0.006      （雇用保険 0.6%）
nursing_insurance    = gross_salary × 0.0091     （介護保険 0.91%。40 歳以上のみ）
social_insurance_total = 上の 4 つの合計

【所得税（簡易概算）】
income_tax = max(0, gross_salary − social_insurance_total) × 0.05

【控除合計・差引支給額】
total_deductions = social_insurance_total + income_tax
net_salary       = max(0, gross_salary − total_deductions)
```

- 年齢は「対象月の 1 日時点」で判定します。生年月日が未登録の社員は介護保険料なしで計算します。
- 住民税・財形貯蓄・社宅費・組合費などは自動計算されず 0 で作られます。人事担当者が後から設定します（`PATCH /salary/payslips/{id}/update/` または CSV 取込）。
- 計算結果は `status = draft`（計算中）で保存され、同じ社員・同じ年月を再計算すると上書きされます（`update_or_create`）。**再計算すると手で直した値も上書きされる**点に注意してください。
- 手修正のあとの合計は `Payslip.recompute_totals()` が計算し直します。このときの控除合計は「社会保険合計 + 財形 + 社宅費 + 組合費 + 共済会費 + 持株会 + その他控除 + 所得税 + 住民税」です。
- 経営管理の PL には、`status = confirmed`（確定済）の明細の支給合計だけが「給与手当」として計上されます（6.7）。

### 6.4 有給休暇

#### 残日数と取得

```
remaining_days = granted_days + carried_days − used_days        （LeaveBalance のプロパティ）
年度           = 休暇の開始日が 4 月以降ならその年、1〜3 月なら前年   （4 月始まり）
```

| 操作 | 残日数への影響 |
|---|---|
| 休暇申請の承認（`leave_type = annual` のみ） | 開始日の年度の `used_days` に申請の `days` を加算 |
| 承認済の有給の取消 | `used_days` から `days` を減算 |
| 有給以外（特別休暇・病気休暇など）の承認 | 影響なし |

注意点:

- 申請時の入力チェックは「開始日 ≦ 終了日」だけです。**残日数が足りるかどうかのチェックはありません**。
- `days`（日数）は申請者が入力した値をそのまま使います（開始日・終了日からの自動計算や、休日の除外はしません）。
- 該当年度の `LeaveBalance` が登録されていない場合、承認しても加算先が無く、何も更新されません（エラーにもなりません）。

#### 付与（未実装・構想）

**勤続年数に応じた自動付与、繰越（上限 20 日）、定期バッチ（celery-beat）は実装されていません。** `LeaveBalance` を作成・更新する API・管理コマンドは無く（API は読み取り専用）、Django 管理サイトへの登録（`admin.py`）も leave アプリにはありません。付与日数・繰越日数を年度ごとにどう登録するかはリポジトリ内では確認できませんでした（未確認。現状は Django シェルや DB への直接登録が必要です）。
`requirements.txt` に celery / redis はありますが、タスクは定義されていません。

#### 年 5 日取得義務のチェック

`apps/leave/obligation.py`。労働基準法 第 39 条第 7 項（年 10 日以上付与された人に、1 年以内に 5 日取得させる義務）への対応です。

| 項目 | 値 |
|---|---|
| 対象 | その年度の `granted_days`（繰越を除く）が **10 日以上**で、退職していない社員 |
| 必要日数 | **5 日**（`used_days` で判定。半休は 0.5 日） |
| 基準日・期限 | 年度の開始日（4 月 1 日）〜 年度末（翌年 3 月 31 日）とみなす |

```
不足日数 = max(5 − used_days, 0)
残り日数 = 期限 − 今日

achieved（達成）  : 不足日数 = 0
danger（危険）    : 残り 30 日以内（期限超過を含む）、または 残り 90 日以内で不足 3 日以上
warning（要注意） : 残り 90 日以内、または 残り 180 日以内で不足 3 日以上
on_track（順調）  : 上記以外
```

通知は段階（`d90` / `d30` / `d7` / `overdue`）ごとに 1 回だけ送ります（`LeaveObligationNotice` で送信済みを記録）。実行は管理コマンド `notify_leave_obligation` または `POST /leave/obligation/notify/` です。

### 6.5 MBOウェイト合計チェック

`apps/mbo/views.py`。同じ社員・同じ年度・同じ期（上期 / 下期）の全目標の `weight` 合計を DB で集計して判定します。

| タイミング | 条件 | 結果 |
|---|---|---|
| 目標の登録（POST） | 既存の合計 + 新しい目標の weight **> 100** | `400`（`{"error": "ウェイトの合計が100%を超えます。..."}`） |
| 目標の提出（submit） | 合計 **≠ 100** | `400`（`{"error": "ウェイト合計が100%ではありません（現在：N%）..."}`） |

- 目標の更新（PATCH）のときはチェックしていません。更新で合計が 100 を超えても保存はでき、提出時に止まります。
- 提出は目標 1 件ごとに行います。
- 状態の流れ: `draft` → 提出 → `submitted` → 上司が承認 → `approved`（ここから月報を作成できる）→ 上司評価 → `evaluated`。
- 月報の流れ: `draft` → 申請 → `submitted` → 上司コメント → `commented`。

### 6.6 AI補助機能

AI の呼び出し方は機能によって 3 系統あります（歴史的経緯で混在しています）。

| 系統 | 対象の機能 | プロバイダ・モデル | API キー |
|---|---|---|---|
| A. 構造化出力（新） | 領収書の読み取り（`/expense/receipt-read/`）、日報からの月報下書き（`/mbo/report-draft/`） | Anthropic API・`claude-opus-5-5`（`settings.AI_DOCUMENT_MODEL` を定義すれば差し替え可） | **本人が設定画面で登録したキーのみ**。サーバー共通キーには切り替えない |
| B. 下書き系（旧） | `/api/v1/ai/*` の 8 本（2.22） | Anthropic API・`claude-haiku-4-5-20251001`（`hr-query` だけ `claude-sonnet-4-6`） | 本人のキー → 無ければサーバー共通キー（`ANTHROPIC_API_KEY`）→ どちらも無ければ 503 |
| C. Bedrock | `/mbo/reports/{id}/ai-suggest/`、`/mbo/daily/{id}/ai-suggest/` | Amazon Bedrock・`anthropic.claude-sonnet-4-5-20250929-v1:0`（コードに直接記載。`settings.BEDROCK_MODEL_ID` は参照していない） | AWS の認証情報（boto3 の標準の探し方）。失敗時は空文字を返すだけでエラーにしない |

- OpenAI の API キーは登録できますが（`User.openai_api_key`）、**OpenAI を呼び出すコードはありません**。プロバイダーに OpenAI を選んでいると、系統 A は `provider_not_supported` を返します。
- どの機能も「下書き・候補を返すだけ」で、AI の結果を自動で保存・申請することはありません（系統 C だけは提案文を `ai_suggestion` カラムに保存します）。

**系統 A の設計（`apps/ai_assistant/services.py` の `call_claude_json()`）**

| ポイント | 内容 |
|---|---|
| 構造化出力 | JSON Schema（返してほしい JSON の形）を指定し、その形で返させる。さらにサーバー側で値を検証・整形する（AI の出力をそのまま信用しない） |
| 推論の深さ | `effort: low`（抽出・要約なので速さとコストを優先） |
| タイムアウト | 90 秒 |
| エラー処理 | 例外をすべて `AIServiceError`（`code` と日本語メッセージ付き。2.1）に変換。API キー・画像・本文をログや画面に出さない |
| 応答の確認 | `stop_reason` が `refusal`（拒否）なら 422、`max_tokens`（途中切れ）ならエラー |

領収書の読み取り（`apps/expense/receipt_ai.py`）: ファイルは 5MB まで。画像または PDF を送り、利用日・合計金額・支払先・内容・経費種別・勘定科目コード・インボイス登録番号・確信度（high / medium / low）・注意書きを抽出します。金額は 1〜2,147,483,647 の整数のみ採用、勘定科目は DB の科目コードと一致したものだけ採用、文字数も上限で切ります。領収書でないと判断された場合はその理由を返します。

月報の下書き（`apps/mbo/report_draft_ai.py`）: 対象月の本人の日報（`todo.DailyReport`）・TODO・プロジェクト別作業時間を材料にします。材料は文字数を絞って渡します（作業内容 600 文字・明日の予定 150 文字・課題 250 文字 / 日、TODO は完了・未完了それぞれ 30 件まで）。日報が 0 件ならAI を呼ばずに止めます。他人の目標を指定しても使いません。

**系統 B のプロンプト例（日報の下書き）**

```
以下の箇条書きメモをもとに、ビジネス日報の文章を日本語で作成してください。
200〜400字程度で、「本日の作業内容」「成果・気づき」「明日の予定」の3つのパートに分けて書いてください。

メモ:
{bullet_points}
```

`hr-query` は Claude の tool use（AI が必要に応じてサーバー側の関数を呼ぶ仕組み）を使い、`get_employee_list`（社員一覧）・`get_attendance_summary`（勤怠集計）・`get_leave_balance`（有給残）の 3 つのツールで社内データを参照して回答します。

### 6.7 経営管理（PL・BS）の集計

`apps/finance/calc.py`（計算だけを行う純粋関数 = DB に触れず引数だけで結果が決まる関数）と `apps/finance/services.py`（DB から読んで calc に渡す）。

#### 会計年度

**4 月始まり**（`FISCAL_START_MONTH = 4`）。2026 年度 = 2026 年 4 月〜2027 年 3 月。1〜3 月は前年の年度に属します。

#### PL（損益計算書）のデータ元

| データ元 | 条件 | 計上先 | 自動 |
|---|---|---|:-:|
| `FinanceEntry`（手入力の取引） | 取引日が対象月 | 入力した区分・科目 | |
| `ExpenseRequest`（経費申請） | 状態が `approved` または `settled`、費用発生日が対象月 | 販管費（科目名 = 勘定科目の名称） | ○ |
| `Payslip`（給与明細） | 状態が `confirmed`、年月が対象月 | 販管費「給与手当」（`gross_salary` の合計） | ○ |
| `Asset`（資産台帳） | 購入金額 > 0、廃棄済み以外 | 販管費「減価償却費」（未来の月には計上しない） | ○ |

#### PL の利益計算式（`build_pl_rows()`）

```
売上総利益       = 売上高 − 売上原価
営業利益         = 売上総利益 − 販売費及び一般管理費
経常利益         = 営業利益 + 営業外収益 − 営業外費用
税引前当期純利益 = 経常利益 + 特別利益 − 特別損失
当期純利益       = 税引前当期純利益 − 法人税等
```

年次表示（`unit=year`）は、月別のデータを年度ごとに合算したものです。

#### 減価償却（定額法・月割り）

```
経過月数       = 対象月 − 購入月 + 1                  （購入月を 1 か月目と数える）
耐用月数       = 耐用年数 × 12
減価償却累計額 = 購入金額 × 経過月数 ÷ 耐用月数（整数に切り捨て）
                 ※ 経過月数 <= 0（購入前）なら 0、経過月数 >= 耐用月数 なら 購入金額（償却済み）
月の減価償却費 = 今月末の累計額 − 前月末の累計額
帳簿価額       = 購入金額 − 減価償却累計額            （購入前は 0）
```

- 端数は「累計額」の側で切り捨てるため、毎月の償却費の合計が購入金額とぴったり一致します。
- 残存価額（最後に残す 1 円など）は考慮しません。耐用年数が終わると帳簿価額は 0 になります。
- 耐用年数が未設定の資産は償却しません（帳簿価額 = 購入金額のまま BS に載ります）。
- 購入日が未入力の資産は、台帳に登録した日を購入日とみなします。
- 廃棄済み（`disposed`）の資産は、過去の期間も含めて集計から外れます（廃棄日を持たないための簡易扱い）。

計算例: 購入金額 120,000 円・耐用年数 4 年（48 か月）・2026 年 4 月購入 → 毎月 2,500 円。2026 年 6 月末の累計額 = 120,000 × 3 ÷ 48 = 7,500 円、帳簿価額 = 112,500 円。

#### BS（貸借対照表）— 残高の繰り越しと差額方式

データ元は、手入力の月末残高（`BalanceItem`）と資産台帳の帳簿価額（固定資産「有形固定資産（資産台帳）」として自動計上）です。

**残高の繰り越し**（`resolve_balances()`）: 各（区分, 名称）について、**知りたい時点以前で最も新しい残高**を採用します。毎月入力しなくても、最後に入力した残高が翌月以降に引き継がれます。残高を 0 にしたい場合は、0 円の残高を登録します。

**差額方式**（`build_bs_rows()`）: 簡易 BS のため、純資産は差額で求めます。

```
資産合計              = 流動資産 + 固定資産
負債合計              = 流動負債 + 固定負債
純資産合計            = 資産合計 − 負債合計
利益剰余金等（差額）  = 純資産合計 − 資本金等
負債・純資産合計      = 負債合計 + 純資産合計        （常に資産合計と一致する）
```

- この方式では貸借が必ず一致します。その代わり、PL の当期純利益と BS の利益剰余金は連動していません（入力した残高から逆算した値です）。
- 各期間は「期末時点」の残高です。進行中の年度（年次表示）は今月末時点で集計し、未来の残高を先取りしません。

### 6.8 プロジェクト原価（人件費）

`apps/attendance/cost.py`。

```
人件費 = Σ（プロジェクト別作業時間（分） × その社員の時間単価 ÷ 60）
```

時間単価の決め方（上から順に探す）:

| 順 | 単価の出どころ | `source` |
|---|---|---|
| 1 | 単価テーブル（`EmployeeHourlyRate`）のうち、作業日の時点で有効な最新の単価 | `table` |
| 2 | 給与等級の基本給 ÷ 160 時間（概算） | `grade` |
| 3 | どちらも無い → 0 円として集計し、画面で「単価未設定」を警告 | `none` |

端数は、集計中は「円×分」の整数で持ち、表示する単位（プロジェクト合計・月別・社員別）ごとに最後に 60 で割って四捨五入します（1 件ごとに丸めると合計がずれるため）。
予算額（`budget_amount`）を人件費が超えたプロジェクトは予算超過として表示します。

### 6.9 アカウントロックの判定

`apps/common/lockout.py` の `locked_until(email)`。専用のテーブルは持たず、**ログイン履歴（LoginLog）を数えて**判定します。

```
1. そのメールアドレス（大文字小文字を区別しない）の LoginLog を対象にする
2. 最後の「成功（login）」または「解除（unlock）」より後の「失敗（failed）」だけを数える
3. 新しい順に MAX_FAILURES（10）件を取り出す。10 件に満たなければロックなし
4. その 10 件の最新と最古の間隔が WINDOW_MINUTES（15 分）を超えていればロックなし
5. ロック解除時刻 = 最新の失敗 + LOCK_MINUTES（30 分）。現在時刻を過ぎていればロックなし
```

- ロック中のログイン試行は `locked` として記録され、`failed` には数えません（ロック中に試し続けてもロックは延びません）。
- ログインに成功するか、管理者が解除する（`unlock` を記録）と、失敗回数は 0 から数え直しです。
- 利用者への案内の残り時間は分単位の切り上げです（最低 1 分）。

### 6.10 ストレスチェックの判定

`apps/stress_check/models.py`。質問は 57 問で、コード内の定数 `STRESS_CHECK_QUESTIONS` に持っています（A: 仕事のストレス要因 17 問 / B: ストレス反応 29 問 / C: 周囲のサポート 9 問 / D: 満足度 2 問）。

```
回答 = 各問 1〜4 点（answers: {"問番号": 点数}）

合計点（total_score） = Σ 各問の点数
                        ※ 逆転項目（reverse=True。例:「自分のペースで仕事ができる」）は 5 − 回答
高ストレス（high_stress） = 合計点 >= 77
```

- 採点は提出時（`submit`）に 1 回だけ行います。提出後は変更できません。
- 未回答の問は 0 として扱われます（逆転項目では 5 点になります）。画面側で全問回答を必須にしている前提です。
- 厚生労働省の標準的な判定方法（領域別の評価点を使う方法）ではなく、**合計点だけの簡易判定**です。
- 集団分析（`group-analysis`）: 回答数、高ストレス者数、高ストレス率（%・小数第 1 位）、平均点、部署別の集計。個人の結果を見られるのは本人と人事以上です。

### 6.11 論理削除と監査ログ

#### 論理削除の流れ

| 操作 | 動き | 実装 |
|---|---|---|
| API の DELETE | `soft_delete(user)` で `is_deleted=True`・削除者を記録し、AuditLog に `delete` を記録 | `SoftDeleteViewSetMixin.destroy()` |
| 復元 | `POST /{リソース}/{id}/restore/`。`all_objects` から削除済みを探して戻し、AuditLog に `restore` を記録 | `SoftDeleteViewSetMixin.restore()` |
| 社員の削除 | 社員本人に加え、緊急連絡先・家族・勤怠・修正申請・休暇・MBO・日報・給与・手当・経費・スキル・研修・評価・稟議・TODO・イントラコメントをまとめて論理削除 | `EmployeeViewSet.destroy()` |

- 一覧・詳細の API は `Model.objects`（削除済みを除外）を使うため、削除したデータは画面から見えなくなります。
- ユニーク制約は削除済みの行にも効きます。削除済みの社員番号・件番などと同じ値では新規登録できません（作業表の取込は `all_objects` で探して復元・再利用します）。

#### 3 種類のログ

```plantuml
@startuml
participant "ブラウザ" as fe
participant "RequestLogMiddleware" as mw
participant "View / ViewSet" as view
participant "Django シグナル\n(post_save)" as sig
database "AccessLog" as access
database "AuditLog" as audit

fe -> mw : APIリクエスト
mw -> mw : 処理中のリクエストを覚える\n（contextvars）
mw -> view : 処理を渡す
view -> view : モデルを保存（作成・更新）
view -> sig : post_save シグナル
sig -> mw : いま操作しているユーザーは？
sig -> audit : create / update を記録
view --> mw : レスポンス
mw -> access : メソッド・パス・ステータス・\n処理時間・IP を記録
mw --> fe : レスポンス
@enduml
```

| ログ | 記録のタイミング | 記録しないもの |
|---|---|---|
| AuditLog | `SoftDeleteModel` を継承したモデルの保存（`post_save` シグナル = 保存のたびに自動で呼ばれる仕組み）、API での削除・復元 | 変更前後の値の差分（`changes` は現在つねに空）。`queryset.update()` などシグナルを通らない一括更新 |
| AccessLog | `/api/` へのリクエストすべて（ミドルウェア = すべてのリクエストが通る共通処理） | OPTIONS / HEAD、ヘルスチェック、API ドキュメント、ログイン・ログアウト・トークン更新、チャットとシステムログの GET（自動で頻繁に飛ぶため） |
| LoginLog | ログイン成功・失敗・ロック中の拒否・ログアウト・ロック解除 | — |

- 操作者は、ミドルウェアが覚えているリクエストから取得します（JWT 認証は View の中で行われるため、「必要になった時点で `request.user` を読む」方式）。バッチ処理や管理コマンドでの変更は操作者が空になります。
- ログの記録に失敗しても、本来の処理はそのまま続行します（例外を握りつぶしてサーバーログに出すだけ）。
- 3 つのログは追記専用で、管理者だけがシステムログ画面（`/system-logs`）と API（2.27）から閲覧・ダウンロードできます。保存期間の上限や自動削除はありません。

