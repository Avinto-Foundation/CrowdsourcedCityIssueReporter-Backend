from rest_framework import serializers

from .models import Category


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = [
            'id',
            'category_name_en',
            'category_name_ne',
            'description_en',
            'description_ne',
            'is_active',
            'display_order',
            'created_at',
        ]
        read_only_fields = [
            'id',
            'created_at',
        ]
