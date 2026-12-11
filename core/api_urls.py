from django.urls import path

from . import views


urlpatterns = [
    path("intake/telegram/", views.telegram_intake_api, name="telegram_intake_api"),
    path("chat/incoming/", views.telegram_chat_incoming_api, name="telegram_chat_incoming_api"),
    path("chat/threads/", views.telegram_chat_threads_api, name="telegram_chat_threads_api"),
    path("intake/telegram/summary/", views.telegram_intake_summary_api, name="telegram_intake_summary_api"),
    path("dashboard/requests/", views.dashboard_requests_api, name="dashboard_requests_api"),
    path("dashboard/requests/reveal/", views.dashboard_request_reveal_api, name="dashboard_request_reveal_api"),
    path("notifications/state/", views.notification_state_api, name="notification_state_api"),
    path("notifications/requests/", views.request_notifications_api, name="request_notifications_api"),
    path("presence/heartbeat/", views.user_presence_heartbeat_api, name="user_presence_heartbeat_api"),
    path("presence/state/", views.user_presence_state_api, name="user_presence_state_api"),
    path("people-import/<int:pk>/", views.people_import_job_state_api, name="people_import_job_state_api"),
    path("react/bootstrap/", views.react_bootstrap_api, name="react_bootstrap_api"),
    path("react/search/", views.react_global_search_api, name="react_global_search_api"),
    path("react/quote/", views.react_quote_api, name="react_quote_api"),
    path("react/favorites/platform/<int:pk>/", views.react_platform_favorite_api, name="react_platform_favorite_api"),
    path("react/public/", views.react_public_api, name="react_public_api"),
    path("react/captcha/", views.react_captcha_api, name="react_captcha_api"),
    path("react/login/", views.react_login_api, name="react_login_api"),
    path("react/password-reset/", views.react_password_reset_request_api, name="react_password_reset_request_api"),
    path("react/password-reset/email/", views.react_password_reset_email_api, name="react_password_reset_email_api"),
    path("password-reset/telegram/", views.telegram_password_reset_complete_api, name="telegram_password_reset_complete_api"),
    path("telegram-link/complete/", views.telegram_profile_link_complete_api, name="telegram_profile_link_complete_api"),
    path("react/directories/<str:section>/", views.react_directory_api, name="react_directory_api"),
    path("public/stations/", views.public_stations_api, name="public_stations_api"),
    path("public/positions/", views.public_positions_api, name="public_positions_api"),
    path("public/platforms/", views.public_platforms_api, name="public_platforms_api"),
    path("public/web-platforms/", views.public_web_platforms_api, name="public_web_platforms_api"),
    path("public/weather/", views.public_weather_api, name="public_weather_api"),
    path("public/weather/forecast/", views.public_weather_forecast_api, name="public_weather_forecast_api"),
    path("public/subscription-channels/", views.public_subscription_channels_api, name="public_subscription_channels_api"),
    path("mobile/config/", views.mobile_config_api, name="mobile_config_api"),
]
