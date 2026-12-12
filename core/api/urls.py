from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AccessViewSet,
    AgendaAvailabilityView,
    AgendaBookingView,
    BusinessProfileView,
    ClientImageDetailView,
    ClientImagesView,
    ClientMeasurementsView,
    ClientViewSet,
    CurrentUserView,
    MeasurementDetailView,
    NotificationLogViewSet,
    ObtainProfileAuthToken,
    ProfileViewSet,
    RoleViewSet,
    RouteViewSet,
    TrainerViewSet,
    TrainerScheduleViewSet,
    TrainingSessionViewSet,
)


router = DefaultRouter()
router.register('roles', RoleViewSet, basename='api-role')
router.register('profiles', ProfileViewSet, basename='api-profile')
router.register('routes', RouteViewSet, basename='api-route')
router.register('accesses', AccessViewSet, basename='api-access')
router.register('trainers', TrainerViewSet, basename='api-trainer')
router.register('clients', ClientViewSet, basename='api-client')
router.register('trainer-schedules', TrainerScheduleViewSet, basename='api-trainer-schedule')
router.register('training-sessions', TrainingSessionViewSet, basename='api-training-session')
router.register('notification-logs', NotificationLogViewSet, basename='api-notification-log')


urlpatterns = [
    path('auth/token/', ObtainProfileAuthToken.as_view(), name='api-token-auth'),
    path('auth/me/', CurrentUserView.as_view(), name='api-auth-me'),
    path('business-profile/', BusinessProfileView.as_view(), name='api-business-profile'),
    path(
        'clients/<int:client_id>/measurements/',
        ClientMeasurementsView.as_view(),
        name='api-client-measurements',
    ),
    path('measurements/<int:pk>/', MeasurementDetailView.as_view(), name='api-measurement-detail'),
    path(
        'clients/<int:client_id>/images/',
        ClientImagesView.as_view(),
        name='api-client-images',
    ),
    path('client-images/<int:pk>/', ClientImageDetailView.as_view(), name='api-client-image-detail'),
    path('agenda/availability/', AgendaAvailabilityView.as_view(), name='api-agenda-availability'),
    path('agenda/bookings/', AgendaBookingView.as_view(), name='api-agenda-booking'),
    path('', include(router.urls)),
]
