"""
attendance/worksheet_import.py
==============================
OC作業表（XLSX）の取り込みロジック。

処理は 3 段階に分かれている（ビューからはこの順に呼ぶ）:

  1. parse_worksheet()  … Excel を読み、プロジェクト一覧と日別勤怠を「ただの dict」に変換する。
                          DB には一切触らない（＝純粋関数なのでテストしやすい）。
  2. build_preview()    … 1 の結果を DB と照合し、「新規 / 更新 / 変更なし」や
                          管理者名に一致する社員を付け足す。確認画面に表示するデータ。
  3. commit_worksheet() … 確認画面でチェックが付いた項目だけを DB に登録する。

作業表のレイアウト（列・行は 0 始まりのインデックス）:

  ■ 「件番」シート … プロジェクトのマスタ
      A: No. / B: 件番 / C: 件名 / D: 管理者     （3 行目からデータ）

  ■ 月別シート（「3月」「4月」…）
      2 行目: No.   3 行目: 件番   4 行目: 件名   5 行目: 管理者   （D〜S 列がプロジェクト）
      6 行目〜: B=日付, C=曜日, D〜S=プロジェクト別の作業時間（単位: 時間）,
                U=備考, V=始業, W=終業, X=休憩
"""
import re
from datetime import date, datetime, time

from django.db import transaction

from apps.employees.models import Employee
from .models import AttendanceRecord, AttendanceProjectRecord, Project, ProjectManager

# ── レイアウト定数 ──────────────────────────────────────────────────────────
MASTER_SHEET       = '件番'   # プロジェクトマスタのシート名
MASTER_DATA_START  = 3        # 件番シートのデータ開始行（1 始まり）
MASTER_COL_CODE    = 1        # B列: 件番
MASTER_COL_NAME    = 2        # C列: 件名
MASTER_COL_MANAGER = 3        # D列: 管理者

MONTH_ROW_CODE     = 3        # 月別シート: 件番の行（1 始まり）
MONTH_ROW_NAME     = 4        # 月別シート: 件名の行
MONTH_ROW_MANAGER  = 5        # 月別シート: 管理者の行
MONTH_DATA_START   = 6        # 月別シート: 日別データの開始行
PJ_COL_START       = 3        # D列: プロジェクト列の先頭
PJ_COL_END         = 19       # T列（合計）の手前まで = D〜S 列
COL_DATE           = 1        # B列: 日付
COL_NOTE           = 20       # U列: 備考
COL_CLOCK_IN       = 21       # V列: 始業
COL_CLOCK_OUT      = 22       # W列: 終業
COL_BREAK          = 23       # X列: 休憩

DEFAULT_BREAK_MINUTES = 60


# ── 小さな変換関数 ──────────────────────────────────────────────────────────

def _cell(row, idx):
    """行（タプル）から安全にセル値を取り出す。列が足りなければ None。"""
    return row[idx] if len(row) > idx else None


def _text(val):
    """セル値を前後の空白を除いた文字列にする。None や 0 は空文字。"""
    if val is None or val == 0:
        return ''
    return str(val).strip()


def _to_date(val):
    """日付セルを date に変換。日付でなければ None。"""
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    return None


def _to_time_str(val):
    """時刻セルを 'HH:MM' 文字列に変換。時刻でなければ None。"""
    if isinstance(val, datetime):
        val = val.time()
    if isinstance(val, time):
        return val.strftime('%H:%M')
    if isinstance(val, str) and ':' in val:
        try:
            h, m = val.strip().split(':')[:2]
            return time(int(h), int(m)).strftime('%H:%M')
        except ValueError:
            return None
    return None


def _to_break_minutes(val):
    """休憩セル（01:15 のような時刻形式、または 1.25 のような時間数）を分に変換。"""
    if isinstance(val, datetime):
        val = val.time()
    if isinstance(val, time):
        return val.hour * 60 + val.minute
    if isinstance(val, (int, float)) and val > 0:
        return round(val * 60)
    as_time = _to_time_str(val)
    if as_time:
        h, m = as_time.split(':')
        return int(h) * 60 + int(m)
    return DEFAULT_BREAK_MINUTES


