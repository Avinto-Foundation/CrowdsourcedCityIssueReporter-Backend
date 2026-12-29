from django.db import models


class Category(models.Model):
    category_name_en = models.CharField(max_length=100)
    category_name_ne = models.CharField(max_length=100)
    description_en = models.TextField()
    description_ne = models.TextField()
    is_active = models.BooleanField(default=True)
    # Lists sort by this first, then by English name. Most categories keep
    # 0; a catch-all such as "Others" uses a higher number to come last.
    display_order = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['display_order', 'category_name_en']

    def __str__(self):
        return self.category_name_en
