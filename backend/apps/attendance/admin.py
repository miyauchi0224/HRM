from django.contrib import admin
from .models import (
    Project, AttendanceRecord, AttendanceProjectRecord, AttendanceModRequest,
    MonthlyClosing, EmployeeHourlyRate,
)


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display  = ['code', 'name', 'is_active', 'start_date', 'end_date']
    list_filter   = ['is_active']
    search_fields = ['code', 'name']


class AttendanceProjectRecordInline(admin.TabularInline):
    model  = AttendanceProjectRecord
    extra  = 0
    fields = ['project', 'minutes']


@admin.register(AttendanceRecord)
class AttendanceRecordAdmin(admin.ModelAdmin):
    list_display  = ['employee', 'date', 'clock_in', 'clock_out', 'status']
    list_filter   = ['status', 'date']
    search_fields = ['employee__last_name', 'employee__first_name']
    date_hierarchy = 'date'
    inlines       = [AttendanceProjectRecordInline]


@admin.register(AttendanceModRequest)
class AttendanceModRequestAdmin(admin.ModelAdmin):
    list_display  = ['applicant', 'attendance', 'status', 'created_at']
    list_filter   = ['status']


@admin.register(MonthlyClosing)
class MonthlyClosingAdmin(admin.ModelAdmin):
    """勤怠月締め（申請・承認の状態）"""
    list_display  = ['employee', 'year', 'month', 'status', 'submitted_at', 'approver', 'approved_at']
    list_filter   = ['status', 'year', 'month']
    search_fields = ['employee__last_name', 'employee__first_name']


@admin.register(EmployeeHourlyRate)
class EmployeeHourlyRateAdmin(admin.ModelAdmin):
    """社員の時間単価（プロジェクト原価計算用）"""
    list_display  = ['employee', 'hourly_rate', 'valid_from', 'note']
    search_fields = ['employee__last_name', 'employee__first_name']