def split_manager_names(raw):
    """
    管理者欄の文字列を「主管理者」と「従管理者」に分解する。

    作業表では「梅田（柏）」のように、括弧の外が主・括弧の中が従という書き方をしている。
      '梅田（柏）'  → [{'name': '梅田', 'role': 'primary'}, {'name': '柏', 'role': 'secondary'}]
      '堤慎司'      → [{'name': '堤慎司', 'role': 'primary'}]
    """
    raw = _text(raw)
    if not raw:
        return []
    # 全角・半角どちらの括弧にも対応
    m = re.match(r'^(.*?)[（(](.*?)[）)]\s*$', raw)
    outer, inner = (m.group(1), m.group(2)) if m else (raw, '')

    def split(part):
        # 「、」「,」「/」区切りで複数名が書かれていても分割する
        return [p.strip() for p in re.split(r'[、,，/／]', part) if p.strip()]

    result = [{'name': n, 'role': ProjectManager.Role.PRIMARY} for n in split(outer)]
    result += [{'name': n, 'role': ProjectManager.Role.SECONDARY} for n in split(inner)]
    return result


# ── 1. Excel の解析（DB に触らない） ────────────────────────────────────────

def parse_worksheet(file):
    """
    OC作業表を読み込み、プロジェクト一覧と日別勤怠を dict で返す。

    戻り値:
      {
        'projects':   [{'code', 'name', 'manager_raw', 'managers': [{'name', 'role'}], 'used': bool}],
        'attendance': [{'date', 'sheet', 'clock_in', 'clock_out', 'break_minutes', 'note',
                        'projects': [{'code', 'minutes'}]}],
        'warnings':   [str],
      }
    """
    import openpyxl

    # data_only=True … 数式ではなく「Excel が最後に計算した値」を読む
    wb = openpyxl.load_workbook(file, data_only=True)

    projects = {}   # code → プロジェクト情報（dict は登録順を保持する）
    warnings = []

    def add_project(code, name, manager_raw, where):
        code, name = _text(code), _text(name)
        if not code and not name:
            return
        if not code:
            warnings.append(f'{where}: 「{name}」は件番が空のため登録できません')
            return
        if not name:
            warnings.append(f'{where}: 件番 {code} は件名が空のため登録できません')
            return
        if code in projects:
            # 同じ件番が複数行にある場合は最初の行を採用する
            # （月別シートは件番シートの写しなので、そちらでは警告を繰り返さない）
            if projects[code]['name'] != name and where.startswith('件番シート'):
                warnings.append(
                    f'{where}: 件番 {code} が重複しています'
                    f'（「{projects[code]["name"]}」を採用し「{name}」は無視）'
                )
            return
        projects[code] = {
            'code': code,
            'name': name,
            'manager_raw': _text(manager_raw),
            'managers': split_manager_names(manager_raw),
            'used': False,   # 月別シートで実際に作業時間が入力されているか
        }

    # ── 件番シート（プロジェクトマスタ） ──
    if MASTER_SHEET in wb.sheetnames:
        ws = wb[MASTER_SHEET]
        for row_no, row in enumerate(
            ws.iter_rows(min_row=MASTER_DATA_START, values_only=True), start=MASTER_DATA_START
        ):
            add_project(
                _cell(row, MASTER_COL_CODE), _cell(row, MASTER_COL_NAME),
                _cell(row, MASTER_COL_MANAGER), f'件番シート {row_no}行目',
            )

    # ── 月別シート（日別の勤怠） ──
    attendance = {}   # date → 勤怠情報（同じ日付が複数シートにあれば後勝ち）
    for ws in wb.worksheets:
        if ws.title == MASTER_SHEET:
            continue
        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < MONTH_DATA_START:
            continue

        code_row    = rows[MONTH_ROW_CODE - 1]
        name_row    = rows[MONTH_ROW_NAME - 1]
        manager_row = rows[MONTH_ROW_MANAGER - 1]

        # 列番号 → 件番 の対応表を作る（件番シートに無いプロジェクトもここで拾う）
        col_to_code = {}
        for col in range(PJ_COL_START, PJ_COL_END):
            code = _text(_cell(code_row, col))
            if not code:
                continue
            col_to_code[col] = code
            add_project(code, _cell(name_row, col), _cell(manager_row, col),
                        f'シート「{ws.title}」')

        for row in rows[MONTH_DATA_START - 1:]:
            d = _to_date(_cell(row, COL_DATE))
            if d is None:
                continue   # 合計行など、日付でない行は読み飛ばす

            # プロジェクト別の作業時間（時間 → 分に変換）
            pj_minutes = {}
            for col, code in col_to_code.items():
                hours = _cell(row, col)
                if isinstance(hours, (int, float)) and not isinstance(hours, bool) and 0 < hours <= 24:
                    pj_minutes[code] = pj_minutes.get(code, 0) + round(hours * 60)

            clock_in  = _to_time_str(_cell(row, COL_CLOCK_IN))
            clock_out = _to_time_str(_cell(row, COL_CLOCK_OUT))
            if not clock_in and not clock_out and not pj_minutes:
                continue   # 休日・未入力の日

            for code in pj_minutes:
                if code in projects:
                    projects[code]['used'] = True

            attendance[d] = {
                'date': d.isoformat(),
                'sheet': ws.title,
                'clock_in': clock_in,
                'clock_out': clock_out,
                'break_minutes': _to_break_minutes(_cell(row, COL_BREAK)),
                'note': _text(_cell(row, COL_NOTE)),
                'projects': [{'code': c, 'minutes': m} for c, m in pj_minutes.items()],
            }

    return {
        'projects': list(projects.values()),
        'attendance': [attendance[d] for d in sorted(attendance)],
        'warnings': warnings,
    }


