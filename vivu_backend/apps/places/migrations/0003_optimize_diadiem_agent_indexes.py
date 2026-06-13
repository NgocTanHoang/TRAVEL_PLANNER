from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("places", "0002_remove_pending_submission_models"),
    ]

    operations = [
        migrations.RemoveIndex(
            model_name="diadiem",
            name="DIADIEM_maTinhT_58a390_idx",
        ),
        migrations.RemoveIndex(
            model_name="diadiem",
            name="DIADIEM_danhGia_14da23_idx",
        ),
        migrations.RemoveIndex(
            model_name="diadiem",
            name="DIADIEM_trangTh_290f7b_idx",
        ),
        migrations.AddIndex(
            model_name="diadiem",
            index=models.Index(
                fields=["maTinhThanh", "loaiDiaDiem", "trangThai"],
                name="idx_diadiem_search_core",
            ),
        ),
        migrations.AddIndex(
            model_name="diadiem",
            index=models.Index(
                fields=["maTinhThanh", "trangThai"],
                name="idx_diadiem_province_status",
            ),
        ),
        migrations.AddIndex(
            model_name="diadiem",
            index=models.Index(
                fields=["-danhGiaTrungBinh"],
                name="idx_diadiem_rating_desc",
            ),
        ),
        migrations.AddIndex(
            model_name="diadiem",
            index=models.Index(
                fields=["trangThai"],
                name="idx_diadiem_status",
            ),
        ),
    ]
