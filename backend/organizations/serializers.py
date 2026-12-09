from rest_framework import serializers


class StringField(serializers.CharField):
    """JSON 문자열만 받는다(숫자나 null을 문자열로 바꿔 받지 않는다)."""

    def to_internal_value(self, data):
        if not isinstance(data, str):
            self.fail("invalid")
        return super().to_internal_value(data)


class LoginSerializer(serializers.Serializer):
    username = StringField(max_length=150)
    password = StringField(trim_whitespace=False, write_only=True)


class DemoLoginSerializer(serializers.Serializer):
    # 체험 계정 식별자는 체험 계정의 username이다(모양은 API 명세서에 TBD였다).
    account = StringField(max_length=150)
