from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('places', '0003_optimize_diadiem_agent_indexes')]

    operations = [
        migrations.AddField(
            model_name='diadiem', name='osm_source_id',
            field=models.CharField(blank=True, max_length=32, null=True, unique=True),
        ),
        migrations.AlterField(
            model_name='diadiem', name='gioMoCua',
            field=models.CharField(blank=True, db_column='gioMoCua', max_length=255, verbose_name='giờ mở cửa'),
        ),
        migrations.AlterField(
            model_name='diadiem', name='gioDongCua',
            field=models.CharField(blank=True, db_column='gioDongCua', max_length=255, verbose_name='giờ đóng cửa'),
        ),
    ]
