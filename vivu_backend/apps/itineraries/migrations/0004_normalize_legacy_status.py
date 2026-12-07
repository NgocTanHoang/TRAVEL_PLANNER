from django.db import migrations


def normalize_active(apps, schema_editor):
    apps.get_model('itineraries', 'LichTrinh').objects.using(
        schema_editor.connection.alias
    ).filter(trangThai='active').update(trangThai='draft')


class Migration(migrations.Migration):
    dependencies = [('itineraries', '0003_consolidate_ai_and_pending_layers')]
    # Reversal cannot distinguish migrated drafts from newly created drafts.
    operations = [migrations.RunPython(normalize_active, migrations.RunPython.noop)]
