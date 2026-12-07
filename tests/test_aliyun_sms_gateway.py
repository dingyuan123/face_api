"""阿里云短信适配器异常诊断日志测试。"""

from __future__ import annotations

import logging
from types import SimpleNamespace

import pytest
from django.test import override_settings

from backend.integrations.sms.aliyun import (
    AliyunSmsGateway,
    _endpoint_host,
    _exception_context,
)
from backend.integrations.sms.contracts import (
    SmsProviderError,
    SmsProviderUnavailable,
    SmsSendResult,
)


class _FakeRequest:
    def __init__(self, **kwargs) -> None:
        self.kwargs = kwargs


class _FakeModels:
    SendSmsRequest = _FakeRequest


class _FakeSdkError(Exception):
    def __init__(self) -> None:
        super().__init__("connection failed for 13800009999 code=123456")
        self.inner_exception = SimpleNamespace(
            request_id="acs-request-id-123",
            code="Throttling",
            status_code=429,
            data={"RequestId": "acs-request-id-123", "Code": "Throttling"},
            http_response=SimpleNamespace(headers={"X-Acs-Request-Id": "acs-request-id-123"}),
        )


def test_exception_context_extracts_request_id_without_sensitive_text() -> None:
    context = _exception_context(_FakeSdkError())

    assert context["error_type"] == "_FakeSdkError"
    assert context["inner_error_type"] == "SimpleNamespace"
    assert context["provider_request_id"] == "acs-request-id-123"
    assert context["provider_code"] == "Throttling"
    assert context["provider_status_code"] == 429
    assert "13800009999" not in str(context)
    assert "123456" not in str(context)


def test_network_failure_logs_provider_request_id(caplog: pytest.LogCaptureFixture) -> None:
    class FakeClient:
        def send_sms(self, request):
            raise _FakeSdkError()

    gateway = AliyunSmsGateway.__new__(AliyunSmsGateway)
    gateway.models = _FakeModels()
    gateway.client = FakeClient()

    with caplog.at_level(logging.WARNING, logger="jianmianliao.sms.aliyun"):
        with pytest.raises(SmsProviderUnavailable):
            gateway.send_sms(phone="13800009999", code="123456")

    record = next(item for item in caplog.records if item.getMessage() == "阿里云短信请求失败")
    assert record.provider_request_id == "acs-request-id-123"
    assert record.provider_code == "Throttling"
    assert record.provider_status_code == 429
    assert "13800009999" not in caplog.text
    assert "123456" not in caplog.text


def test_exception_context_classifies_non_json_response_location() -> None:
    try:
        raise RuntimeError('Failed to parse the value as json format, Value: "<html>503</html>".')
    except RuntimeError as exc:
        sdk_error = _FakeSdkError()
        sdk_error.inner_exception = exc

    context = _exception_context(sdk_error)

    assert context["inner_error_type"] == "RuntimeError"
    assert context["inner_error_category"] == "NON_JSON_PROVIDER_RESPONSE"
    assert context["inner_error_location"].startswith("test_aliyun_sms_gateway.py:")
    assert "13800009999" not in str(context)
    assert "123456" not in str(context)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://dysmsapi.aliyuncs.com", "dysmsapi.aliyuncs.com"),
        ("http://dysmsapi.aliyuncs.com/", "dysmsapi.aliyuncs.com"),
        ("dysmsapi.aliyuncs.com", "dysmsapi.aliyuncs.com"),
    ],
)
def test_endpoint_host_removes_sdk_incompatible_scheme(value: str, expected: str) -> None:
    assert _endpoint_host(value) == expected


@override_settings(
    ALIYUN_SMS_ACCESS_KEY_ID="test-access-key",
    ALIYUN_SMS_ACCESS_KEY_SECRET="test-access-secret",
    ALIYUN_SMS_SIGN_NAME="测试签名",
    ALIYUN_SMS_TEMPLATE_CODE="SMS_TEST",
    ALIYUN_SMS_ENDPOINT="https://dysmsapi.aliyuncs.com",
)
def test_gateway_uses_rpc_v2_and_normalized_endpoint() -> None:
    gateway = AliyunSmsGateway()

    assert gateway.client._signature_algorithm == "v2"
    assert gateway.client._endpoint == "dysmsapi.aliyuncs.com"


def _response_parse_error(body: str) -> _FakeSdkError:
    try:
        raise RuntimeError(f'Failed to parse the value as json format, Value: "{body}".')
    except RuntimeError as exc:
        sdk_error = _FakeSdkError()
        sdk_error.inner_exception = exc
        return sdk_error


def test_exception_context_recovers_xml_request_id_and_response_kind() -> None:
    context = _exception_context(
        _response_parse_error(
            "<Error><RequestId>xml-request-id</RequestId>"
            "<Code>isv.SMS_TEMPLATE_ILLEGAL</Code></Error>"
        )
    )

    assert context["inner_error_category"] == "NON_JSON_PROVIDER_RESPONSE"
    assert context["provider_response_kind"] == "XML"
    assert context["provider_request_id"] == "xml-request-id"
    assert context["provider_code"] == "isv.SMS_TEMPLATE_ILLEGAL"


def test_gateway_recovers_successful_xml_response(caplog: pytest.LogCaptureFixture) -> None:
    class FakeClient:
        def send_sms(self, request):
            raise _response_parse_error(
                "<SendSmsResponse><RequestId>xml-success-id</RequestId>"
                "<BizId>xml-biz-id</BizId><Code>OK</Code></SendSmsResponse>"
            )

    gateway = AliyunSmsGateway.__new__(AliyunSmsGateway)
    gateway.models = _FakeModels()
    gateway.client = FakeClient()

    with caplog.at_level(logging.INFO, logger="jianmianliao.sms.aliyun"):
        result = gateway.send_sms(phone="13800009999", code="123456")

    assert result == SmsSendResult(
        provider_request_id="xml-success-id",
        provider_message_id="xml-biz-id",
        status="SENT",
    )
    assert "13800009999" not in caplog.text
    assert "123456" not in caplog.text


def test_gateway_recovers_aliyun_xml_error() -> None:
    class FakeClient:
        def send_sms(self, request):
            raise _response_parse_error(
                "<Error><RequestId>xml-error-id</RequestId>"
                "<Code>isv.MOBILE_NUMBER_ILLEGAL</Code></Error>"
            )

    gateway = AliyunSmsGateway.__new__(AliyunSmsGateway)
    gateway.models = _FakeModels()
    gateway.client = FakeClient()

    with pytest.raises(SmsProviderError) as raised:
        gateway.send_sms(phone="13800009999", code="123456")

    assert raised.value.provider_code == "isv.MOBILE_NUMBER_ILLEGAL"


def test_exception_context_logs_safe_sdk_request_shape() -> None:
    sdk_error = _FakeSdkError()
    sdk_error.last_request = SimpleNamespace(
        host="dysmsapi.aliyuncs.com",
        query={
            "Action": "SendSms",
            "Version": "2017-05-25",
            "Format": "json",
            "PhoneNumbers": "13800009999",
            "TemplateParam": '{"code":"123456"}',
        },
        headers={"host": "dysmsapi.aliyuncs.com"},
    )

    context = _exception_context(sdk_error)

    assert context["provider_request_host"] == "dysmsapi.aliyuncs.com"
    assert context["provider_request_action"] == "SendSms"
    assert context["provider_request_version"] == "2017-05-25"
    assert context["provider_request_format"] == "json"
    assert "13800009999" not in str(context)
    assert "123456" not in str(context)
