from django.conf import settings


def map_config(request):
    """Expose optional non-secret map tile configuration to templates."""
    return {"GEOAPIFY_API_KEY": getattr(settings, "GEOAPIFY_API_KEY", "")}
