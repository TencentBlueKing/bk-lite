from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("itsm", "0034_remove_chat_and_business_objects")]

    operations = [
        migrations.AddIndex(
            model_name="ticket",
            index=models.Index(
                fields=["domain", "status", "workflow", "-id"],
                include=["title", "sn"],
                name="itsm_ticket_search_cover_idx",
            ),
        ),
    ]
