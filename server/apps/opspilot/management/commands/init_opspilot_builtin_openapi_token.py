"""初始化 OpsPilot 内置 OpenAPI 系统令牌。明文不打印。"""

from django.core.management.base import BaseCommand, CommandError

from apps.opspilot.services.builtin_openapi_token import BuiltinOpenApiTokenError, sync_builtin_openapi_token


class Command(BaseCommand):
    help = "按 SECRET_KEY 派生 OpsPilot 内置系统令牌，并写入哈希和指定接口范围"

    def handle(self, *args, **options):
        try:
            result = sync_builtin_openapi_token()
        except BuiltinOpenApiTokenError as exc:
            raise CommandError(str(exc)) from exc
        self.stdout.write(result)