# ── 2. DB との照合（確認画面用） ────────────────────────────────────────────

def _normalize_name(name):
    """氏名比較用に、全角・半角スペースを取り除く。"""
    return re.sub(r'[\s　]+', '', name or '')


class EmployeeNameMatcher:
    """
    作業表の管理者名（「柏」「堤慎司」など）から社員を探すクラス。

    社員を 1 回だけ全件取得して辞書化しておき、管理者 1 人ごとに SQL を発行しないようにする
    （N+1 問題 = ループの中で毎回 DB に問い合わせて遅くなる現象 を避けるため）。
    """

    def __init__(self):
        self.by_full_name = {}   # 'フルネーム' → [Employee]
        self.by_last_name = {}   # '姓'         → [Employee]
        for emp in Employee.objects.all():
            full = _normalize_name(f'{emp.last_name}{emp.first_name}')
            self.by_full_name.setdefault(full, []).append(emp)
            self.by_last_name.setdefault(_normalize_name(emp.last_name), []).append(emp)

    def find(self, name):
        """(一致状況, 候補の社員リスト) を返す。一致状況は matched / ambiguous / not_found。"""
        key = _normalize_name(name)
        # フルネーム一致を優先し、無ければ姓だけで探す
        candidates = self.by_full_name.get(key) or self.by_last_name.get(key) or []
        if len(candidates) == 1:
            return 'matched', candidates
        if len(candidates) > 1:
            return 'ambiguous', candidates
        return 'not_found', []


def build_preview(parsed, employee):
    """
    parse_worksheet() の結果に DB の状態を付け足して、確認画面用のデータを作る。

    status の意味:
      new    … DB に無い → 新規登録される
      update … DB にあるが内容が違う → 上書きされる
      same   … DB と同じ → 登録しても何も変わらない
    """
    matcher = EmployeeNameMatcher()

    # ── プロジェクト ──
    codes = [p['code'] for p in parsed['projects']]
    existing_projects = {
        p.code: p
        for p in Project.all_objects.filter(code__in=codes).prefetch_related('project_managers')
    }

    projects = []
    for p in parsed['projects']:
        existing = existing_projects.get(p['code'])
        is_live = existing is not None and not existing.is_deleted and existing.is_active
        # 既に登録されている管理者（社員ID → 役割）
        registered = {}
        if is_live:
            registered = {
                str(pm.employee_id): pm.role
                for pm in existing.project_managers.all() if not pm.is_deleted
            }

        managers = []
        for m in p['managers']:
            match, candidates = matcher.find(m['name'])
            emp = candidates[0] if match == 'matched' else None
            managers.append({
                'name': m['name'],
                'role': m['role'],
                'match': match,
                'employee_id': str(emp.id) if emp else None,
                'employee_name': emp.full_name if emp else None,
                'candidates': [{'id': str(c.id), 'full_name': c.full_name} for c in candidates],
                'registered': bool(emp) and registered.get(str(emp.id)) == m['role'],
            })

        if not is_live:
            status = 'new'
        elif existing.name != p['name']:
            status = 'update'
        else:
            status = 'same'

        projects.append({
            **p,
            'managers': managers,
            'status': status,
            'existing_name': existing.name if is_live else None,
        })

    # ── 勤怠 ──
    dates = [a['date'] for a in parsed['attendance']]
    existing_records = {
        r.date.isoformat(): r
        for r in AttendanceRecord.objects.filter(employee=employee, date__in=dates)
        .prefetch_related('project_records__project')
    }

    attendance = []
    for a in parsed['attendance']:
        rec = existing_records.get(a['date'])
        if rec is None:
            status = 'new'
        else:
            current = (
                rec.clock_in.strftime('%H:%M') if rec.clock_in else None,
                rec.clock_out.strftime('%H:%M') if rec.clock_out else None,
                rec.break_minutes,
                rec.note,
                sorted((pr.project.code, pr.minutes) for pr in rec.project_records.all()),
            )
            incoming = (
                a['clock_in'], a['clock_out'], a['break_minutes'], a['note'],
                sorted((pj['code'], pj['minutes']) for pj in a['projects']),
            )
            status = 'same' if current == incoming else 'update'
        attendance.append({**a, 'status': status})

    return {
        'employee': {'id': str(employee.id), 'full_name': employee.full_name},
        'projects': projects,
        'attendance': attendance,
        'warnings': parsed['warnings'],
    }


