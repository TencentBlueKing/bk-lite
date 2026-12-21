from django.contrib import admin
from django.urls import re_path
from rest_framework import routers

from apps.console_mgmt import views
from apps.console_mgmt.viewsets import NotificationViewSet, UserAppSetViewSet, UserPreferenceViewSet

admin.site.site_title = "Console Management"
admin.site.site_header = admin.site.site_title
router = routers.DefaultRouter()
router.register(r"notifications", NotificationViewSet, basename="notification")
router.register(r"user_app_sets", UserAppSetViewSet, basename="user_app_set")
router.register(r"user_preferences", UserPreferenceViewSet, basename="user_preference")
urlpatterns = [
    re_path(r"init_user_set/", views.init_user_set),
    re_path(r"update_user_base_info/", views.update_user_base_info),
    re_path(r"validate_pwd/", views.validate_pwd),
    re_path(r"validate_email_code/", views.validate_email_code),
    re_path(r"send_email_code/", views.send_email_code),
    re_path(r"get_user_info/", views.get_user_info),
    re_path(r"unbind_otp/", views.unbind_otp),
    re_path(r"reset_pwd/", views.reset_pwd),
]
urlpatterns += router.urls
