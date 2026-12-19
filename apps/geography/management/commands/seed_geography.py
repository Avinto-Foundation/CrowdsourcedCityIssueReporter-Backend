
from django.core.management.base import BaseCommand
from django.db import transaction

from apps.geography.models import District, Municipality, Ward


GEOGRAPHY_DATA = [
    {
        "district": "Kathmandu",
        "district_ne": "काठमाडौं",
        "municipalities": [
            ("Budhanilkantha Municipality", "बुढानिलकण्ठ नगरपालिका", 13),
            ("Chandragiri Municipality", "चन्द्रागिरी नगरपालिका", 15),
            ("Dakshinkali Municipality", "दक्षिणकाली नगरपालिका", 9),
            ("Gokarneshwor Municipality", "गोकर्णेश्वर नगरपालिका", 9),
            ("Kageshwori Manohara Municipality", "कागेश्वरी मनोहरा नगरपालिका", 9),
            ("Kathmandu Metropolitan City", "काठमाडौं महानगरपालिका", 32),
            ("Kirtipur Municipality", "कीर्तिपुर नगरपालिका", 10),
            ("Nagarjun Municipality", "नागार्जुन नगरपालिका", 10),
            ("Shankharapur Municipality", "शङ्खरापुर नगरपालिका", 9),
            ("Tarakeshwor Municipality", "तारकेश्वर नगरपालिका", 11),
            ("Tokha Municipality", "टोखा नगरपालिका", 11),
        ],
    },
    {
        "district": "Lalitpur",
        "district_ne": "ललितपुर",
        "municipalities": [
            ("Bagmati Rural Municipality", "बागमती गाउँपालिका", 7),
            ("Godawari Municipality", "गोदावरी नगरपालिका", 14),
            ("Konjyosom Rural Municipality", "कोन्ज्योसोम गाउँपालिका", 5),
            ("Lalitpur Metropolitan City", "ललितपुर महानगरपालिका", 29),
            ("Mahalaxmi Municipality", "महालक्ष्मी नगरपालिका", 10),
            ("Mahankal Rural Municipality", "महाङ्काल गाउँपालिका", 6),
        ],
    },
    {
        "district": "Bhaktapur",
        "district_ne": "भक्तपुर",
        "municipalities": [
            ("Bhaktapur Municipality", "भक्तपुर नगरपालिका", 10),
            ("Changunarayan Municipality", "चाँगुनारायण नगरपालिका", 9),
            ("Madhyapur Thimi Municipality", "मध्यपुर थिमी नगरपालिका", 9),
            ("Suryabinayak Municipality", "सूर्यविनायक नगरपालिका", 10),
        ],
    },
]


class Command(BaseCommand):
    help = "Populate Kathmandu Valley districts, municipalities and wards."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview changes without saving them.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]

        counts = {
            "districts_created": 0,
            "districts_existing": 0,
            "municipalities_created": 0,
            "municipalities_existing": 0,
            "wards_created": 0,
            "wards_existing": 0,
        }

        with transaction.atomic():
            for district_data in GEOGRAPHY_DATA:
                district, district_created = District.objects.update_or_create(
                    district_name=district_data["district"],
                    defaults={
                        "district_name_ne": district_data["district_ne"],
                    },
                )

                if district_created:
                    counts["districts_created"] += 1
                else:
                    counts["districts_existing"] += 1

                for name_en, name_ne, ward_count in district_data["municipalities"]:
                    municipality, municipality_created = (
                        Municipality.objects.update_or_create(
                            district=district,
                            municipality_name=name_en,
                            defaults={
                                "municipality_name_ne": name_ne,
                            },
                        )
                    )

                    if municipality_created:
                        counts["municipalities_created"] += 1
                    else:
                        counts["municipalities_existing"] += 1

                    for ward_number in range(1, ward_count + 1):
                        _, ward_created = Ward.objects.get_or_create(
                            municipality=municipality,
                            ward_number=ward_number,
                        )

                        if ward_created:
                            counts["wards_created"] += 1
                        else:
                            counts["wards_existing"] += 1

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
                    "Geography data seeded successfully."
                )
            )

        self.stdout.write("")
        self.stdout.write("Districts:")
        self.stdout.write(f"  Created: {counts['districts_created']}")
        self.stdout.write(f"  Existing: {counts['districts_existing']}")

        self.stdout.write("Municipalities:")
        self.stdout.write(f"  Created: {counts['municipalities_created']}")
        self.stdout.write(f"  Existing: {counts['municipalities_existing']}")

        self.stdout.write("Wards:")
        self.stdout.write(f"  Created: {counts['wards_created']}")
        self.stdout.write(f"  Existing: {counts['wards_existing']}")
