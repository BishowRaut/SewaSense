from django.urls import include, path


app_name = "accounts"

urlpatterns = [
    path(
        "",
        include(("accounts.public_urls", "public"), namespace="public"),
    ),
    path(
        "",
        include(("accounts.customer_urls", "customer"), namespace="customer"),
    ),
    path(
        "",
        include(("accounts.provider_urls", "provider"), namespace="provider"),
    ),
    path(
        "",
        include(
            ("accounts.admin_urls", "admin_dashboard"),
            namespace="admin_dashboard",
        ),
    ),
]
