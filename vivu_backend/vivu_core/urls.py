"""
URL configuration for Vi Vu project.
"""
from django.contrib import admin
from django.urls import path, include
from apps.users import workspaces
from django.contrib.auth import views as auth_views
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic import TemplateView
from drf_spectacular.views import (
    SpectacularAPIView,
    SpectacularRedocView,
    SpectacularSwaggerView,
)
from .views import serve_logo
from apps.analytics import ai_ops_views
from apps.api import views as api_views
from apps.users.views import PlaceSearchView, PlaceDetailView

urlpatterns = [
    path('about/', TemplateView.as_view(template_name='site_info.html', extra_context={'info': 'about', 'title': 'Giới thiệu Vi Vu'}), name='site-about'),
    path('terms/', TemplateView.as_view(template_name='site_info.html', extra_context={'info': 'terms', 'title': 'Điều khoản sử dụng'}), name='site-terms'),
    path('privacy/', TemplateView.as_view(template_name='site_info.html', extra_context={'info': 'privacy', 'title': 'Chính sách quyền riêng tư'}), name='site-privacy'),
    path('feedback/', TemplateView.as_view(template_name='site_info.html', extra_context={'info': 'feedback', 'title': 'Liên hệ & góp ý'}), name='site-feedback'),
    path('data-licenses/', TemplateView.as_view(template_name='site_info.html', extra_context={'info': 'licenses', 'title': 'Giấy phép & nguồn dữ liệu'}), name='site-data-licenses'),
    path('planner', TemplateView.as_view(template_name='travel_plan.html'), name='planner'),
    path('explore', workspaces.explore, name='explore'),
    path('trips', workspaces.trips, name='trips'),
    path('assistant', workspaces.chat_workspace, name='assistant'),
    # Home page - TripAppia-inspired design
    path('', TemplateView.as_view(template_name='index.html'), name='home'),
    
    # Travel Plan Workflow - 4 Steps
    path('travel-plan/', TemplateView.as_view(template_name='travel_plan.html'), name='travel-plan'),
    
    # AI Chat Assistant
    path('ai-chat/', workspaces.chat_workspace, name='ai-chat'),
    
    # Place search
    path('places/search/', workspaces.explore, name='place_search'),
    path('places/explore-data/', workspaces.explore_data, name='explore-data'),
    path('places/<int:pk>/action/<slug:action>/', workspaces.place_action, name='place-action'),
    path('places/<int:pk>/report-issue/', workspaces.report_place_issue, name='place-report-issue'),
    path('trips/shared/<int:pk>/', workspaces.trip_detail, {'shared': True}, name='trip-share'),
    path('places/<int:id>/', PlaceDetailView.as_view(), name='place_detail'),
    
    # Logo - Direct serve
    path('logo.png', serve_logo, name='logo'),
    
    # Technology Pages
    path('tech-django', TemplateView.as_view(template_name='tech-django.html'), name='tech-django'),
    path('tech-langchain', TemplateView.as_view(template_name='tech-langchain.html'), name='tech-langchain'),
    path('tech-gpt4', TemplateView.as_view(template_name='tech-gpt4.html'), name='tech-gpt4'),
    path('tech-chromadb', TemplateView.as_view(template_name='tech-chromadb.html'), name='tech-chromadb'),
    path('tech-multi-agent', TemplateView.as_view(template_name='tech-multi-agent.html'), name='tech-multi-agent'),
    
    # Authentication (login/logout) - templates/registration/
    path('accounts/login/', auth_views.LoginView.as_view(template_name='registration/login.html', redirect_authenticated_user=True), name='login'),
    path('accounts/logout/', auth_views.LogoutView.as_view(next_page='/'), name='logout'),
    
    # Staff-only AI Operations Dashboard & APIs (must precede admin/)
    path('admin/ai-ops/', ai_ops_views.ai_ops_dashboard, name='admin-ai-ops'),
    path('api/admin/ai-ops/summary/', ai_ops_views.AIOpsSummaryView.as_view(), name='api-admin-ai-ops-summary'),
    path('api/admin/ai-ops/logs/', ai_ops_views.AIOpsLogsView.as_view(), name='api-admin-ai-ops-logs'),
    path('api/admin/ai-ops/benchmark/', ai_ops_views.AIOpsBenchmarkView.as_view(), name='api-admin-ai-ops-benchmark'),

    # Admin
    path('admin/', admin.site.urls),
    path('accounts/', include('apps.users.urls')),
    
    # Places
    path('places/', include('apps.places.urls')),
    
    # API v1
    path('api/v1/', include('apps.api.urls')),
    path('api/trips/<int:trip_id>/optimize-route/', api_views.OptimizeTripRouteView.as_view(), name='api-trip-optimize-route'),
    
    # API Documentation
    path('api/schema/', SpectacularAPIView.as_view(), name='schema'),
    path('api/schema/swagger-ui/', SpectacularSwaggerView.as_view(url_name='schema'), name='swagger-ui'),
    path('api/schema/redoc/', SpectacularRedocView.as_view(url_name='schema'), name='redoc'),
]

# Serve static and media files in development
if settings.DEBUG:
    # Serve static files from STATICFILES_DIRS
    import os
    for directory in settings.STATICFILES_DIRS:
        urlpatterns += static(settings.STATIC_URL, document_root=directory)
    # Serve media files
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)

