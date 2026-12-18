from rest_framework import serializers
from .models import BalanceItem, FinanceEntry


class FinanceEntrySerializer(serializers.ModelSerializer):
    category_label = serializers.CharField(source='get_category_display', read_only=True)

    class Meta:
        model = FinanceEntry
        fields = ['id', 'date', 'category', 'category_label', 'subject', 'amount',
                  'counterparty', 'description', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']


class BalanceItemSerializer(serializers.ModelSerializer):
    category_label = serializers.CharField(source='get_category_display', read_only=True)

    class Meta:
        model = BalanceItem
        fields = ['id', 'year', 'month', 'category', 'category_label', 'name', 'amount',
                  'note', 'created_at', 'updated_at']
        read_only_fields = ['id', 'created_at', 'updated_at']

    def validate(self, attrs):
        """同じ「年月・区分・名称」の残高が二重に登録されるのを防ぐ（集計が二重計上になるため）"""
        # PATCH（一部更新）では送られてこない項目があるので、既存の値で補う
        def value(field):
            return attrs.get(field, getattr(self.instance, field, None))

        duplicated = BalanceItem.objects.filter(
            year=value('year'), month=value('month'),
            category=value('category'), name=value('name'),
        )
        if self.instance:
            duplicated = duplicated.exclude(pk=self.instance.pk)
        if duplicated.exists():
            raise serializers.ValidationError(
                'この年月・区分・名称の残高は既に登録されています。既存の行を編集してください。')
        return attrs
