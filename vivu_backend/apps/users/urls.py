from django.urls import path
from . import workspaces
from .views import (SignupView, ProfileView, CustomPasswordChangeView, 
                    SearchHistoryView, UserItinerariesView, PlaceSearchView)

urlpatterns = [
    path('signup/', SignupView.as_view(), name='signup'),
    path('profile/', ProfileView.as_view(), name='profile'),
    path('change-password/', CustomPasswordChangeView.as_view(), name='change_password'),
    path('search-history/', SearchHistoryView.as_view(), name='search_history'),
    path('itineraries/', workspaces.trips, name='itineraries'),
    path('itineraries/new/', workspaces.manual_trip, name='manual-trip'),
    path('itineraries/<int:pk>/', workspaces.trip_detail, name='trip-detail'),
    path('itineraries/<int:pk>/edit/', workspaces.manual_trip, name='trip-edit'),
    path('itineraries/<int:pk>/action/<slug:action>/', workspaces.trip_action, name='trip-action'),
    path('hub/<slug:section>/', workspaces.account_hub, name='hub'),
]

# Place search - separate namespace
place_search_patterns = [
    path('search/', PlaceSearchView.as_view(), name='place_search'),
]


