"""
attendance/tests_worksheet.py
=============================
OC作業表の取り込み（解析 → 確認画面用プレビュー → 登録）のテスト。

本物の作業表と同じレイアウトの小さな XLSX をメモリ上で作り、それを API に送って確かめる。
"""
import io
from datetime import datetime, time

import openpyxl
import pytest
from rest_framework import status

from conftest import EmployeeFactory, ProjectFactory
from apps.attendance.models import (
    AttendanceRecord, AttendanceProjectRecord, Project, ProjectManager,
)
from apps.attendance.worksheet_import import parse_worksheet, split_manager_names

PREVIEW_URL = '/api/v1/attendance/worksheet-preview/'
COMMIT_URL  = '/api/v1/attendance/worksheet-commit/'


def make_worksheet():
    """
    テスト用の作業表を作る。

    件番シート: PJ-A（管理者: 梅田（柏））, PJ-B（管理者なし）, 件番なしの行
    4月シート : 4/1 に PJ-A 6h + PJ-B 1.75h（9:00-18:00, 休憩 1:15）
                4/2 は時刻のみ（プロジェクトなし）, 4/4 は空（休日）
    """
    wb = openpyxl.Workbook()
    master = wb.active
    master.title = '件番'
    master.append([])                                   # 1 行目（空）
    master.append(['no.', '件番', '件名', '管理者'])     # 2 行目（見出し）
    master.append([1, 'PJ-A  ', 'Ａ業務', '梅田（柏）'])  # 件番の後ろの空白は取り除かれる
    master.append([2, 'PJ-B', 'Ｂ業務', None])
    master.append([3, None, '件番なし業務', None])

    month = wb.create_sheet('4月')
    month.append([])                                                 # 1 行目
    month.append([None, 'No.', None, 1, 2])                          # 2 行目
    month.append([None, '件番（自動入力）', None, 'PJ-A  ', 'PJ-B'])  # 3 行目
    month.append([None, '件名（自動入力）', None, 'Ａ業務', 'Ｂ業務'])  # 4 行目
    month.append([None, '管理（自動入力）', None, '梅田（柏）', 0])    # 5 行目

    def day_row(d, weekday, a=None, b=None, clock_in=None, clock_out=None, rest=None, note=None):
        row = [None] * 24
        row[1], row[2], row[3], row[4] = d, weekday, a, b
        row[20], row[21], row[22], row[23] = note, clock_in, clock_out, rest
        return row

    month.append(day_row(datetime(2026, 4, 1), '水', 6, 1.75, time(9, 0), time(18, 0), time(1, 15), 'メモ'))
    month.append(day_row(datetime(2026, 4, 2), '木', None, None, time(9, 0), time(17, 30), time(1, 15)))
    month.append(day_row(datetime(2026, 4, 4), '土'))
    month.append([None, '合計', None, 6, 1.75])   # 合計行（日付ではないので無視される）

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    buf.name = 'OC作業表（テスト）2026年度.xlsx'
    return buf


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 解析ロジック単体（DB を使わない）
# ─────────────────────────────────────────────────────────────────────────────

class TestParseWorksheet:
    def test_split_manager_names(self):
        assert split_manager_names('梅田（柏）') == [
            {'name': '梅田', 'role': 'primary'},
            {'name': '柏', 'role': 'secondary'},
        ]
        assert split_manager_names('堤慎司   ') == [{'name': '堤慎司', 'role': 'primary'}]
        assert split_manager_names(None) == []
        assert split_manager_names(0) == []

    def test_projects(self):
        parsed = parse_worksheet(make_worksheet())
        assert [p['code'] for p in parsed['projects']] == ['PJ-A', 'PJ-B']
        assert parsed['projects'][0]['name'] == 'Ａ業務'
        assert [m['name'] for m in parsed['projects'][0]['managers']] == ['梅田', '柏']
        # 件番が空の行は登録できないので警告になる
        assert any('件番なし業務' in w for w in parsed['warnings'])

    def test_attendance(self):
        parsed = parse_worksheet(make_worksheet())
        # 休日（4/4）と合計行は含まれない
        assert [a['date'] for a in parsed['attendance']] == ['2026-04-01', '2026-04-02']
        first = parsed['attendance'][0]
        assert (first['clock_in'], first['clock_out'], first['break_minutes']) == ('09:00', '18:00', 75)
        assert first['note'] == 'メモ'
        # 時間 → 分: 6h=360分, 1.75h=105分
        assert first['projects'] == [{'code': 'PJ-A', 'minutes': 360}, {'code': 'PJ-B', 'minutes': 105}]
        assert parsed['attendance'][1]['projects'] == []