# ── 3. 登録 ─────────────────────────────────────────────────────────────────

def _work_minutes(clock_in, clock_out, break_minutes):
    """始業・終業・休憩から実労働時間（分）を求める。"""
    if not clock_in or not clock_out:
        return 0
    start = datetime.combine(date.today(), clock_in)
    end   = datetime.combine(date.today(), clock_out)
    return max(0, int((end - start).total_seconds() / 60) - break_minutes)


@transaction.atomic
def commit_worksheet(data, employee):
    """
    確認画面でチェックが付いた項目（バリデーション済みの data）を DB に登録する。

    @transaction.atomic … 途中でエラーが起きたら、それまでの登録を全部取り消す仕組み。
                          「プロジェクトだけ登録されて勤怠は失敗」のような中途半端な状態を防ぐ。

    モデルは論理削除（is_deleted）方式なので、削除済みを含む all_objects で探し、
    見つかった場合は is_deleted=False に戻して再利用する（件番の一意制約に引っかからないように）。
    """
    alive = {'is_deleted': False, 'deleted_at': None, 'deleted_by': None}
    result = {
        'projects_created': 0, 'projects_updated': 0, 'managers_registered': 0,
        'attendance_created': 0, 'attendance_updated': 0,
        'warnings': [],
    }

    # ── プロジェクトと管理者 ──
    for p in data.get('projects', []):
        project, created = Project.all_objects.update_or_create(
            code=p['code'],
            defaults={'name': p['name'], 'is_active': True, **alive},
        )
        result['projects_created' if created else 'projects_updated'] += 1

        for m in p.get('managers', []):
            ProjectManager.all_objects.update_or_create(
                project=project, employee_id=m['employee_id'],
                defaults={'role': m['role'], **alive},
            )
            result['managers_registered'] += 1

    # ── 勤怠 ──
    rows = data.get('attendance', [])
    codes = {pj['code'] for a in rows for pj in a.get('projects', [])}
    # 上で登録した分も含め、DB に存在するプロジェクトを件番で引けるようにする
    project_by_code = {p.code: p for p in Project.objects.filter(code__in=codes)}
    missing_codes = set()

    for a in rows:
        clock_in, clock_out = a.get('clock_in'), a.get('clock_out')
        record, created = AttendanceRecord.all_objects.update_or_create(
            employee=employee, date=a['date'],
            defaults={
                'clock_in': clock_in,
                'clock_out': clock_out,
                'break_minutes': a['break_minutes'],
                'note': a.get('note', ''),
                'status': (AttendanceRecord.Status.CONFIRMED if clock_in and clock_out
                           else AttendanceRecord.Status.DRAFT),
                **alive,
            },
        )
        result['attendance_created' if created else 'attendance_updated'] += 1

        # プロジェクト別作業時間は「洗い替え」: 作業表に無いものは消し、あるものを登録し直す
        keep_ids = []
        for pj in a.get('projects', []):
            project = project_by_code.get(pj['code'])
            if project is None:
                # チェックを外した等の理由で DB に無いプロジェクト → 作業時間は登録できない
                missing_codes.add(pj['code'])
                continue
            apr, _ = AttendanceProjectRecord.all_objects.update_or_create(
                attendance=record, project=project,
                defaults={'minutes': pj['minutes'], **alive},
            )
            keep_ids.append(apr.id)
        AttendanceProjectRecord.objects.filter(attendance=record).exclude(id__in=keep_ids).delete()

        # 作業表の入力ミス検知: プロジェクト合計が実労働時間を超えていないか
        total = sum(pj['minutes'] for pj in a.get('projects', []))
        work = _work_minutes(clock_in, clock_out, a['break_minutes'])
        if clock_in and clock_out and total > work:
            result['warnings'].append(
                f'{a["date"]}: プロジェクト合計（{total}分）が就業時間（{work}分）を超えています'
            )

    if missing_codes:
        result['warnings'].append(
            '未登録のため作業時間を登録しなかったプロジェクト: ' + ', '.join(sorted(missing_codes))
        )
    return result
