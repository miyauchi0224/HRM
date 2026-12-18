from django.contrib import admin
from .models import BalanceItem, FinanceEntry


@admin.register(FinanceEntry)
class FinanceEntryAdmin(admin.ModelAdmin):
    list_display = ('date', 'category', 'subject', 'amount', 'counterparty')
    list_filter = ('category',)
    search_fields = ('subject', 'counterparty', 'description')


@admin.register(BalanceItem)
class BalanceItemAdmin(admin.ModelAdmin):
    list_display = ('year', 'month', 'category', 'name', 'amount')
    list_filter = ('category', 'year')
    search_fields = ('name',)