# ─────────────────────────────────────────────────────────────────────────────
# ▌ プレビュー API
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestWorksheetPreviewAPI:
    def test_unauthenticated_returns_401(self, api_client):
        res = api_client.post(PREVIEW_URL, {'file': make_worksheet()}, format='multipart')
        assert res.status_code == status.HTTP_401_UNAUTHORIZED

    def test_requires_xlsx(self, auth_client):
        f = io.BytesIO(b'a,b')
        f.name = 'x.csv'
        res = auth_client.post(PREVIEW_URL, {'file': f}, format='multipart')
        assert res.status_code == status.HTTP_400_BAD_REQUEST

    def test_preview_does_not_write(self, auth_client):
        res = auth_client.post(PREVIEW_URL, {'file': make_worksheet()}, format='multipart')
        assert res.status_code == status.HTTP_200_OK
        assert [p['status'] for p in res.data['projects']] == ['new', 'new']
        assert [a['status'] for a in res.data['attendance']] == ['new', 'new']
        # プレビューだけでは何も登録されない
        assert Project.objects.count() == 0
        assert AttendanceRecord.objects.count() == 0

    def test_manager_name_matching(self, auth_client):
        umeda = EmployeeFactory(last_name='梅田', first_name='一郎')
        # 「柏」が 2 人いる → 自動では決められない（ambiguous）
        EmployeeFactory(last_name='柏', first_name='祐樹')
        EmployeeFactory(last_name='柏', first_name='次郎')

        res = auth_client.post(PREVIEW_URL, {'file': make_worksheet()}, format='multipart')
        primary, secondary = res.data['projects'][0]['managers']
        assert primary['match'] == 'matched'
        assert primary['employee_id'] == str(umeda.id)
        assert secondary['match'] == 'ambiguous'
        assert secondary['employee_id'] is None
        assert len(secondary['candidates']) == 2

    def test_status_of_existing_data(self, auth_client):
        ProjectFactory(code='PJ-A', name='Ａ業務')      # 同じ名前 → same
        ProjectFactory(code='PJ-B', name='旧名称')      # 名前が違う → update
        res = auth_client.post(PREVIEW_URL, {'file': make_worksheet()}, format='multipart')
        assert [p['status'] for p in res.data['projects']] == ['same', 'update']
        assert res.data['projects'][1]['existing_name'] == '旧名称'


# ─────────────────────────────────────────────────────────────────────────────
# ▌ 登録 API
# ─────────────────────────────────────────────────────────────────────────────

@pytest.mark.django_db
class TestWorksheetCommitAPI:
    def _payload(self, auth_client):
        """プレビュー結果を、確認画面で「全てチェック」した状態の送信データに変換する"""
        preview = auth_client.post(PREVIEW_URL, {'file': make_worksheet()}, format='multipart').data
        return {
            'projects': [
                {
                    'code': p['code'], 'name': p['name'],
                    'managers': [
                        {'employee_id': m['employee_id'], 'role': m['role']}
                        for m in p['managers'] if m['employee_id']
                    ],
                }
                for p in preview['projects']
            ],
            'attendance': [
                {k: a[k] for k in ('date', 'clock_in', 'clock_out', 'break_minutes', 'note', 'projects')}
                for a in preview['attendance']
            ],
        }

    def test_commit_all(self, auth_client, employee_user):
        umeda = EmployeeFactory(last_name='梅田', first_name='一郎')
        kashiwa = EmployeeFactory(last_name='柏', first_name='祐樹')

        res = auth_client.post(COMMIT_URL, self._payload(auth_client), format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['projects_created'] == 2
        assert res.data['managers_registered'] == 2
        assert res.data['attendance_created'] == 2

        project = Project.objects.get(code='PJ-A')
        roles = {pm.employee_id: pm.role for pm in ProjectManager.objects.filter(project=project)}
        assert roles == {umeda.id: 'primary', kashiwa.id: 'secondary'}

        record = AttendanceRecord.objects.get(employee=employee_user, date='2026-04-01')
        assert record.clock_in == time(9, 0)
        assert record.break_minutes == 75
        minutes = {pr.project.code: pr.minutes for pr in record.project_records.all()}
        assert minutes == {'PJ-A': 360, 'PJ-B': 105}

    def test_unchecked_items_are_not_registered(self, auth_client, employee_user):
        """チェックを外した（＝送信しなかった）項目は登録されない"""
        payload = self._payload(auth_client)
        payload['projects'] = [p for p in payload['projects'] if p['code'] == 'PJ-A']   # PJ-B を外す
        payload['attendance'] = payload['attendance'][:1]                              # 4/2 を外す

        res = auth_client.post(COMMIT_URL, payload, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert list(Project.objects.values_list('code', flat=True)) == ['PJ-A']
        assert AttendanceRecord.objects.filter(employee=employee_user).count() == 1
        # 未登録の PJ-B の作業時間は登録されず、警告で知らせる
        record = AttendanceRecord.objects.get(employee=employee_user, date='2026-04-01')
        assert [pr.project.code for pr in record.project_records.all()] == ['PJ-A']
        assert any('PJ-B' in w for w in res.data['warnings'])

    def test_commit_twice_updates(self, auth_client, employee_user):
        """同じ作業表を 2 回登録しても重複せず、2 回目は更新になる"""
        payload = self._payload(auth_client)
        auth_client.post(COMMIT_URL, payload, format='json')
        res = auth_client.post(COMMIT_URL, payload, format='json')
        assert res.status_code == status.HTTP_200_OK
        assert res.data['projects_updated'] == 2
        assert res.data['attendance_updated'] == 2
        assert Project.objects.count() == 2
        assert AttendanceProjectRecord.objects.count() == 2

        # 登録後にもう一度プレビューすると「変更なし」になる
        preview = auth_client.post(PREVIEW_URL, {'file': make_worksheet()}, format='multipart').data
        assert [a['status'] for a in preview['attendance']] == ['same', 'same']

    def test_restores_soft_deleted_project(self, auth_client):
        """論理削除済みの件番を再登録しても一意制約エラーにならず、復活する"""
        ProjectFactory(code='PJ-A', name='Ａ業務').soft_delete()
        res = auth_client.post(COMMIT_URL, self._payload(auth_client), format='json')
        assert res.status_code == status.HTTP_200_OK
        assert Project.objects.filter(code='PJ-A').exists()

    def test_invalid_manager_is_rejected(self, auth_client):
        payload = {'projects': [{
            'code': 'PJ-X', 'name': 'X',
            'managers': [{'employee_id': '00000000-0000-0000-0000-000000000000', 'role': 'primary'}],
        }]}
        res = auth_client.post(COMMIT_URL, payload, format='json')
        assert res.status_code == status.HTTP_400_BAD_REQUEST
        assert not Project.objects.filter(code='PJ-X').exists()
