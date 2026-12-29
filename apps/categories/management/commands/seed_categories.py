from django.core.management.base import BaseCommand
from django.db import transaction

from apps.categories.models import Category


DEFAULT_CATEGORIES = [
    {
        "category_name_en": "Roads and Footpaths",
        "category_name_ne": "सडक र पैदलमार्ग",
        "description_en": (
            "Potholes, broken paving, and damaged pedestrian walkways."
        ),
        "description_ne": "खाल्डाखुल्डी, भत्किएको पेभिङ र क्षतिग्रस्त पैदलमार्ग।",
    },
    {
        "category_name_en": "Waste Management",
        "category_name_ne": "फोहोरमैला व्यवस्थापन",
        "description_en": (
            "Uncollected garbage, overflowing bins, and illegal dumping."
        ),
        "description_ne": (
            "नउठाइएको फोहोर, भरिएका डस्टबिन र अवैध रूपमा फालिएको फोहोर।"
        ),
    },
    {
        "category_name_en": "Water Supply",
        "category_name_ne": "खानेपानी आपूर्ति",
        "description_en": (
            "Leaking main pipes, damaged public taps, and supply disruptions."
        ),
        "description_ne": (
            "चुहिने मुख्य पाइप, बिग्रिएका सार्वजनिक धारा र आपूर्तिमा अवरोध।"
        ),
    },
    {
        "category_name_en": "Drainage and Sewage",
        "category_name_ne": "ढल तथा पानी निकास",
        "description_en": (
            "Blocked storm drains, open manholes, and waterlogging."
        ),
        "description_ne": "बन्द भएका पानी निकास, खुला म्यानहोल र जलजमाव।",
    },
    {
        "category_name_en": "Streetlights",
        "category_name_ne": "सडक बत्ती",
        "description_en": (
            "Non-working street lamps, damaged poles, and dark intersections."
        ),
        "description_ne": "नबल्ने सडक बत्ती, बिग्रिएका पोल र अँध्यारा चोकहरू।",
    },
    {
        "category_name_en": "Public Infrastructure",
        "category_name_ne": "सार्वजनिक पूर्वाधार",
        "description_en": (
            "Parks, public shelters, signage, and neighbourhood stone spouts."
        ),
        "description_ne": (
            "पार्क, सार्वजनिक प्रतीक्षालय, सङ्केत चिन्ह र टोलका ढुङ्गेधारा।"
        ),
    },
    {
        # Listed last, after the specific categories.
        "category_name_en": "Others",
        "category_name_ne": "अन्य",
        "description_en": "Problems that do not fit any other category.",
        "description_ne": "अन्य कुनै प्रकारमा नपर्ने समस्याहरू।",
        "display_order": 100,
    },
]


class Command(BaseCommand):
    help = (
        "Add the default issue categories. Existing categories are never "
        "changed or removed, so the command is safe to run more than once."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview changes without saving them.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        created = 0
        existing = 0

        with transaction.atomic():
            for category_data in DEFAULT_CATEGORIES:
                # Match on the English name only, so a category that an
                # administrator has since edited keeps its changes.
                _, was_created = Category.objects.get_or_create(
                    category_name_en=category_data["category_name_en"],
                    defaults=category_data,
                )

                if was_created:
                    created += 1
                else:
                    existing += 1

            if dry_run:
                transaction.set_rollback(True)

        if dry_run:
            self.stdout.write(
                self.style.WARNING(
                    "DRY RUN: No database changes were saved."
                )
            )
        else:
            self.stdout.write(
                self.style.SUCCESS(
                    "Issue categories seeded successfully."
                )
            )

        self.stdout.write("")
        self.stdout.write("Categories:")
        self.stdout.write(f"  Created: {created}")
        self.stdout.write(f"  Existing: {existing}")
